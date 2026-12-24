"""七日虛擬交易：用凍結後的短線正股策略、假錢及真實市價，行 7 個美股交易日。規則見 SHORT_TERM.md。

每次都由第一日重新計起，不用保存狀態。買賣名單由程式按前一日收市價決定，下一日開市價成交。
用法：python stocks_data.py --raw 全新資料夾 --out s.npz --start 2025-01-01
      python forward_swing.py --data s.npz --capital 英鎊金額 --out swing.json
"""
import argparse, csv, datetime as dt, functools, io, json, os, sys, tarfile, urllib.error, urllib.request
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import stock_swing as S  # noqa: E402

START, SESSIONS = "2026-12-24", 7
FAM, P = "B", dict(n=250, hold=15)                 # 已凍結，必須與登記的最終版本一致
ACCOUNTS = {"ibkr": True, "free": False}           # 甲：IBKR 階梯式收費；乙：同一批買賣，改用免佣、每邊收 0.15% 兌換費的券商
SLIP, FREE, FX_FEE = 0.0005, 0.0015, 0.0003        # 每邊滑價；免佣券商的兌換費；IBKR 自動兌換收費
FX_URL = "https://registry.npmjs.org/@fawazahmed0/currency-api/-/currency-api-{}.tgz"
NAMES_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"


@functools.lru_cache(None)
def fx_rate(day, tries=5):
    """某日零時（格林威治時間）1 英鎊兌多少美元。當日未公布，就用之前最近一日。"""
    d = dt.date.fromisoformat(day)
    for k in range(tries):
        e = d - dt.timedelta(days=k)
        try:
            with urllib.request.urlopen(FX_URL.format(f"{e.year}.{e.month}.{e.day}"), timeout=60) as r:
                t = tarfile.open(fileobj=io.BytesIO(r.read())); return json.load(t.extractfile("package/v1/currencies/gbp.json"))["gbp"]["usd"]
        except urllib.error.HTTPError as err:
            if err.code != 404:
                raise
    raise SystemExit(f"找不到 {day} 的匯率")


def raw(pn, t, i, adj):
    """把已調整股息的價格變回當日實際股價，只供顯示。"""
    return float(adj * pn.PX[t, i] / pn.AC[t, i])


def ledger(pn, i0, i1, money, ibkr, fxo=None, fxc=None):
    """逐筆記帳，以英鎊為單位：買入那一刻才把英鎊兌成美元，賣出後立即兌回，所以閒置現金不受匯率影響。

    fxo、fxc：每日開市及收市時 1 英鎊兌多少美元。不提供就當作 1、不收兌換費，用來同回測引擎核對。
    """
    can, score, leave, maxhold, _ = pn.signal(FAM, P); n = i1 - i0; swap = 0.0 if fxo is None else FX_FEE if ibkr else FREE
    fxo, fxc = (np.ones(n) if x is None else x for x in (fxo, fxc)); cash, pos, sell, buy, days, done, paid, plan = money, {}, set(), [], [], [], 0.0, None
    at = lambda t, i: pn.AC[t, i] if np.isnan(pn.AO[t, i]) else pn.AO[t, i]
    def fee(v, px, x):                                       # v 是英鎊金額；最低收費以美元計，所以要先換算
        return (S.commission(v * x, v * x / px, SLIP, 1.0) / x if ibkr else v * SLIP) + v * swap
    for t in range(i0 - 1, i1):
        if t >= i0:
            x, y = fxo[t - i0], fxc[t - i0]
            for i in sorted(pos):                            # 開市：先賣
                gone = t > pn.last[i]
                if gone or (i in sell and pn.trade[t, i]):
                    q = pos.pop(i); p = pn.AC[t, i] if gone else at(t, i); v = q["n"] * p / x; c = 0.0 if gone else fee(v, pn.PX[t, i], x); cash += v - c; paid += c; sell.discard(i)
                    done.append(dict(q, sold=str(pn.days[t]), out=raw(pn, t, i, p), pnl=v - c - q["spent"]))
            eq = cash + sum(q["n"] * (pn.AC[t - 1, i] if np.isnan(pn.AO[t, i]) else pn.AO[t, i]) / x for i, q in pos.items())
            for i in buy:                                    # 再買
                if i not in pos and pn.trade[t, i]:
                    v = min(eq / S.K, cash); c = fee(v, pn.PX[t, i], x); v = min(v, cash - c)
                    if v > 1e-9 * eq:
                        pos[i] = dict(i=i, n=v * x / at(t, i), bought=str(pn.days[t]), t=t, price=raw(pn, t, i, at(t, i)), spent=v + c); cash -= v + c; paid += c
            days.append((str(pn.days[t]), cash + sum(q["n"] * pn.AC[t, i] / y for i, q in pos.items())))
        sell |= {i for i, q in pos.items() if leave[t, i] or t - q["t"] + 1 >= maxhold}; room = S.K - len(set(pos) - sell)      # 收市：決定下一日買賣
        buy = [int(i) for i in np.argsort(score[t], kind="stable") if can[t, i] and i not in pos][:max(room, 0)] if pn.bull[t] else []
        plan = dict(after=str(pn.days[t]), bull=bool(pn.bull[t]), gap=float(pn.AC[t, pn.spy] / pn.sma[200][t, pn.spy] - 1), buy=buy, sell=sorted(int(i) for i in sell))
    held = [dict(q, value=q["n"] * pn.AC[i1 - 1, i] / fxc[-1], out=float(pn.PX[i1 - 1, i])) for i, q in pos.items()] if n else []
    return dict(days=days, done=done, held=held, cash=cash, paid=paid, exit=sum(fee(q["value"], pn.PX[i1 - 1, q["i"]], fxc[-1]) for q in held), plan=plan)


def check(pn, i0, i1, usd, ibkr):
    """以美元、不計匯率再行一次，逐日資產及離場收費必須與回測引擎一致，否則不出結果。"""
    a = ledger(pn, i0, i1, usd, ibkr); b, _, _, _, leave = S.simulate(pn.AC, pn.AO, pn.PX, pn.trade, pn.last, pn.bull, *pn.signal(FAM, P), S.K, SLIP, usd if ibkr else 0.0, i0, i1)
    nav = np.array([v for _, v in a["days"]]); gap = max(np.abs(usd * np.cumprod(1 + b) / nav - 1).max(), abs(a["exit"] / nav[-1] - leave))
    if gap > 1e-9:
        raise SystemExit(f"記帳與回測引擎不一致：{gap}")


def record(path, capital, start=START, sessions=SESSIONS, rate=fx_rate, names=None):
    sel = json.load(open(f"{HERE}/results/stock_swing_select.json"))
    if (FAM, P) != (sel["winner"], sel["champions"][sel["winner"]]["params"]):
        raise SystemExit("策略已經凍結，與登記的最終版本不同，拒絕計分")
    pn = S.Panel(path); i0 = int(np.searchsorted(pn.days, start)); i1 = min(i0 + sessions, len(pn.days)); names, days = names or {}, [str(d) for d in pn.days[i0:i1]]
    who = lambda i: dict(ticker=str(pn.names[i]), company=names.get(str(pn.names[i]), str(pn.names[i])))
    fxo = np.array([rate(d) for d in days]); fxc = np.array([rate((dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat()) for d in days])   # 匯率每日零時更新，翌日的數字最接近收市
    out = dict(updated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), start=start, sessions=sessions, done=i1 - i0, data_until=str(pn.days[-1]), capital=capital, fx=[[d, round(float(x), 5)] for d, x in zip(days, fxc)], accounts={}, index=[])
    for key, ibkr in ACCOUNTS.items():
        if days:
            check(pn, i0, i1, capital * fxo[0], ibkr)
        r = ledger(pn, i0, i1, capital, ibkr, fxo, fxc); total = r["days"][-1][1] if days else capital; money = lambda v: round(float(v), 2)
        trade = lambda q, **k: dict(who(q["i"]), bought=q["bought"], price=money(q["price"]), now=money(q["out"]), shares=round(float(q["n"]), 4), spent=money(q["spent"]), **k)
        out["accounts"][key] = dict(value=[[d, money(v)] for d, v in r["days"]], if_sold=money(total - r["exit"]), fees=money(r["paid"]), exit_fees=money(r["exit"]), cash=money(r["cash"]),
                                    held=[trade(q, pnl=money(q["value"] - q["spent"])) for q in r["held"]], closed=[trade(q, sold=q["sold"], pnl=money(q["pnl"])) for q in r["done"]],
                                    plan=dict(r["plan"], gap=round(r["plan"]["gap"], 5), buy=[who(i) for i in r["plan"]["buy"]], sell=[who(i) for i in r["plan"]["sell"]]))
    out["index"] = [[d, round(float(capital * pn.AC[t, pn.spy] / pn.AO[i0, pn.spy] * fxo[0] / fxc[t - i0]), 2)] for t, d in enumerate(days, i0)]
    return out


def company_names():
    with urllib.request.urlopen(NAMES_URL, timeout=60) as r:
        return {x["Symbol"].replace(".", "-"): x["Security"] for x in csv.DictReader(io.StringIO(r.read().decode()))}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--capital", type=float, required=True, help="模擬資金（英鎊）"); ap.add_argument("--out", required=True)
    ap.add_argument("--start", default=START, help="只供試行"); ap.add_argument("--sessions", type=int, default=SESSIONS, help="只供試行"); a = ap.parse_args()
    r = record(a.data, a.capital, a.start, a.sessions, names=company_names()); json.dump(r, open(a.out, "w"), ensure_ascii=False, indent=1)
    print("完成", r["done"], "/", r["sessions"], "個交易日；數據至", r["data_until"])
    for k, v in r["accounts"].items():
        print(k, "每日", v["value"], "全部賣出後 £", v["if_sold"], "已付收費 £", v["fees"], "離場收費 £", v["exit_fees"], "現金 £", v["cash"]); [print("   持有", x) for x in v["held"]]; [print("   已賣", x) for x in v["closed"]]; print("   下一步", v["plan"])
    print("大市", r["index"])
