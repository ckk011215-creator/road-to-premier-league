"""讀取及檢查設定檔。寫死在這裏的上限，設定檔只可以更嚴，不可以放寬。"""
import json
import os

ASSETS = {  # 白名單：不在這裏的代號一律不准買賣（槓桿、反向及個股都不在名單內）
    "SPY": "美國大型股", "VOO": "美國大型股", "IVV": "美國大型股", "VTI": "美國全市場股票",
    "EFA": "其他已發展國家股票", "VEA": "其他已發展國家股票", "IEFA": "其他已發展國家股票",
    "IEF": "美國中期國債", "VGIT": "美國中期國債",
    "GLD": "黃金", "IAU": "黃金", "GLDM": "黃金",
    "DBC": "大宗商品", "PDBC": "大宗商品",
    "IBIT": "Bitcoin", "FBTC": "Bitcoin", "BITB": "Bitcoin",
}
CASH_LIKE = {"SGOV": "短期國庫券", "BIL": "短期國庫券", "SHV": "短期國庫券"}
CRYPTO = {"IBIT", "FBTC", "BITB"}
MAX_CRYPTO = 0.05               # 加密貨幣佔資金的上限
HARD = {"halt_drawdown": 0.15, "pause_daily_loss": 0.05, "max_daily_turnover": 1.5, "max_orders_per_day": 20}
LIVE_PHRASE = "REAL-MONEY"      # 實盤必須先把環境變數 SAFEBOT_LIVE 設定為這句
MIN_PAPER_DAYS = 60             # 實盤之前最少要有這麼多個交易日的模擬盤紀錄

KEYS = {"mode", "broker", "data", "starting_cash", "max_capital", "dividend_tax", "strategy", "costs", "risk"}
STRATEGY_KEYS = {"budgets", "lookbacks", "check_every_sessions", "band", "cash_symbol", "cash_reserve", "whole_shares"}


class ConfigError(Exception):
    pass


def need(ok, msg):
    if not ok:
        raise ConfigError(msg)


def check(cfg, env=os.environ):
    need(set(cfg) == KEYS, f"設定項目不符，多了或缺少：{sorted(set(cfg) ^ KEYS)}")
    st, rk = cfg["strategy"], cfg["risk"]
    need(set(st) == STRATEGY_KEYS, f"strategy 項目不符，多了或缺少：{sorted(set(st) ^ STRATEGY_KEYS)}")
    need(set(rk) == {*HARD, "min_order"}, f"risk 項目不符，多了或缺少：{sorted(set(rk) ^ {*HARD, 'min_order'})}")
    need(cfg["mode"] in ("paper", "live"), "mode 只可以是 paper 或 live")
    need(cfg["broker"] in ("local", "alpaca"), "broker 只可以是 local 或 alpaca")
    need(cfg["data"] and set(cfg["data"]) <= {"yahoo", "alpaca"}, "data 只可以是 yahoo 或 alpaca")
    b = st["budgets"]
    need(b and set(b) <= set(ASSETS), f"不在白名單的資產：{sorted(set(b) - set(ASSETS))}")
    need(st["cash_symbol"] in CASH_LIKE, f"cash_symbol 只可以是 {sorted(CASH_LIKE)}")
    need(all(0 < x <= 0.5 for x in b.values()), "每項資產比例必須大於 0，並且不超過 50%（不可沽空或過度集中）")
    need(sum(b.values()) <= 1 + 1e-9, "資產比例總和超過 100%（不可用槓桿）")
    need(sum(x for s, x in b.items() if s in CRYPTO) <= MAX_CRYPTO + 1e-9, f"加密貨幣合計不可以超過 {MAX_CRYPTO:.0%}")
    need(st["lookbacks"] and all(20 <= n <= 300 for n in st["lookbacks"]), "lookbacks 必須在 20 至 300 日之間（短線交易會輸給手續費）")
    need(st["check_every_sessions"] >= 5, "最密每 5 個交易日檢查一次")
    need(0.005 <= st["band"] <= 0.1 and 0.005 <= st["cash_reserve"] <= 0.2, "band 或 cash_reserve 不合理")
    for k, v in HARD.items():
        need(0 < rk[k] <= v, f"{k} 必須大於 0，並且不可以超過 {v}")
    need(rk["min_order"] >= 1 and cfg["starting_cash"] > 0 and cfg["max_capital"] > 0, "min_order、starting_cash 或 max_capital 不合理")
    need(0 <= cfg["dividend_tax"] <= 0.5, "dividend_tax 必須在 0 至 0.5 之間")
    need(cfg["costs"].get("default", -1) >= 0 and all(0 <= c <= 0.02 for c in cfg["costs"].values()), "costs 必須有 default，並且在 0 至 2% 之間")
    if cfg["mode"] == "live":
        need(cfg["broker"] != "local", "local 是模擬戶口，不能用於實盤")
        need(len(set(cfg["data"])) >= 2, "實盤必須同時使用 yahoo 及 alpaca 兩個數據來源互相核對")
        need(env.get("SAFEBOT_LIVE") == LIVE_PHRASE, f"實盤未獲確認：請先把環境變數 SAFEBOT_LIVE 設定為 {LIVE_PHRASE}")
    return cfg


def load(path):
    with open(path, encoding="utf-8") as f:
        return check(json.load(f))
