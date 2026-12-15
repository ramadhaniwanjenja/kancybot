"""Robustness checks run after the main study: alternative models and single rules.

Run: python -m gna.research.robustness   (prints; numbers quoted in docs/05-STUDY-REPORT.md)
These were declared before looking at their results, except the dollar-reversal
follow-up at the end, which exists BECAUSE a rule above looked anomalous and is
reported as a post-hoc hypothesis.
"""
import datetime as dt, numpy as np, pandas as pd, warnings
warnings.filterwarnings("ignore")
from gna.research import study
from gna.engine.features import FEATURES, build_dataset
from gna.engine import model as M
from gna.events import load_history
ev=[e for e in load_history() if e.release_utc<=dt.datetime.now(dt.timezone.utc)]
df=build_dataset(ev, study.load_panel(), study.load_series()); df=df[df.date>=dt.date(2010,1,1)].dropna(subset=["up"])
df["year"]=[d.year for d in df.date]; T=df[df.year>=2015]
def rep(name,call):  # call: +1 up, -1 down
    y=T.up.values; h=((call>0)==(y==1)); n=len(y)
    print(f"{name:38s} acc={h.mean():.3f} n={n} p={M._binom_sf(int(h.sum()),n):.3f}")
rep("always up", np.ones(len(T)))
rep("gold 5d momentum", np.sign(T.gold_ret_5d.values))
rep("gold 5d reversal", -np.sign(T.gold_ret_5d.values))
rep("gold 20d momentum", np.sign(T.gold_ret_20d.values))
rep("dollar 5d down -> gold up", -np.sign(T.dxy_ret_5d.values))
rep("10y yield 5d down -> gold up", -np.sign(T.us10y_chg_5d.values))
rep("previous same-event reaction repeats", np.sign(T.prev_reaction.fillna(1).values))
rep("hot data trend -> gold down", -np.sign(T.data_trend.fillna(-1).values))
for c in (0.01,1.0):
    orig=M.make_model
    M.make_model=lambda c0=c: orig(c0)
    p=M.walk_forward(df,2015); M.make_model=orig
    rep(f"logistic C={c}", np.where(p.p_up>=.5,1,-1)) if len(p)==len(T) else print("len mismatch")
# separate model per event
parts=[]
for e in M.EVENTS:
    p=M.walk_forward(df[df.event==e],2015,min_train=40); parts.append(p)
p=pd.concat(parts).set_index("key").loc[T.key]
rep("logistic, separate per event", np.where(p.p_up.values>=.5,1,-1))
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
calls=[]
for yr in sorted(T.year.unique()):
    tr,te=df[df.year<yr],df[df.year==yr]
    X=lambda d: pd.get_dummies(d[FEATURES+["event"]],columns=["event"]).reindex(columns=FEATURES+[f"event_{e}" for e in M.EVENTS],fill_value=0)
    m=make_pipeline(SimpleImputer(),GradientBoostingClassifier(max_depth=2,n_estimators=100,learning_rate=0.05,subsample=0.8,random_state=0)).fit(X(tr),tr.up)
    calls+=list(np.where(m.predict_proba(X(te))[:,1]>=.5,1,-1))
rep("gradient boosting (depth 2)", np.array(calls))

# ---- post-hoc follow-up on the dollar rule
P=study.load_panel(); df=build_dataset(ev,P,study.load_series()); df=df[df.date>=dt.date(2015,1,1)].dropna(subset=["up"])
from gna.engine.model import _binom_sf
from gna.marketdata import fetch_bars
call=np.sign(df.dxy_ret_5d); h=(call>0)==(df.up==1)
print("event days, dxy-up->gold-up:", round(h.mean(),3), len(h))
print("by year:", h.groupby([d.year for d in df.date]).mean().round(2).to_dict())
# all days
g,d=P.gold,P.dxy; idx=[x for x in g.index if x in d.index and x>=dt.date(2015,1,1)]
gr=g.pct_change(); d5=d.pct_change(5).shift(1)
a=pd.DataFrame({"g":gr,"d5":d5}).loc[idx].dropna(); hh=(np.sign(a.d5)>0)==(a.g>0)
print("ALL days same rule:", round(hh.mean(),3), len(hh))
# 1-day lag only: dollar's previous-day return vs gold today
d1=d.pct_change().shift(1); b=pd.DataFrame({"g":gr,"d1":d1}).loc[idx].dropna()
print("all days, corr(gold today, dxy yesterday):", round(b.corr().iloc[0,1],3), " corr(gold yesterday,gold today):", round(pd.DataFrame({"g":gr,"g1":gr.shift(1)}).loc[idx].dropna().corr().iloc[0,1],3))
# timestamps of daily bars
for s in ["GC=F","DX-Y.NYB"]:
    f=fetch_bars(s,dt.datetime(2026,12,1),dt.datetime(2026,12,16)).frame; print(s, list(f.index[-3:]))
# intraday honest test: signal at T-2h, outcome T-2h -> T+2h
intr=study.intraday_outcomes(ev, dt.datetime.now()-dt.timedelta(days=725))
m=df.merge(intr,on="key"); hw=(np.sign(m.dxy_ret_5d)>0)==(m.up_window==1)
print("INTRADAY window (signal-time to T+2h), same rule:", round(hw.mean(),3), len(hw), "p=",round(_binom_sf(int(hw.sum()),len(hw)),3))
