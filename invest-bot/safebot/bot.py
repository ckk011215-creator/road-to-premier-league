"""主循環。每次 tick 依次做：查清舊訂單 → 取行情 → 對數 → 風控 → 到期才換倉 → 記錄。

設計原則：先寫低再落單；任何一步有疑問就停手；重啟多少次都不會重複買賣。
"""
import datetime as dt
import json
import os
import time

from . import risk, strategy
from .broker import BrokerError, Rejected, limit_price, write_json
from .config import ASSETS, CASH_LIKE
from .data import NY, DataError, validate
from .net import NetError, call

ORDER_LIFE = 600        # 訂單超過 10 分鐘未完成就取消（秒）
LOST_AFTER = 60         # 落單後超過這個時間券商仍查無此單，才當作沒有送達（秒）
WINDOW = ("10:00", "15:45")  # 只在這段紐約時間換倉，避開開市及收市時的混亂


class Store:
    """狀態檔及流水帳。狀態檔損壞時會拒絕啟動，不會自行重設。"""

    def __init__(self, folder):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, "state.json")

    def load(self):
        if not os.path.exists(self.path):
            return None
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        except ValueError:
            raise BrokerError(f"狀態檔 {self.path} 已損壞，請人手檢查，不會自動重設") from None

    def save(self, state):
        write_json(self.path, state)

    def log(self, event, **data):
        with open(os.path.join(self.folder, "journal.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(event=event, **data), ensure_ascii=False) + "\n")


class Memory(Store):
    """只存在記憶體，供回放及測試使用。"""

    def __init__(self):
        self.state, self.events = None, []

    def load(self):
        return self.state

    def save(self, state):
        self.state = state

    def log(self, event, **data):
        self.events.append(dict(event=event, **data))


def webhook(text):
    """把訊息送到環境變數 SAFEBOT_WEBHOOK 指定的網址（Slack、Discord 通用）。失敗不影響交易。"""
    print(text, flush=True)
    url = os.environ.get("SAFEBOT_WEBHOOK")
    if url:
        try:
            call("POST", url, body=dict(text=text, content=text), timeout=10)
        except NetError as e:
            print(f"通知未能送出：{type(e).__name__}", flush=True)


class Bot:
    def __init__(self, cfg, feed, broker, store, notify=webhook, now=lambda: dt.datetime.now(dt.timezone.utc), sleep=time.sleep):
        self.cfg, self.feed, self.broker, self.store = cfg, feed, broker, store
        self.notify, self.now, self.sleep = notify, now, sleep
        self.symbols = [*cfg["strategy"]["budgets"], cfg["strategy"]["cash_symbol"]]
        self.short = False   # 本輪是否有訂單未能全數成交
        self.weekly = False  # 是否剛完成一次檢查，需要報告
        self.state = store.load() or dict(
            id=self.now().strftime("%y%m%d%H%M%S"), mode=cfg["mode"], broker=cfg["broker"], created=self.now().isoformat(timespec="seconds"),
            seq=0, pending={}, expect=None, equity=0.0, deposits=0.0, nav=1.0, peak=1.0, day_open=1.0, day="", last_check="", signal=None,
            orders_today=0, traded_today=0.0, halted="", liquidate=False, paused="", history={}, sent={}, errors=0)
        if (self.state["mode"], self.state["broker"]) != (cfg["mode"], cfg["broker"]):
            raise BrokerError("狀態檔屬於另一個模式或券商，拒絕混用")

    # ---- 工具 ----
    def save(self):
        self.store.save(self.state)

    def log(self, event, **data):
        self.store.log(event, time=self.now().isoformat(timespec="seconds"), **data)

    def alert(self, text, key=None, hours=24):
        """重要訊息。同一個 key 在指定時間內只通知一次，避免洗版。"""
        t = self.now().timestamp()
        if key and t - self.state["sent"].get(key, 0) < hours * 3600:
            return
        if key:
            self.state["sent"][key] = t
        self.log("通知", text=text)
        self.notify(f"[SafeBot {'實盤' if self.broker.live else '模擬盤'}] {text}")

    # ---- 訂單 ----
    def send(self, symbol, shares, price):
        s = self.state
        s["seq"] += 1
        s["orders_today"] += 1
        oid = f"safebot-{s['id']}-{s['seq']:06d}"
        s["pending"][oid] = dict(symbol=symbol, shares=shares, time=self.now().timestamp())
        self.save()  # 先記低才落單：就算之後斷線或死機，重啟時仍可憑編號查回結果
        self.log("落單", id=oid, symbol=symbol, shares=shares, quote=price)
        try:
            self.broker.submit(oid, symbol, shares, limit_price(price, shares))
        except Rejected as e:
            del s["pending"][oid]
            self.save()
            self.alert(str(e), key=f"rejected {symbol}")
            self.short = True

    def settle(self, wait=0):
        """查清楚每張未完成訂單的結果。全部有結果才傳回 True。"""
        s, end = self.state, self.now().timestamp() + wait
        while True:
            for oid, o in list(s["pending"].items()):
                r, age = self.broker.status(oid), self.now().timestamp() - o["time"]
                if r["state"] == "open":
                    if age > ORDER_LIFE:
                        self.broker.cancel(oid)
                elif r["state"] != "missing" or age > LOST_AFTER:
                    self.book(oid, o, r)
            if not s["pending"] or self.now().timestamp() >= end:
                return not s["pending"]
            self.sleep(3)

    def book(self, oid, o, r):
        """把一張已有結果的訂單入帳。"""
        s, n = self.state, r["filled"] * (1 if o["shares"] > 0 else -1)
        if n and s["expect"]:
            q = s["expect"]["qty"]
            q[o["symbol"]] = q.get(o["symbol"], 0) + n
            s["expect"]["cash"] -= n * r["price"]
        if o["symbol"] != self.cfg["strategy"]["cash_symbol"]:
            s["traded_today"] += abs(n) * r["price"]
        self.short |= abs(n) < abs(o["shares"]) * 0.999
        del s["pending"][oid]
        self.save()
        self.log("成交" if n else "未成交", id=oid, symbol=o["symbol"], shares=n, price=r["price"], result=r["state"])

    def execute(self, orders, prices):
        """先賣後買；賣出全部成交才會買入。全部完成傳回 True，否則下次重新計算。"""
        for side in ([o for o in orders if o[1] < 0], [o for o in orders if o[1] > 0]):
            self.short = False
            for symbol, shares in side:
                self.send(symbol, shares, prices[symbol])
            if not self.settle(wait=90):
                for oid in list(self.state["pending"]):
                    self.broker.cancel(oid)
                self.settle(wait=30)
            if self.state["pending"] or self.short:
                return False
        return True

    # ---- 風控 ----
    def reconcile(self, cash, qty, prices, equity):
        """對數：帳戶必須同 bot 自己的紀錄一致。持倉有出入就停手；只有現金變動則當作存款或提款。

        淨值 nav 由 1 開始，只反映投資盈虧，不受存款及提款影響；回撤及停機線都以它計算。
        """
        s, base, alien = self.state, self.state["equity"] or equity, sorted(x for x in qty if x not in prices)
        if alien:
            self.pause(f"帳戶持有模型以外的資產：{', '.join(alien)}。請使用獨立帳戶；如剛更改過資產名單，請先把舊資產賣出")
            base = equity  # 無法估值，所以不計算這次的盈虧，避免誤觸停機線
        elif s["expect"]:
            was = s["expect"]["qty"]
            odd = [x for x in {*was, *qty} if abs(qty.get(x, 0) - was.get(x, 0)) * prices.get(x, 1e9) > max(1.0, equity * 0.001)]
            flow = cash - s["expect"]["cash"]
            if odd:
                self.pause(f"持倉出現不是由模型造成的變動：{', '.join(sorted(odd))}。可能是拆股、手動買賣，或者帳戶被入侵")
                base = equity
            elif abs(flow) > 0.006 * equity and base + flow > 0:  # 一般派息遠低於 0.6%，計作回報
                base += flow
                s["deposits"] += flow
                self.alert(f"偵測到{'存款' if flow > 0 else '提款'}約 ${abs(flow):,.0f}，不計入盈虧")
        else:
            s["deposits"] = equity
        s["expect"], s["equity"] = dict(cash=cash, qty=dict(qty)), equity
        s["nav"] *= equity / base

    def pause(self, why):
        if not self.state["paused"]:
            self.state["paused"] = why
            self.alert(f"已暫停交易，持倉不變：{why}。檢查後請執行 resume。")

    def new_day(self, today):
        s = self.state
        if s["day"] == today:
            return
        if s["day"]:
            s["peak"], s["day_open"] = max(s["peak"], s["nav"]), s["nav"]
        s["day"], s["orders_today"], s["traded_today"] = today, 0, 0.0

    # ---- 主循環 ----
    def tick(self):
        s, now, st, rk = self.state, self.now(), self.cfg["strategy"], self.cfg["risk"]
        if not self.settle():
            return "有訂單仍未有結果，今次不做任何事"
        look = max(st["lookbacks"])
        is_open, snap = self.feed.snapshot(self.symbols, now)
        validate(snap, now, is_open, look)
        today, prices = now.astimezone(NY).date().isoformat(), {k: q.price for k, q in snap.items()}
        self.broker.see(snap, today)
        cash, qty = self.broker.account()
        if cash < 0 or any(n < 0 for n in qty.values()):
            self.pause("帳戶出現負現金或沽空持倉")
        equity = cash + sum(n * prices.get(x, 0) for x, n in qty.items())
        if equity <= 0:
            raise BrokerError("帳戶沒有資金")
        self.new_day(today)
        self.reconcile(cash, qty, prices, equity)
        if self.broker.live and s["deposits"] > self.cfg["max_capital"]:
            self.pause(f"投入本金約 ${s['deposits']:,.0f}，超過設定的 max_capital ${self.cfg['max_capital']:,.0f}")

        # 停機線：再讀一次行情確認，避免被一個壞報價觸發
        if not s["halted"] and risk.drawdown(s["nav"], s["peak"]) >= rk["halt_drawdown"]:
            again = self.feed.snapshot(self.symbols, self.now())[1]
            nav = s["nav"] * (cash + sum(n * again[x].price for x, n in qty.items() if x in again)) / equity
            if risk.drawdown(nav, s["peak"]) >= rk["halt_drawdown"]:
                s["halted"], s["liquidate"] = f"{today} 由高位回撤 {risk.drawdown(nav, s['peak']):.1%}，觸及停機線", True
                self.alert(f"{s['halted']}。會賣出所有風險資產並停機，直至你執行 resume。")

        votes = {x: strategy.trend_votes(snap[x].closes, st["lookbacks"]) for x in st["budgets"]}
        targets = strategy.target_weights({x: snap[x].closes for x in st["budgets"]}, st)
        dates = snap[self.symbols[0]].dates
        s["signal"] = dict(date=dates[-1], votes={x: sum(v) for x, v in votes.items()}, targets=targets)
        fresh = sum(d > s["last_check"] for d in dates)  # 上次檢查之後新增的交易日數
        in_window = is_open and WINDOW[0] <= now.astimezone(NY).strftime("%H:%M") <= WINDOW[1]
        note = "監察中"
        if s["halted"] or s["paused"]:
            note = f"已停止交易：{s['halted'] or s['paused']}"
            if s["liquidate"] and is_open:
                sells = [(x, -n) for x, n in qty.items() if x in st["budgets"] and n * prices[x] >= strategy.DUST]
                if sells:
                    self.execute(sells, prices)  # 清倉只減風險，所以不受每日次數及金額上限限制
                else:
                    s["liquidate"] = False
        elif fresh >= st["check_every_sessions"] or not s["last_check"]:
            note = "已到檢查日，等候交易時段"
            if in_window:
                orders = strategy.plan_orders(equity, cash, qty, prices, targets, st, rk["min_order"])
                if s["nav"] < s["day_open"] * (1 - rk["pause_daily_loss"]):
                    orders = [o for o in orders if o[1] < 0]  # 單日急跌：今日只准賣，不准買
                    self.alert("單日跌幅超過上限，今日只賣不買", key="daily loss")
                    done = False
                else:
                    done = True
                try:
                    risk.check_orders(orders, equity, cash, qty, prices, self.cfg, s["orders_today"], s["traded_today"])
                except risk.RiskError as e:
                    self.pause(f"安全規則攔截了訂單：{e}")
                    orders, done = [], False
                if self.execute(orders, prices) and done:
                    s["last_check"] = dates[-1]
                    note = f"檢查完成，{len(orders)} 張訂單" if orders else "檢查完成，毋須交易"
                    self.log("檢查", signal=s["signal"], equity=round(equity, 2), orders=orders)
                    self.weekly = True
                else:
                    note = "換倉未完成，下次重新計算"

        e = s["expect"]
        s["equity"] = e["cash"] + sum(n * prices.get(x, 0) for x, n in e["qty"].items())
        s["nav"] *= s["equity"] / equity  # 交易成本
        if is_open or not s["history"]:
            s["history"][today] = [round(s["equity"], 2), round(s["nav"], 6)]
        s["errors"] = 0
        self.save()
        if self.weekly:  # 每次檢查完成都報告一次；收不到這個訊息，就代表 bot 可能已停止運行
            self.weekly = False
            self.alert(f"{note}\n{self.report()}")
        return note

    def safe_tick(self):
        """任何錯誤都不會令 bot 亂交易：行情或連線問題下次再試，程式錯誤則暫停等人檢查。"""
        s = self.state
        try:
            return self.tick()
        except (DataError, NetError, BrokerError) as e:
            s["errors"] += 1
            if s["errors"] >= 4:
                self.alert(f"連續 {s['errors']} 次未能完成檢查：{e}", key="trouble")
            note = f"今次略過：{e}"
        except Exception as e:  # noqa: BLE001  未預料的錯誤要停手，而不是帶病運行
            self.pause(f"程式錯誤（{type(e).__name__}：{e}）")
            note = f"程式錯誤，已暫停：{type(e).__name__}：{e}"
        self.log("錯誤", text=note)
        self.save()
        return note

    def report(self):
        """給人看的現況。"""
        s, st = self.state, self.cfg["strategy"]
        if not s["expect"]:
            return "未有紀錄。請先執行一次 run。"
        n, hist = len(st["lookbacks"]), s["history"]
        lines = [f"模式：{'實盤（真錢）' if self.broker.live else '模擬盤（不涉及真錢）'}，已運行 {len(hist)} 個交易日",
                 f"資產：${s['equity']:,.2f}（開始至今 {s['nav'] - 1:+.2%}，由高位回撤 {risk.drawdown(s['nav'], s['peak']):.1%}）",
                 f"現金：${s['expect']['cash']:,.2f}"]
        for x, shares in sorted(s["expect"]["qty"].items()):
            if shares:
                lines.append(f"  持有 {x}（{(ASSETS | CASH_LIKE).get(x, '模型以外')}）{shares:g} 股")
        if s["signal"]:
            lines.append(f"趨勢訊號（截至 {s['signal']['date']} 收市）：")
            lines += [f"  {x}（{ASSETS[x]}）{v}/{n} 票 → 目標 {s['signal']['targets'][x]:.1%}" for x, v in s["signal"]["votes"].items()]
        lines.append(f"上次檢查：{s['last_check'] or '未有'}（每 {st['check_every_sessions']} 個交易日一次）")
        if s["halted"] or s["paused"]:
            lines.append(f"狀態：已停止交易。{s['halted'] or s['paused']}")
        return "\n".join(lines)
