#!/usr/bin/env python3
"""每分鐘抓一次垃圾車位置，只留左營的車，印成 CSV（留在執行紀錄裡，不寫回倉庫）。

用途：對照地圖上的路線、站序、時刻有沒有錯。不用 AI。
來源連續失敗 6 次就自己停，不一直敲人家的主機。
"""
import json, os, re, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

TPE = timezone(timedelta(hours=8))
SRC = os.environ["TRACK_SRC"]
MINUTES = float(os.environ.get("TRACK_MINUTES", "58"))
START = os.environ.get("TRACK_START", "")   # 太早開始就先等
END = os.environ.get("TRACK_END", "22:15")
MARGIN = 0.004  # 約 400 公尺

html = open(os.path.join(os.path.dirname(__file__), "..", "index.html"), encoding="utf-8").read()
data = json.loads(re.search(r'id="data">(.*?)</script>', html, re.S).group(1))
plates = {r["area"] for r in data["routes"]}
pts = [s for r in data["routes"] for s in r["stops"] if s.get("lat") is not None]
box = (min(s["lat"] for s in pts) - MARGIN, max(s["lat"] for s in pts) + MARGIN,
       min(s["lng"] for s in pts) - MARGIN, max(s["lng"] for s in pts) + MARGIN)


def fetch():
    q = urllib.request.Request(SRC, headers={"User-Agent": "route-check/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(q, timeout=20) as r:
        d = json.load(r)
    return d.get("data", []) if isinstance(d, dict) else d


def main():
    now = datetime.now(TPE)
    if START:
        h, m = map(int, START.split(":"))
        time.sleep(max(0, now.replace(hour=h, minute=m, second=0).timestamp() - time.time()))
    stop = time.time() + MINUTES * 60
    h, m = map(int, END.split(":"))
    stop = min(stop, now.replace(hour=h, minute=m, second=0).timestamp())
    seen, bad, ok, rows = {}, 0, 0, 0
    print("#csv,car,time,lat,lng,known", flush=True)
    while time.time() < stop:
        t0, fresh = time.time(), 0
        try:
            for x in fetch():
                fresh += datetime.now(TPE).replace(tzinfo=None) - datetime.fromisoformat(str(x["time"])[:19]) < timedelta(minutes=3)
                car, t = str(x["car"]).strip(), str(x["time"])
                lat, lng = float(x.get("lat", x.get("y", 0))), float(x.get("lng", x.get("x", 0)))
                known = car in plates
                if not known and not (box[0] <= lat <= box[1] and box[2] <= lng <= box[3]):
                    continue
                if seen.get(car) == t:
                    continue
                seen[car] = t
                rows += 1
                print(f"T,{car},{t[-8:]},{lat:.5f},{lng:.5f},{int(known)}", flush=True)
            bad, ok = 0, ok + 1
            print(f"#ok,{datetime.now(TPE):%H:%M},{fresh}", flush=True)
        except Exception as e:  # 逾時、格式改了、被拒絕都算失敗
            bad += 1
            print(f"#err,{datetime.now(TPE):%H:%M:%S},{type(e).__name__},{str(e)[:80]}", flush=True)
            if bad >= 6:
                print("#stop,連續失敗 6 次，停止", flush=True)
                sys.exit(1)
        time.sleep(max(5, 60 * (1 if bad < 3 else 5) - (time.time() - t0)))
    print(f"#done,{datetime.now(TPE):%Y-%m-%d %H:%M:%S},fetches={ok},rows={rows}", flush=True)


main()
