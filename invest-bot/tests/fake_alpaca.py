"""假的 Alpaca 伺服器，只在本機運行，用來測試接口及各種故障。格式按官方 alpaca-py 套件的欄位製作。"""
import json
import threading
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeAlpaca:
    def __init__(self, cash=10000.0):
        self.cash, self.qty, self.orders, self.log = cash, {}, {}, []
        self.quotes, self.bars, self.is_open, self.stamp = {}, {}, True, "2026-12-24T20:30:00Z"
        self.lose_reply = set()  # 收到訂單並成交，但回覆中途斷線
        self.refuse, self.stuck, self.partial, self.no_sip = set(), set(), {}, False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, obj=None):
                raw = b"" if obj is None else json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def route(self):
                u = urllib.parse.urlparse(self.path)
                args = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size)) if size else {}
                if self.headers.get("APCA-API-KEY-ID") != "key" or self.headers.get("APCA-API-SECRET-KEY") != "secret":
                    return self.reply(403, dict(message="forbidden."))
                code, obj = fake.answer(self.command, u.path, args, body)
                if code == "drop":
                    return self.connection.close()
                self.reply(code, obj)

            do_GET = do_POST = do_DELETE = route

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def fill(self, o, n):
        sign = 1 if o["side"] == "buy" else -1
        price = self.quotes[o["symbol"]]
        self.qty[o["symbol"]] = round(self.qty.get(o["symbol"], 0) + sign * n, 9)
        self.cash -= sign * n * price
        o.update(filled_qty=str(float(o["filled_qty"]) + n), filled_avg_price=str(price))

    def answer(self, method, path, args, body):
        self.log.append((method, path, args or body))
        if path == "/v2/account":
            eq = self.cash + sum(n * self.quotes[s] for s, n in self.qty.items())
            return 200, dict(id=str(uuid.uuid4()), account_number="PA000", status="ACTIVE", currency="USD", cash=f"{self.cash:.2f}", equity=f"{eq:.2f}",
                             buying_power=f"{self.cash * 2:.2f}", trading_blocked=False, account_blocked=False, trade_suspended_by_user=False)
        if path == "/v2/positions":
            return 200, [dict(asset_id=str(uuid.uuid4()), symbol=s, exchange="ARCA", asset_class="us_equity", avg_entry_price="1", qty=str(n), side="long" if n > 0 else "short",
                              cost_basis="1", market_value=str(n * self.quotes[s]), current_price=str(self.quotes[s])) for s, n in self.qty.items() if n]
        if path == "/v2/clock":
            return 200, dict(timestamp=self.stamp, is_open=self.is_open, next_open=self.stamp, next_close=self.stamp)
        if path == "/v2/orders" and method == "POST":
            return self.order(body)
        if path == "/v2/orders:by_client_order_id":
            o = self.orders.get(args["client_order_id"])
            return (200, o) if o else (404, dict(code=40410000, message="order not found"))
        if path.startswith("/v2/orders/") and method == "DELETE":
            for o in self.orders.values():
                if o["id"] == path.split("/")[-1]:
                    if o["status"] in ("filled", "canceled"):
                        return 422, dict(message="order is not cancelable")
                    o["status"] = "canceled"
                    return 204, None
            return 404, dict(message="order not found")
        if path == "/v2/stocks/bars":
            if args["feed"] == "sip" and self.no_sip:
                return 403, dict(message="subscription does not permit querying recent SIP data")
            rows = [(s, b) for s in args["symbols"].split(",") for b in self.bars[s]]
            i = int(args.get("page_token", 0))
            out = {}
            for s, (day, close) in rows[i:i + 700]:  # 分頁，測試會否漏數據
                out.setdefault(s, []).append(dict(t=f"{day}T05:00:00Z", o=close, h=close, l=close, c=close, v=1000, n=10, vw=close))
            return 200, dict(bars=out, next_page_token=str(i + 700) if i + 700 < len(rows) else None)
        if path == "/v2/stocks/quotes/latest":
            return 200, dict(quotes={s: dict(t=self.stamp, ax="V", ap=self.quotes[s], bx="V", bp=self.quotes[s], bs=1, c=["R"], z="B", **{"as": 1}) for s in args["symbols"].split(",")})
        if path == "/v2/stocks/trades/latest":
            return 200, dict(trades={s: dict(t=self.stamp, x="V", p=self.quotes[s], s=100, c=["@"], i=1, z="B") for s in args["symbols"].split(",")})
        return 404, dict(message="unknown path " + path)

    def order(self, b):
        s, n = b["symbol"], float(b["qty"])
        if b["client_order_id"] in self.orders:
            return 422, dict(code=40010001, message="client_order_id must be unique")
        if s in self.refuse:
            return 422, dict(message=f"asset {s} is not fractionable")
        if b["side"] == "sell" and n > self.qty.get(s, 0) + 1e-9:
            return 403, dict(message="insufficient qty available for order")
        if b["side"] == "buy" and n * float(b["limit_price"]) > self.cash + 1e-6:
            return 403, dict(message="insufficient buying power")
        assert b["type"] == "limit" and b["time_in_force"] == "day", "只應使用當日有效的限價單"
        o = dict(id=str(uuid.uuid4()), client_order_id=b["client_order_id"], created_at=self.stamp, updated_at=self.stamp, submitted_at=self.stamp, asset_id=str(uuid.uuid4()),
                 symbol=s, asset_class="us_equity", qty=b["qty"], filled_qty="0", filled_avg_price=None, order_class="simple", type="limit", side=b["side"],
                 time_in_force="day", limit_price=b["limit_price"], status="new", extended_hours=False)
        self.orders[b["client_order_id"]] = o
        good = self.quotes[s] <= float(b["limit_price"]) if b["side"] == "buy" else self.quotes[s] >= float(b["limit_price"])
        if s in self.partial:
            self.fill(o, round(n * self.partial.pop(s), 9))
            o["status"] = "partially_filled"
        elif s not in self.stuck and good:
            self.fill(o, n)
            o["status"] = "filled"
        if s in self.lose_reply:
            self.lose_reply.discard(s)
            return "drop", None
        return 200, o
