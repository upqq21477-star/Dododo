#!/usr/bin/env python3
"""垃圾車路線一週核對：把當天原始位置壓成一張「每站幾點到」小表，再跨天找重複出錯的站。

  做當天小表：python3 -I tools/track_day.py day 2026-12-31 原始檔 [原始檔…] > 小表.csv
  跨天比對：  python3 -I tools/track_day.py week 小表.csv [小表.csv…]

小表不含車子的座標，只有：日期、哪一趟、第幾站、表定、實際車牌、到站時間、最近幾公尺、狀況。
狀況：到／沒到／斷訊（那段時間車沒回報，不算錯）／沒車（整趟沒看到任何車）／未滿（取樣沒涵蓋）。
同一站至少 3 天都一樣才列為「可能是資料錯」，少於 3 天只列「再看」。只列出，不改路線資料。
"""
import csv, json, math, os, re, sys
from collections import defaultdict
from datetime import date

NEAR, GAP, EARLY, LATE = 60, 4, 15, 30   # 公尺；分鐘
OFF, DAYS, SOON = 8, 3, 4                     # 差幾分鐘算不準；幾天一樣才算
KX, KY = 111320 * math.cos(math.radians(22.68)), 110600
COL = ["day", "run", "seq", "sched", "name", "car", "at", "m", "state", "left"]
tmin = lambda s: int(s[:2]) * 60 + int(s[3:5]) + (int(s[6:8]) / 60 if len(s) > 5 else 0)
fmt = lambda m: f"{int(m) // 60:02d}:{int(m) % 60:02d}"


def routes():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "index.html")
    return json.loads(re.search(r'id="data">(.*?)</script>', open(p, encoding="utf-8").read(), re.S).group(1))["routes"]


def seg(s, a, b):
    ax, ay = (a[1] - s["lng"]) * KX, (a[0] - s["lat"]) * KY
    dx, dy = (b[1] - a[1]) * KX, (b[0] - a[0]) * KY
    L = dx * dx + dy * dy
    u = max(0, min(1, -(ax * dx + ay * dy) / L)) if L else 0
    return math.hypot(ax + u * dx, ay + u * dy), u


def visit(track, s):
    """回傳 (狀況, 到站分鐘, 最近公尺)；60 公尺內取離表定最近的一次。"""
    t = tmin(s["start"])
    hit = near = None
    for (t0, a), (t1, b) in zip(track, track[1:]):
        if t1 - t0 > GAP or t1 < t - EARLY or t0 > t + LATE:
            continue
        d, u = seg(s, a, b)
        at = t0 + u * (t1 - t0)
        if near is None or d < near[1]:
            near = (at, d)
        if d <= NEAR and (hit is None or abs(at - t) < abs(hit[0] - t)):
            hit = (at, d)
    if hit and abs(hit[0] - t) < OFF:
        return "到", *hit
    blind = not any(-GAP <= x - t <= 0 for x, _ in track) or not any(0 <= x - t <= GAP for x, _ in track) or any(
        t1 - t0 > GAP and t0 <= t + 3 and t1 >= t - 3 for (t0, _), (t1, _) in zip(track, track[1:]))
    if blind:
        return "斷訊", None, None
    # 表定前後車就停在 200 公尺內：算這站位置對不上，不算早到晚到
    by = [(t0, math.hypot((a[1] - s["lng"]) * KX, (a[0] - s["lat"]) * KY)) for t0, a in track if -3 <= t0 - t <= 6]
    if by and min(d for _, d in by) <= 200:
        return "沒到", *min(by, key=lambda x: x[1])
    return ("到", *hit) if hit else ("沒到", *(near or (None, None)))


def left(track, s):
    """車離開這站 60 公尺的時間（挑和表定停留時段重疊或最近的那一段）；有斷訊就不判斷。"""
    t, e = tmin(s["start"]), tmin(s.get("end") or s["start"])
    ts = []
    for (t0, a), (t1, b) in zip(track, track[1:]):
        if t1 - t0 > GAP or t1 < t - EARLY or t0 > t + LATE:
            continue
        ts += [x for x, p in ((t0, a), (t1, b)) if math.hypot((p[1] - s["lng"]) * KX, (p[0] - s["lat"]) * KY) <= NEAR]
        d, u = seg(s, a, b)
        if d <= NEAR:
            ts.append(t0 + u * (t1 - t0))
    g = []
    for x in sorted(ts):
        if g and x - g[-1][1] <= 3:
            g[-1][1] = x
        else:
            g.append([x, x])
    g = min(g, key=lambda v: 0 if v[0] <= e and v[1] >= t else min(abs(v[1] - t), abs(v[0] - e)), default=None)
    return g and g[1]


def day(d, files):
    wd = date.fromisoformat(d).isoweekday()
    tr, ok = defaultdict(dict), set()
    lo, hi = map(tmin, os.environ.get("TRACK_WIN", "00:00-23:59").split("-"))
    for f in files:
        for l in open(f, encoding="utf-8"):
            p = l.strip().split(",")
            if p[0] == "#ok" and int(p[2]) >= 5:   # 抓到，而且全市至少 5 台車 3 分鐘內有更新
                ok.add(int(tmin(p[1])))
            if p[0] == "T" and len(p) == 6 and re.fullmatch(r"[0-2]\d:[0-5]\d:[0-5]\d", p[2]):
                tr[p[1]][tmin(p[2])] = (float(p[3]), float(p[4]))
    tr = {c: sorted(v.items()) for c, v in tr.items()}
    # 取樣真的有涵蓋的分鐘；舊格式沒有 #ok，就看那分鐘有沒有至少 5 台車回報
    n = defaultdict(set)
    for c, v in tr.items():
        for t, _ in v:
            n[int(t)].add(c)
    cover = ok or {t for t, c in n.items() if len(c) >= 5}
    seen = lambda t: any(int(t) + k in cover for k in (-2, -1, 0, 1, 2))
    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(COL)
    for r in routes():
        if wd not in r["garbage_days"] and wd not in r["recycle_days"]:
            continue
        run, st = f'{r["area"]}#{r["trip"]}', r["stops"]
        if not lo <= tmin(st[0]["start"]) <= hi:
            continue
        live = [i for i, s in enumerate(st) if s.get("lat") is not None and seen(tmin(s["start"])) and seen(tmin(s["start"]) + 6)]
        score = lambda c: sum(v[0] == "到" and abs(v[1] - tmin(st[i]["start"])) < OFF for i in live for v in [visit(tr[c], st[i])])
        own = score(r["area"]) if r["area"] in tr else 0
        car = r["area"] if own else ""
        if live and own < len(live) * .5:
            n, c = max(((score(c), c) for c in tr if c != r["area"]), default=(0, ""))
            if n >= max(2, own + 2, len(live) * .6):
                car = c
        if not car and len(live) < len(st) * .5:   # 只涵蓋一小段，不能說沒車
            live = []
        for i, s in enumerate(st):
            if i not in live:
                v = ("未滿", None, None)
            else:
                v = visit(tr[car], s) if car else ("沒車", None, None)
            go = left(tr[car], s) if v[0] == "到" else None
            w.writerow([d, run, i + 1, s["start"], s["name"], car, fmt(v[1]) if v[1] is not None else "",
                        round(v[2]) if v[2] is not None else "", v[0], fmt(go) if go is not None else ""])


def week(files):
    rows = {}
    for f in files:
        for x in csv.DictReader(open(f, encoding="utf-8")):
            rows[x["day"], x["run"], x["seq"]] = x
    rows = list(rows.values())
    days = sorted({x["day"] for x in rows})
    chk = [x for x in rows if x["state"] in ("到", "沒到")]
    print(f"{len(days)} 天（{'、'.join(d[5:] for d in days)}），能對的 {len(chk)} 站次，到了 {sum(x['state'] == '到' for x in chk)}")
    hole = defaultdict(list)
    for x in rows:
        if x["state"] == "未滿":
            hole[x["day"]].append(x)
    for d in sorted(hole):
        v = hole[d]
        print(f"！{d[5:]} 取樣沒涵蓋 {len(v)} 站次，{min(x['sched'] for x in v)}–{max(x['sched'] for x in v)}（不是車沒來）")
    off = set()
    for d in days:
        cars = {x["run"]: x["car"] for x in rows if x["day"] == d and x["state"] != "未滿"}
        if len(cars) >= 10 and sum(not c for c in cars.values()) >= len(cars) * .7:
            off.add(d)
            print(f"！{d[5:]} 幾乎整天沒看到車，可能停收，不拿來算錯")
    rows = [x for x in rows if x["day"] not in off]
    # 同一台車同一時間只能跑一趟：時段重疊又都算到它時，留到站多的那趟，另一趟不拿來算錯
    span = defaultdict(list)
    for x in rows:
        if x["car"]:
            span[x["day"], x["car"], x["run"]].append(x)
    got = {k: (tmin(min(v, key=lambda x: x["sched"])["sched"]), tmin(max(v, key=lambda x: x["sched"])["sched"]),
               sum(x["state"] == "到" and bool(x["at"]) and abs(tmin(x["at"]) - tmin(x["sched"])) < OFF for x in v)) for k, v in span.items()}
    lose = {(k[0], k[2]) for k, v in got.items() for q, w in got.items()
            if k[:2] == q[:2] and k[2] != q[2] and v[0] <= w[1] and w[0] <= v[1] and v[2] < w[2]}
    for d, run in sorted(lose):
        print(f"！{d[5:]} {run}：那台車同時在跑別趟，這趟算沒看到車")
    rows = [dict(x, car="", at="", m="", state="沒車", left="") if (x["day"], x["run"]) in lose else x for x in rows]
    sure, watch = [], []

    def put(n, total, text):
        (sure if n >= DAYS and n >= total * .6 else watch).append((-n, f"{text}（{n}／{total} 天）"))

    by = defaultdict(list)
    for x in rows:
        by[x["run"], int(x["seq"]), x["name"], x["sched"]].append(x)
    for (run, _, name, sched), v in by.items():
        ok = [x for x in v if x["state"] in ("到", "沒到")]
        miss = [x for x in ok if x["state"] == "沒到"]
        if miss:
            near = [int(x["m"]) for x in miss if x["m"]]
            put(len(miss), len(ok), f"{run} {sched} {name}：車沒到，最近 {min(near) if near else '？'} 公尺")
        diff = [tmin(x["at"]) - tmin(sched) for x in ok if x["state"] == "到"]
        for sign, word in ((1, "晚"), (-1, "早")):
            bad = [d for d in diff if d * sign >= OFF]
            if bad:
                put(len(bad), len(ok), f"{run} {sched} {name}：比表定{word}約 {abs(sorted(bad)[len(bad) // 2]):.0f} 分")
        gone = [tmin(sched) - tmin(x["left"]) for x in ok if x.get("left") and tmin(sched) - tmin(x["left"]) >= SOON]
        if gone:
            put(len(gone), len(ok), f"{run} {sched} {name}：表定前約 {sorted(gone)[len(gone) // 2]:.0f} 分就開走")
    runs = defaultdict(dict)
    for x in rows:
        if x["state"] != "未滿":
            runs[x["run"]][x["day"]] = x["car"]
    for run, v in sorted(runs.items()):
        none = sum(not c for c in v.values())
        if none:
            put(none, len(v), f"{run}：整趟沒看到車（可能那台沒裝定位）")
        sub = defaultdict(int)
        for c in v.values():
            if c and c != run.split("#")[0]:
                sub[c] += 1
        for c, n in sub.items():
            put(n, len(v), f"{run}：實際是 {c} 在跑")
    for t, L in ((f"可能是資料錯（至少 {DAYS} 天都一樣）", sure), (f"再看（還不到 {DAYS} 天，可能只是當天狀況）", watch)):
        print(f"\n{t}：{len(L)} 項")
        for _, s in sorted(L):
            print("-", s)


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "day":
        day(sys.argv[2], sys.argv[3:])
    elif len(sys.argv) >= 3 and sys.argv[1] == "week":
        week(sys.argv[2:])
    else:
        sys.exit(__doc__)
