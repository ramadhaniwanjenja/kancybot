# The app scanner must reproduce the study on the same data (BTC, Binance 2026).
import sys; sys.path.insert(0, __import__("os").path.dirname(__file__)); sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__file__), "../../newsapp/backend"))
from study15 import binance, Market, run, summary, fmt
from datetime import datetime, timezone
from gna.icc import scanner
from gna.icc.candles import Candle as C2
ser = binance()
m15 = [C2(b.open_time, b.available_at, b.open, b.high, b.low, b.close) for b in ser["M15"] if b.open_time >= datetime(2026, 1, 1, tzinfo=timezone.utc)]
tr, state = scanner.analyse(m15, 6.4)
print("scanner:", scanner.summarise(tr), state["stage"])
import study15
sub = {k: [b for b in v if b.open_time >= datetime(2026, 1, 1, tzinfo=timezone.utc)] for k, v in ser.items()}
m = Market("BTC", sub, 6.4, datetime(2027, 1, 1, tzinfo=timezone.utc))
print("study:  ", fmt(summary(run(m, stop="corr", tp="struct", min_r=1.5, max_r=3.0, hours=8.0, strong=True))))
