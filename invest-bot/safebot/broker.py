"""券商接口。每個接口只需要四個動作：account、submit、status、cancel。

落單時由 bot 自己提供訂單編號，斷線後可以用編號查回結果，所以不會重複落單。
"""
import json
import math
import os

from .net import HttpError, NetError, call

SLIP = 0.005  # 限價與報價的最大差距：寧願不成交，也不接受離譜價格


class BrokerError(Exception):
    """帳戶狀態不正常。"""


class Rejected(BrokerError):
    """券商明確拒絕了訂單。"""


def limit_price(price, shares):
    """買入最高出價、賣出最低收價；美國股票報價以一仙為單位。"""
    return math.ceil(price * (1 + SLIP) * 100 - 1e-6) / 100 if shares > 0 else math.floor(price * (1 - SLIP) * 100 + 1e-6) / 100


class LocalPaper:
    """本機模擬戶口：以當時報價即時成交，並扣除成本；股息在除息日扣稅後入帳。不涉及真錢。"""

    live = False

    def __init__(self, path, start_cash, costs, tax=0.0):
        self.path, self.costs, self.tax, self.quotes = path, costs, tax, {}
        self.a = dict(cash=float(start_cash), qty={}, orders={}, held={}, paid=[])
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.a = json.load(f)

    def save(self):
        if self.path:
            write_json(self.path, self.a)

    def see(self, quotes, today):
        """接收最新報價，並派發股息：以除息日開市前的持倉計算，扣稅後入帳，每次只派一次。"""
        self.quotes, a = quotes, self.a
        a["held"].setdefault(today, dict(a["qty"]))
        for old in sorted(a["held"])[:-15]:
            del a["held"][old]
        for s, q in quotes.items():
            for day, amount in q.dividends.items():
                tag, seen = f"{s} {day}", [d for d in a["held"] if d >= day]
                if min(a["held"]) < day <= today and tag not in a["paid"]:
                    a["cash"] += a["held"][min(seen)].get(s, 0) * amount * (1 - self.tax)
                    a["paid"].append(tag)
        self.save()

    def account(self):
        return self.a["cash"], {s: n for s, n in self.a["qty"].items() if n}

    def submit(self, oid, symbol, shares, limit):
        if oid in self.a["orders"]:
            return
        price, held = self.quotes[symbol].price, self.a["qty"].get(symbol, 0.0)
        cost = abs(shares) * price * self.costs.get(symbol, self.costs["default"])
        if held + shares < -1e-9 or self.a["cash"] - shares * price - cost < 0:
            raise Rejected(f"{symbol}：持倉或現金不足")
        left = held + shares
        self.a["qty"][symbol] = left if left > 1e-9 else 0.0
        self.a["cash"] -= shares * price + cost
        self.a["orders"][oid] = dict(state="filled", filled=abs(shares), price=price)
        for old in list(self.a["orders"])[:-200]:
            del self.a["orders"][old]
        self.save()

    def status(self, oid):
        return self.a["orders"].get(oid) or dict(state="missing", filled=0.0, price=0.0)

    def cancel(self, oid):
        pass


class Alpaca:
    """Alpaca 證券戶口。預設連接官方模擬盤網址；只有 live=True 才會連接真實戶口。"""

    PAPER, LIVE = "https://paper-api.alpaca.markets", "https://api.alpaca.markets"
    DEAD = {"canceled", "expired", "rejected", "suspended", "done_for_day", "replaced"}  # 不會再成交的狀態

    def __init__(self, key, secret, live=False, url=None):
        self.live, self.url = live, url or (self.LIVE if live else self.PAPER)
        self.headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}

    def ask(self, method, path, **kw):
        return call(method, f"{self.url}/v2/{path}", headers=self.headers, **kw)

    def see(self, quotes, today):
        pass

    def account(self):
        a = self.ask("GET", "account")
        if a.get("trading_blocked") or a.get("account_blocked") or a.get("trade_suspended_by_user"):
            raise BrokerError("券商已暫停這個帳戶的交易權限")
        if a.get("currency", "USD") != "USD":
            raise BrokerError("只支援美元帳戶")
        return float(a["cash"]), {p["symbol"]: float(p["qty"]) for p in self.ask("GET", "positions")}

    def submit(self, oid, symbol, shares, limit):
        body = dict(symbol=symbol, qty=f"{abs(shares):.9f}".rstrip("0").rstrip("."), side="buy" if shares > 0 else "sell", type="limit",
                    limit_price=f"{limit:.2f}", time_in_force="day", client_order_id=oid)
        try:
            self.ask("POST", "orders", body=body)
        except HttpError as e:
            if 400 <= e.status < 500 and e.status != 408:
                if self.status(oid)["state"] != "missing":
                    return  # 券商早已收到同一編號的訂單
                raise Rejected(f"{symbol} 訂單被拒：{e}") from None
            raise NetError(f"{symbol} 落單後未能確認結果：{e}") from None

    def find(self, oid):
        try:
            return self.ask("GET", "orders:by_client_order_id", params=dict(client_order_id=oid))
        except HttpError as e:
            if e.status == 404:
                return None
            raise

    def status(self, oid):
        o = self.find(oid)
        if o is None:
            return dict(state="missing", filled=0.0, price=0.0)
        state = "filled" if o["status"] == "filled" else "dead" if o["status"] in self.DEAD else "open"
        return dict(state=state, filled=float(o.get("filled_qty") or 0), price=float(o.get("filled_avg_price") or 0))

    def cancel(self, oid):
        o = self.find(oid)
        if o:
            try:
                self.ask("DELETE", f"orders/{o['id']}")
            except HttpError as e:
                if e.status not in (404, 422):  # 已成交或已取消，毋須處理
                    raise


def write_json(path, obj):
    """先寫臨時檔再替換，寫到一半斷電也不會損壞原檔。"""
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
