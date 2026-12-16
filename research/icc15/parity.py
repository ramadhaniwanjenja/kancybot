# The app scanner must reproduce the study on the same data (BTC, Binance 2026), flexible rules (docs/20).
import os, sys
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../newsapp/backend"))
import study_flex as sf
from study15 import binance
from gna.icc import scanner
from gna.icc.candles import Candle as C2
UTC = timezone.utc
ser = binance()
cut = datetime(2026, 1, 1, tzinfo=UTC)
sub = {k: [b for b in v if b.open_time >= cut] for k, v in ser.items()}
m15 = [C2(b.open_time, b.available_at, b.open, b.high, b.low, b.close) for b in sub["M15"]]
tr, state = scanner.analyse(m15, 6.4)
print("scanner:", scanner.summarise(tr), state["stage"], state.get("structure"))
m = sf.M("BTC", sub, 6.4, datetime(2027, 1, 1, tzinfo=UTC), "15m", scanner.PARAMS)
print("study:  ", sf.fmt(sf.summary(sf.trades(m, stop="corr"))))
