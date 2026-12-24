"""公開研究項目的總結：各類選股資料在論文發表之前及之後還有多少作用。規則見 WIN_RATE.md。

兩個來源都是「買入排名最高的一批、沽空排名最低的一批」的回報，未扣除成本；本研究只做多，所以實際能得到的好處較少。
1. Open Source Asset Pricing（Chen 及 Zimmermann）：212 種資料，全部美國股票，包括分析員、期權、沽空及機構持股。
   git clone --depth 1 https://github.com/OpenSourceAP/CrossSection
2. Global Factor Data（Jensen、Kelly、Pedersen）：153 種資料，按市值加權，偏向大公司。
   https://jkpfactors.s3.amazonaws.com/public/[usa]_[all_factors]_[monthly]_[vw_cap].zip
   https://raw.githubusercontent.com/bkelly-lab/ReplicationCrisis/master/GlobalFactors/Cluster%20Labels.csv
用法：python win_literature.py --osap CrossSection 資料夾 --jkp 回報.zip --clusters 分類.csv
"""
import argparse, json, os
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
KINDS = {"Accounting": "財務報表", "Price": "股價走勢", "Analyst": "分析員", "Trading": "成交及沽空", "Options": "期權", "13F": "機構持股", "Event": "公司事件", "Other": "其他"}
SPANS = {"1963 至 2002": ("1963-01", "2002-12"), "2003 至 2012": ("2003-01", "2012-12"), "2013 至 2020": ("2013-01", "2020-12"), "2021 至 2024": ("2021-01", "2024-12")}


def published(path):
    """發表前：論文所用的數據期間；發表後：論文發表之後。單位是每月百分比。"""
    d = pd.read_excel(f"{path}/Signals/pyCode/StataComparison/PredictorSummary2024.xlsx", sheet_name="full"); d = d[d.port == "LS"]; a, b = (d[d.samptype == k].drop_duplicates("signalname").set_index("signalname") for k in ("insamp", "postpub")); n = a.index.intersection(b.index)
    x = pd.DataFrame(dict(name=a.LongDescription[n], kind=a["Cat.Data"][n].map(KINDS), year=a.Year[n], before=a.rbar[n].astype(float), after=b.rbar[n].astype(float), t=b.tstat[n].astype(float), months=b["T"][n].astype(int)))
    g = x.groupby("kind"); s = pd.DataFrame(dict(number=g.size(), before=g.before.mean(), after=g.after.mean(), alive=g.t.agg(lambda t: int((t > 2).sum())))).sort_values("number", ascending=False)
    return dict(total=dict(number=len(x), before=float(x.before.mean()), after=float(x.after.mean()), alive=int((x.t > 2).sum())), kinds=s.reset_index().to_dict("records"), best=x.sort_values("t", ascending=False).head(25).reset_index(names="code").to_dict("records"))


def factors(returns, clusters):
    """單位是每年百分比。"""
    d = pd.read_csv(returns, usecols=["name", "date", "ret"], parse_dates=["date"]); c = pd.read_csv(clusters); c.columns = [x.strip() for x in c.columns]; d["cluster"] = d.name.map(dict(zip(c.iloc[:, 0], c.iloc[:, 1]))); w = d.pivot(index="date", columns="name", values="ret"); g = d.groupby(["cluster", "date"]).ret.mean().unstack(0); t = lambda x: x.mean() / x.std() * np.sqrt(x.count())
    return dict(all={s: dict(mean=float(1200 * w.loc[a:b].mean().mean()), alive=int((t(w.loc[a:b]) > 2).sum()), negative=int((w.loc[a:b].mean() < 0).sum()), number=int(w.loc[a:b].notna().any().sum())) for s, (a, b) in SPANS.items()}, until=str(w.index[-1].date()),
                clusters={n: {s: dict(mean=float(1200 * g.loc[a:b, n].mean()), t=float(t(g.loc[a:b, n]))) for s, (a, b) in SPANS.items()} for n in g})


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--osap", required=True); ap.add_argument("--jkp", required=True); ap.add_argument("--clusters", required=True); a = ap.parse_args(); r = dict(published=published(a.osap), factors=factors(a.jkp, a.clusters)); json.dump(r, open(f"{HERE}/results/win_rate_literature.json", "w"), ensure_ascii=False, indent=1, default=float)
    print(r["published"]["total"]); print(pd.DataFrame(r["published"]["kinds"]).round(2).to_string(index=False)); print(pd.DataFrame(r["published"]["best"])[["name", "kind", "year", "before", "after", "t", "months"]].round(2).to_string(index=False))
    print(pd.DataFrame(r["factors"]["all"]).round(2).to_string()); print(pd.DataFrame({n: {s: f"{v['mean']:.1f} (t {v['t']:.1f})" for s, v in x.items()} for n, x in r["factors"]["clusters"].items()}).T.to_string()); print("因子數據至", r["factors"]["until"])
