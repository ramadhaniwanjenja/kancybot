"""Download Dukascopy 1-minute BID candles (day files), aggregate to M15 CSV. Polite and resumable."""
import lzma, struct, sys, time, urllib.request, datetime as dt, os, csv
OUT = sys.argv[1]; inst = sys.argv[2]; start = dt.date.fromisoformat(sys.argv[3]); end = dt.date.fromisoformat(sys.argv[4])
raw = os.path.join(OUT, inst); os.makedirs(raw, exist_ok=True)
def get(url):
    for k in range(8):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r: return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404: return b""
            time.sleep(5 * (k + 1))
        except Exception:
            time.sleep(5 * (k + 1))
    raise SystemExit(f"failed {url}")
d = start
while d <= end:
    f = os.path.join(raw, f"{d}.bin")
    if not os.path.exists(f) and d.weekday() != 5:
        b = get(f"https://datafeed.dukascopy.com/datafeed/{inst}/{d.year}/{d.month-1:02d}/{d.day:02d}/BID_candles_min_1.bi5")
        data = lzma.decompress(b) if b else b""
        open(f, "wb").write(data); time.sleep(1.5)
    d += dt.timedelta(days=1)
print("done", inst)
