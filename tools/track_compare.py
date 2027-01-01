#!/usr/bin/env python3
"""把一天的取樣（T,車牌,時刻,緯度,經度,是否地圖上的車）和地圖的站、時刻對照，列出可疑處。

用法：python3 tools/track_compare.py 取樣檔 [星期1-7]
一天不算證據：同一處連續幾天都一樣，才算地圖有錯。
"""
import json, math, os, re, sys
from collections import defaultdict

NEAR = 60       # 公尺內算到站
html = open(os.path.join(os.path.dirname(__file__), "..", "index.html"), encoding="utf-8").read()
data = json.loads(re.search(r'id="data">(.*?)</script>', html, re.S).group(1))
wd = int(sys.argv[2]) if len(sys.argv) > 2 else None
tmin = lambda s: int(s[:2]) * 60 + int(s[3:5]) + (int(s[6:8]) / 60 if len(s) > 5 else 0)
fmt = lambda m: f"{int(m)//60:02d}:{int(m)%60:02d}"
KX, KY = 111320 * math.cos(math.radians(22.68)), 110600


def seg(p, a, b):
    ax, ay, bx, by = (a[1]-p[1])*KX, (a[0]-p[0])*KY, (b[1]-p[1])*KX, (b[0]-p[0])*KY
    dx, dy = bx-ax, by-ay
    L = dx*dx+dy*dy
    u = max(0, min(1, -(ax*dx+ay*dy)/L)) if L else 0
    return math.hypot(ax+u*dx, ay+u*dy), u


tr = defaultdict(dict)
for l in open(sys.argv[1], encoding="utf-8"):
    if l.startswith("T,"):
        _, c, t, la, ln, k = l.strip().split(",")
        tr[c][tmin(t)] = (float(la), float(ln))
tr = {c: sorted(v.items()) for c, v in tr.items()}
if not tr:
    sys.exit("沒有取樣")
T0, T1 = min(v[0][0] for v in tr.values()), max(v[-1][0] for v in tr.values())
plates = {r["area"] for r in data["routes"]}


def passes(track, s, sched):
    """離表定最近的一次經過（取樣點之間當直線）；回傳 (分鐘, 公尺)"""
    best = None
    for (t0, a), (t1, b) in zip(track, track[1:]):
        if t1 - t0 > 4:
            continue
        d, u = seg((s["lat"], s["lng"]), a, b)
        t = t0 + u*(t1-t0)
        if d <= NEAR and -25 <= t-sched <= 45 and (best is None or abs(t-sched) < abs(best[0]-sched)):
            best = (t, d)
    return best


def score(track, stops):
    hit = [passes(track, s, tmin(s["start"])) for s in stops]
    return hit, sum(h is not None for h in hit)


print(f"取樣 {fmt(T0)}–{fmt(T1)}，{len(tr)} 台車")
tot = [0, 0]
for r in data["routes"]:
    if wd and wd not in r["garbage_days"] and wd not in r["recycle_days"]:
        continue
    stops = [s for s in r["stops"] if s.get("lat") is not None and T0 <= tmin(s["start"]) <= T1 - float(os.environ.get("TAIL", "15"))]
    if len(stops) < 2:
        continue
    name = f'{r["area"]} 第{r["trip"]}趟 {r["stops"][0]["start"]}'
    mine = tr.get(r["area"])
    hit, n = score(mine, stops) if mine else ([], 0)
    if n < len(stops) * .5:
        alt = sorted(((score(v, stops)[1], c) for c, v in tr.items() if c != r["area"]), reverse=True)[0]
        why = "沒回報位置" if not mine else f"只經過 {n}/{len(stops)} 站"
        print(f"? {name}：{why}；最像代班的是 {alt[1]}（{alt[0]}/{len(stops)} 站{'，不夠像' if alt[0] < len(stops)*.6 else ''}）")
        if not mine:
            continue
    tot[0] += n; tot[1] += len(stops)
    late = sorted(h[0]-tmin(s["start"]) for h, s in zip(hit, stops) if h)
    miss = [f'{s["start"]} {s["name"]}' for h, s in zip(hit, stops) if not h]
    ts = [(h[0], s) for h, s in zip(hit, stops) if h]
    back = [b[1]["name"] for a, b in zip(ts, ts[1:]) if b[0] < a[0] - 2]
    if n:
        print(f"= {name}：到 {n}/{len(stops)} 站，中位數比表定{late[len(late)//2]:+.0f} 分"
              + (f"；沒經過：{'、'.join(miss)}" if miss else "") + (f"；順序不同：{'、'.join(back)}" if back else ""))
print(f"合計：有回報的車經過 {tot[0]}/{tot[1]} 站")
