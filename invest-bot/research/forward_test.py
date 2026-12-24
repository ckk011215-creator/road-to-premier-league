"""前瞻測試：用模型凍結之後的新數據，以真正的 bot 程式行一次模擬盤（假錢）。

模型在 START 之前已經定案，之後的市場數據從未用過，所以這是唯一乾淨的考驗。
每次都由第一日重新行起，不用保存狀態。策略設定一改，這份紀錄便不再有效，所以程式會拒絕執行。

用法：先用 fetch_data.py --etf-only --raw 全新資料夾 --out DIR 取得最新價格，再執行
      python forward_test.py --data DIR --out paper.json
"""
import argparse, csv, datetime as dt, hashlib, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
from safebot import config, replay  # noqa: E402

START = "2026-12-18"
FROZEN = "4cc74b2c6ef3ca48"


def fingerprint(strategy):
    return hashlib.sha256(json.dumps(strategy, sort_keys=True).encode()).hexdigest()[:16]


def worst(nav):
    peak, low = 1.0, 0.0
    for x in nav:
        peak = max(peak, x); low = min(low, x / peak - 1)
    return low


def record(cfg, path, start=START):
    with open(path) as f:
        rows = [r for r in csv.DictReader(f) if r["date"] >= start]
    out = dict(updated=dt.datetime.now(dt.timezone.utc).date().isoformat(), start=start, capital=cfg["starting_cash"], days=len(rows))
    if not rows:
        return out
    bot = replay.run(cfg, path, start=start); s, h = bot.state, bot.state["history"]
    if list(h) != [r["date"] for r in rows]:
        sys.exit(f"bot 有交易日沒有完成檢查，紀錄不完整：{s['halted'] or s['paused'] or bot.store.events[-1]}")
    model = [v[1] for v in h.values()]
    stock = [float(r["SPY"]) / float(rows[0]["SPY"]) for r in rows]  # 模型在首日收市價入場，所以美股亦由首日收市價計起
    cash = 1.0
    for r in rows[1:]:
        cash *= 1 + float(r["CASH"])
    money, held = bot.broker.account(); last = rows[-1]; total = list(h.values())[-1][0]
    weights = {a: q * float(last[a]) / total for a, q in held.items() if a in last and q}
    return dict(out, last=rows[-1]["date"], model=dict(ret=model[-1] - 1, maxdd=worst(model)), stock=dict(ret=stock[-1] - 1, maxdd=worst(stock)), cash=dict(ret=cash - 1),
                weights=weights, stopped=s["halted"] or s["paused"] or "", fills=sum(e["event"] == "成交" for e in bot.store.events),
                series=[[r["date"], round(m, 5), round(x, 5)] for r, m, x in zip(rows, model, stock)])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default="data"); ap.add_argument("--out", default="paper.json"); ap.add_argument("--start", default=START, help="只供測試程式用"); a = ap.parse_args()
    cfg = config.load(f"{ROOT}/config.json")
    if fingerprint(cfg["strategy"]) != FROZEN:
        sys.exit(f"策略設定與凍結時不同（{fingerprint(cfg['strategy'])}），前瞻紀錄不再有效")
    r = record(cfg, f"{a.data}/etf.csv", a.start); json.dump(r, open(a.out, "w"), ensure_ascii=False)
    print({k: v for k, v in r.items() if k != "series"})
