"""Run the real bot code over history and compare it with the research engine on the same dates.

Usage: python bot_vs_engine.py --data DIR --out results/bot_vs_engine.json
"""
import argparse, json, os, sys
import pandas as pd
import engine as E

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
from safebot import config, replay  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default="data"); ap.add_argument("--out", default="results/bot_vs_engine.json"); a = ap.parse_args()
    bot = replay.run(config.load(f"{ROOT}/config.json"), f"{a.data}/etf.csv"); h = bot.state["history"]
    nav = pd.Series([v[1] for v in h.values()], pd.to_datetime(list(h))); ret = nav.pct_change().fillna(nav.iloc[0] - 1)
    r = E.load(a.data)[0]["ETF"].run(E.V0, nav.index[0], nav.index[-1]); assert list(r.ret.index) == list(ret.index)
    ev = pd.Series([e["event"] for e in bot.store.events]).value_counts().to_dict()
    err = [e for e in bot.store.events if e["event"] == "錯誤"]; warmup = sum(e["time"][:10] < str(nav.index[0].date()) for e in err)  # 開始前要儲夠 252 日數據
    out = dict(start=str(nav.index[0].date()), end=str(nav.index[-1].date()), days=len(nav), bot=E.stats(ret, r.cash), engine=r.stats(), daily_correlation=float(ret.corr(r.ret)),
               checks=ev["檢查"], fills=ev["成交"], days_skipped_before_252_days_of_data=warmup, errors_after_start=len(err) - warmup, halted=bool(bot.state["halted"] or bot.state["paused"]))
    json.dump(out, open(a.out, "w"), indent=1, default=float); print({k: v for k, v in out.items() if not isinstance(v, dict)})
    for k in ("bot", "engine"): print(k, {x: round(v, 4) for x, v in out[k].items() if x in ("cagr", "vol", "sharpe", "maxdd", "worst12m")})
