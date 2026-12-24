"""安全測試：不需要網絡、密鑰或第三方套件。執行：python -m unittest discover -s tests"""
import contextlib
import copy
import csv
import datetime as dt
import io
import json
import math
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.dirname(os.path.abspath(__file__))]

from fake_alpaca import FakeAlpaca  # noqa: E402
from safebot import __main__ as cli  # noqa: E402
from safebot import config, data, net, replay, risk, strategy  # noqa: E402
from safebot.bot import Bot, Memory, Store  # noqa: E402
from safebot.broker import Alpaca, BrokerError, LocalPaper, limit_price  # noqa: E402

CFG = config.load(os.path.join(ROOT, "config.json"))
ST = CFG["strategy"]
SYMS = [*ST["budgets"], ST["cash_symbol"]]
UTC = dt.timezone.utc


def weekdays(n, last=dt.date(2026, 12, 23)):
    out, d = [], last
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= dt.timedelta(days=1)
    return out[::-1]


class Market:
    """可以任意操控的假市場，同時充當時鐘。"""

    def __init__(self, days=420, trend=0.0005, noise=0.004, seed=1):
        rng = random.Random(seed)
        self.days = weekdays(days)
        self.px = {}
        for s in SYMS:
            level, out = 100.0, []
            for _ in self.days:
                level *= 1 + (0.00015 if s == "SGOV" else trend + rng.gauss(0, noise))
                out.append(level)
            self.px[s] = out
        self.i, self.now_, self.open, self.queue, self.div = 300, None, True, [], {}
        self.go(300)

    def go(self, i, hhmm=(15, 30)):
        self.i = i
        self.now_ = dt.datetime.combine(dt.date.fromisoformat(self.days[i]), dt.time(*hhmm), data.NY)

    def now(self):
        return self.now_

    def sleep(self, seconds):
        self.now_ += dt.timedelta(seconds=seconds)

    def price(self, s):
        return self.px[s][self.i]

    def snapshot(self, symbols, now):
        if self.queue:
            fault = self.queue.pop(0)
            if isinstance(fault, Exception):
                raise fault
            return True, {s: self.quote(s, fault.get(s, 1.0)) for s in symbols}
        return self.open, {s: self.quote(s) for s in symbols}

    def quote(self, s, factor=1.0):
        i = self.i
        return data.Quote(self.days[max(0, i - 400):i], self.px[s][max(0, i - 400):i], self.px[s][i - 1], self.price(s) * factor, self.now_, self.div.get(s, {}))


def make(market, cfg=CFG, store=None, broker=None, **kw):
    broker = broker or LocalPaper(None, cfg["starting_cash"], cfg["costs"])
    bot = Bot(cfg, market, broker, store or Memory(), notify=kw.pop("notify", lambda t: None), now=market.now, sleep=market.sleep)
    return bot


def tweak(**kw):
    cfg = copy.deepcopy(CFG)
    for k, v in kw.items():
        a, _, b = k.partition("__")
        if b:
            cfg[a][b] = v
        else:
            cfg[a] = v
    return cfg


class ConfigTest(unittest.TestCase):
    def bad(self, text, env=None, **kw):
        with self.assertRaisesRegex(config.ConfigError, text):
            config.check(tweak(**kw), env or {})

    def test_limits_cannot_be_loosened(self):
        self.bad("槓桿", strategy__budgets={"SPY": 0.5, "IEF": 0.5, "GLD": 0.2})
        self.bad("沽空", strategy__budgets={"SPY": -0.1, "IEF": 0.5})
        self.bad("白名單", strategy__budgets={"TQQQ": 0.3})
        self.bad("加密貨幣", strategy__budgets={"IBIT": 0.06})
        self.bad("加密貨幣", strategy__budgets={"IBIT": 0.03, "FBTC": 0.03})
        self.bad("halt_drawdown", risk__halt_drawdown=0.3)
        self.bad("max_orders_per_day", risk__max_orders_per_day=500)
        self.bad("手續費", strategy__lookbacks=[5])
        self.bad("5 個交易日", strategy__check_every_sessions=1)
        extra = tweak()
        extra["leverage"] = 3
        with self.assertRaisesRegex(config.ConfigError, "leverage"):
            config.check(extra, {})

    def test_small_bitcoin_etf_sleeve_is_allowed(self):
        config.check(tweak(strategy__budgets={"SPY": 0.35, "IEF": 0.30, "IBIT": 0.025}), {})

    def test_live_needs_explicit_confirmation(self):
        self.bad("模擬戶口", mode="live")
        two = ["alpaca", "yahoo"]
        self.bad("兩個數據來源", {"SAFEBOT_LIVE": config.LIVE_PHRASE}, mode="live", broker="alpaca", data=["yahoo"])
        self.bad("未獲確認", mode="live", broker="alpaca", data=two)
        self.bad("未獲確認", {"SAFEBOT_LIVE": "yes"}, mode="live", broker="alpaca", data=two)
        config.check(tweak(mode="live", broker="alpaca", data=two), {"SAFEBOT_LIVE": config.LIVE_PHRASE})


class StrategyTest(unittest.TestCase):
    def test_votes(self):
        up = [100 + i for i in range(300)]
        self.assertEqual(strategy.trend_votes(up, ST["lookbacks"]), [True] * 4)
        self.assertEqual(strategy.trend_votes(up[::-1], ST["lookbacks"]), [False] * 4)
        self.assertEqual(strategy.trend_votes(up[:100], ST["lookbacks"]), [True, False, False, False])

    def test_random_plans_are_always_safe(self):
        """隨機持倉、價格及目標：計劃必定通過風險閘門，並且真的令持倉接近目標。"""
        rng = random.Random(5)
        for k in range(4000):
            st = dict(ST, whole_shares=k % 4 == 0)
            price = {s: rng.uniform(20, 700) for s in SYMS}
            raw = {s: rng.random() * rng.choice([0, 0, 1]) for s in SYMS}
            total = max(sum(raw.values()), 1e-9) / rng.uniform(0.0, 0.99)
            equity = 10 ** rng.uniform(3.3, 6)
            qty = {s: x / total * equity / price[s] for s, x in raw.items() if x}  # 券商不會列出沒有持有的資產
            cash = equity - sum(n * price[s] for s, n in qty.items())
            target = {s: b * rng.randrange(5) / 4 for s, b in st["budgets"].items()}
            orders = strategy.plan_orders(equity, cash, qty, price, target, st, 5)
            risk.check_orders(orders, equity, cash, qty, price, dict(CFG, strategy=st, risk=dict(CFG["risk"], max_daily_turnover=9)))
            self.assertEqual(orders, sorted(orders, key=lambda o: o[1] * price[o[0]]), "必須先賣後買")
            for s, n in orders:
                cash -= n * price[s]
                qty[s] = qty.get(s, 0) + n
            self.assertGreater(cash, 0)
            qty = {s: qty.get(s, 0) for s in SYMS}
            short = sum(target.values()) > 0.9 or cash + qty["SGOV"] * price["SGOV"] < 0.03 * equity
            for s, w in target.items():
                gap, share = w - qty[s] * price[s] / equity, price[s] / equity * st["whole_shares"]  # 只買整股時，容許相差一股
                self.assertGreater(gap, -0.0301)
                if not short:
                    self.assertLess(gap, 0.0201 + share)
                if w == 0:
                    self.assertLess(qty[s] * price[s], strategy.DUST)

    def test_no_peeking_at_today(self):
        """今日的價格無論怎樣變，都不會影響今日的訊號。"""
        a, b = Market(), Market()
        for s in SYMS:
            b.px[s][b.i] *= 1.1
        x, y = make(a), make(b)
        x.tick(), y.tick()
        self.assertEqual(x.state["signal"], y.state["signal"])
        self.assertLess(x.state["signal"]["date"], a.days[a.i])


class RiskTest(unittest.TestCase):
    def check(self, orders, text, qty=None, cash=10000.0, equity=10000.0, **kw):
        with self.assertRaisesRegex(risk.RiskError, text):
            risk.check_orders(orders, equity, cash, qty or {}, {s: 100.0 for s in [*SYMS, "TSLA"]}, CFG, **kw)

    def test_gate(self):
        self.check([("TSLA", 1)], "白名單")
        self.check([("SPY", -1)], "沽空")
        self.check([("SPY", -11)], "沽空", qty={"SPY": 10})
        self.check([("SPY", 40)], "超過上限")
        self.check([("SGOV", 100)], "借錢")
        self.check([("SPY", math.nan)], "不正常")
        self.check([("SPY", 1)], "次數|數目", orders_today=15)
        self.check([("SPY", 10)], "交易額", traded_today=14500.0)

    def test_limit_price_is_protective(self):
        self.assertEqual(limit_price(100, 1), 100.5)
        self.assertEqual(limit_price(100, -1), 99.5)


class DataTest(unittest.TestCase):
    def snap(self):
        m = Market()
        return m, m.snapshot(SYMS, m.now())[1]

    def bad(self, text, change, is_open=True):
        m, snap = self.snap()
        change(snap)
        with self.assertRaisesRegex(data.DataError, text):
            data.validate(snap, m.now(), is_open, 252)

    def test_good_data_passes(self):
        m, snap = self.snap()
        data.validate(snap, m.now(), True, 252)

    def test_bad_data_is_refused(self):
        def cut(k):
            def f(snap):
                for q in snap.values():
                    del q.dates[-k:], q.closes[-k:]
            return f
        self.bad("過期", cut(6))
        self.bad("不一致", lambda s: (s["GLD"].dates.pop(), s["GLD"].closes.pop()))
        self.bad("不足", lambda s: [q.dates.__delitem__(slice(0, 100)) or q.closes.__delitem__(slice(0, 100)) for q in s.values()])
        self.bad("無效", lambda s: s["SPY"].closes.__setitem__(-3, math.nan))
        self.bad("無效", lambda s: setattr(s["SPY"], "price", 0.0))
        self.bad("拆股", lambda s: s["SPY"].closes.__setitem__(slice(0, 200), [x * 2 for x in s["SPY"].closes[:200]]))
        self.bad("壞報價", lambda s: setattr(s["SPY"], "price", s["SPY"].price * 1.5))
        self.bad("報價已過期", lambda s: setattr(s["SPY"], "time", s["SPY"].time - dt.timedelta(hours=1)))

    def test_unfinished_bar_is_dropped(self):
        rows = [("2026-12-22", 1.0), ("2026-12-23", 2.0)]
        at = lambda h, m: dt.datetime(2026, 12, 23, h, m, tzinfo=data.NY)
        self.assertEqual(len(data.completed(rows, at(15, 59))), 1)
        self.assertEqual(len(data.completed(rows, at(16, 31))), 2)

    def test_two_sources_must_agree(self):
        m, a = self.snap()
        b = m.snapshot(SYMS, m.now())[1]
        data.cross_check(a, b)
        b["SPY"].price *= 1.02
        with self.assertRaisesRegex(data.DataError, "相差"):
            data.cross_check(a, b)

    def test_yahoo_format(self):
        now = dt.datetime(2026, 12, 23, 15, 30, tzinfo=data.NY)
        t = [int(dt.datetime.fromisoformat(d + "T14:30:00+00:00").timestamp()) for d in weekdays(5)]
        def reply(*a, **k):
            return {"chart": {"error": None, "result": [{
                "meta": {"regularMarketPrice": 105.0, "regularMarketTime": int(now.timestamp()) - 60,
                         "currentTradingPeriod": {"regular": {"start": int(now.timestamp()) - 9999, "end": int(now.timestamp()) + 1800}}},
                "timestamp": t, "events": {"dividends": {"1": {"amount": 0.31, "date": t[-2]}}},
                "indicators": {"quote": [{"close": [100.0, 101.0, None, 103.0, 104.0]}], "adjclose": [{"adjclose": [99.0, 100.0, None, 103.0, 104.0]}]}}]}}
        with mock.patch.object(data, "call", reply):
            is_open, snap = data.Yahoo().snapshot(["SPY"], now)
            self.assertTrue(is_open)
            q = snap["SPY"]
            self.assertEqual((q.closes, q.last_close, q.price), ([99.0, 100.0, 103.0], 103.0, 105.0))  # 缺漏及未完結的日線都被剔除
            self.assertEqual(q.dividends, {weekdays(5)[-2]: 0.31})
            self.assertFalse(data.Yahoo().snapshot(["SPY"], now + dt.timedelta(minutes=40))[0])
        with mock.patch.object(data, "call", lambda *a, **k: {"chart": {"result": None}}), self.assertRaises(data.DataError):
            data.Yahoo().snapshot(["SPY"], now)


class PaperBrokerTest(unittest.TestCase):
    def test_accounting_identity(self):
        """現金加持倉的變動，必須等於買賣盈虧減去成本，一仙都不可以憑空出現。"""
        m, rng = Market(), random.Random(3)
        b, fees = LocalPaper(None, 10000, CFG["costs"]), 0.0
        gain = 0.0
        for k in range(300, 400):
            old = {s: m.price(s) for s in SYMS}
            m.go(k)
            gain += sum(n * (m.price(s) - old[s]) for s, n in b.account()[1].items())
            b.see(m.snapshot(SYMS, m.now())[1], m.days[k])
            s, n = rng.choice(SYMS), rng.uniform(-5, 5)
            with contextlib.suppress(BrokerError):
                b.submit(f"x{k}", s, n, 0)
                fees += abs(n) * m.price(s) * CFG["costs"].get(s, CFG["costs"]["default"])
            cash, qty = b.account()
            self.assertGreaterEqual(min([cash, *qty.values()]), 0)
            self.assertAlmostEqual(cash + sum(n * m.price(s) for s, n in qty.items()), 10000 + gain - fees, places=6)

    def test_same_order_twice_only_counts_once(self):
        m, b = Market(), LocalPaper(None, 10000, CFG["costs"])
        b.see(m.snapshot(SYMS, m.now())[1], m.days[m.i])
        b.submit("a", "SPY", 3, 0), b.submit("a", "SPY", 3, 0)
        self.assertEqual(b.account()[1], {"SPY": 3})

    def test_dividend_paid_once_after_tax(self):
        m, b = Market(), LocalPaper(None, 10000, dict(default=0.0), tax=0.30)
        see = lambda: b.see(m.snapshot(SYMS, m.now())[1], m.days[m.i])
        see(), b.submit("a", "SPY", 10, 0)
        m.go(301), see()                          # 除息日朝早，派息消息未出現
        b.submit("b", "SPY", 5, 0)                # 除息日當日才買入的 5 股沒有股息
        before = b.account()[0]
        m.div = {"SPY": {m.days[300]: 9.0, m.days[301]: 1.0, m.days[305]: 9.0}}
        see(), see()
        self.assertAlmostEqual(b.account()[0] - before, 10 * 1.0 * 0.70)
        m.go(302), see()
        self.assertAlmostEqual(b.account()[0] - before, 7.0)


class BotTest(unittest.TestCase):
    def value(self, bot, m):
        cash, qty = bot.broker.account()
        return {s: qty.get(s, 0) * m.price(s) / bot.state["equity"] for s in SYMS} | {"cash": cash / bot.state["equity"]}

    def test_first_run_reaches_target_then_stays_quiet(self):
        m = Market()
        bot = make(m)
        self.assertIn("檢查完成", bot.tick())
        got = self.value(bot, m)
        for s, w in bot.state["signal"]["targets"].items():
            self.assertAlmostEqual(got[s], w, delta=0.021)
        self.assertGreater(got["cash"], 0.004)
        n = bot.state["seq"]
        for _ in range(5):
            bot.tick()
        for k in range(1, 5):
            m.go(300 + k), bot.tick()
        self.assertEqual(bot.state["seq"], n, "未到檢查日不應有任何訂單")
        m.go(305)
        self.assertIn("檢查完成", bot.tick())

    def test_only_trades_inside_window(self):
        m = Market()
        bot = make(m)
        for hhmm in ((9, 35), (15, 50), (3, 0)):
            m.go(300, hhmm)
            self.assertIn("等候", bot.tick())
        m.go(300)
        m.open = False
        self.assertIn("等候", bot.tick())
        self.assertEqual(bot.state["seq"], 0)

    def crash(self, m, k, size):
        for s in ST["budgets"]:
            m.px[s][k:] = [x * size for x in m.px[s][k:]]

    def test_kill_switch_sells_everything_and_stays_off(self):
        with tempfile.TemporaryDirectory() as d:
            m, said = Market(), []
            broker = LocalPaper(os.path.join(d, "account.json"), 10000, CFG["costs"])
            make(m, store=Store(d), broker=broker, notify=said.append).tick()
            self.crash(m, 301, 0.92), self.crash(m, 302, 0.92)
            for k in (301, 302, 303):
                m.go(k)
                make(m, store=Store(d), broker=LocalPaper(broker.path, 0, CFG["costs"]), notify=said.append).tick()  # 每次都模擬重新啟動
            self.assertTrue(any("停機線" in t for t in said))
            bot = make(m, store=Store(d), broker=LocalPaper(broker.path, 0, CFG["costs"]))
            self.assertTrue(set(bot.broker.account()[1]) <= {"SGOV"})
            n = bot.state["seq"]
            for k in range(304, 330):
                m.go(k), bot.tick()
            self.assertEqual(bot.state["seq"], n)
            self.assertIn("停止", bot.tick())
            bot.state.update(halted="", liquidate=False, peak=bot.state["nav"])
            self.assertIn("檢查完成", bot.tick())

    def test_one_bad_quote_does_not_trigger_kill_switch(self):
        m = Market()
        bot = make(m)
        bot.tick()
        m.go(301)
        m.queue = [{s: 0.82 for s in ST["budgets"]}]  # 只有第一次讀數是錯的
        bot.tick()
        self.assertFalse(bot.state["halted"])
        self.assertGreater(len(bot.broker.account()[1]), 1)

    def test_big_down_day_only_sells(self):
        m = Market()
        bot = make(m)
        bot.tick()
        bot.state["last_check"] = ""  # 令今日成為檢查日
        self.crash(m, 301, 0.93)
        m.go(301)
        bot.tick()
        self.assertTrue(all(e["shares"] < 0 for e in bot.store.events if e["event"] == "落單" and e["time"][:10] == m.days[301]))
        self.assertEqual(bot.state["last_check"], "")

    def test_unexpected_holding_change_pauses(self):
        m = Market()
        bot = make(m)
        bot.tick()
        bot.broker.a["qty"]["SPY"] -= 1
        m.go(305)
        n = bot.state["seq"]
        self.assertIn("入侵", bot.tick())
        self.assertEqual(bot.state["seq"], n)

    def test_unknown_holding_never_causes_a_false_halt(self):
        m = Market()
        bot = make(m)
        bot.tick()
        bot.broker.a["qty"]["TSLA"], bot.broker.a["cash"] = 10.0, 0.0
        bot.broker.a["qty"]["SGOV"] = 0.0
        for k in (301, 302, 303):
            m.go(k), bot.tick()
        self.assertTrue(bot.state["paused"])
        self.assertFalse(bot.state["halted"])

    def test_changing_asset_list_while_holding_is_safe(self):
        """持有黃金時把黃金從名單刪走：要暫停並提示，不可以誤當作大跌而清倉。"""
        m, store, broker = Market(), Memory(), LocalPaper(None, 10000, CFG["costs"])
        make(m, store=store, broker=broker).tick()
        cfg, n = tweak(strategy__budgets={"SPY": 0.35, "EFA": 0.15, "IEF": 0.30}), store.state["seq"]
        bot = make(m, cfg=cfg, store=store, broker=broker)
        for k in range(301, 310):
            m.go(k), bot.tick()
        self.assertIn("GLD", bot.state["paused"])
        self.assertFalse(bot.state["halted"])
        self.assertEqual(bot.state["seq"], n)

    def test_deposit_and_withdrawal_are_not_profit_or_loss(self):
        m = Market()
        a, b = make(m), make(m)
        a.tick(), b.tick()
        for k, flow in ((301, 5000), (302, -4000), (303, -900)):
            b.broker.a["cash"] += flow
            m.go(k), a.tick(), b.tick()
        self.assertFalse(b.state["halted"] or b.state["paused"])
        self.assertAlmostEqual(a.state["nav"], b.state["nav"], delta=0.004)
        self.assertAlmostEqual(b.state["deposits"], 10100, delta=20)

    def test_bad_feed_means_no_trades_then_one_alert(self):
        m, said = Market(), []
        bot = make(m, notify=said.append)
        m.queue = [net.NetError("斷線")] * 6
        for _ in range(6):
            self.assertIn("略過", bot.safe_tick())
        self.assertEqual((bot.state["seq"], len(said)), (0, 1))
        self.assertIn("檢查完成", bot.safe_tick())
        self.assertEqual(bot.state["errors"], 0)

    def test_bug_stops_trading(self):
        m = Market()
        bot = make(m)
        with mock.patch.object(strategy, "plan_orders", side_effect=ZeroDivisionError("x")):
            self.assertIn("程式錯誤", bot.safe_tick())
        self.assertIn("停止", bot.safe_tick())
        self.assertEqual(bot.state["seq"], 0)

    def test_random_failures_never_duplicate_orders(self):
        """隨機在落單前、落單後、寫檔時當機，再由狀態檔重啟：最終結果與從未出事一樣。"""
        class Crash(BaseException):
            pass

        for seed in range(int(os.environ.get("SAFEBOT_SEEDS", 25))):
            rng, m = random.Random(seed), Market(seed=seed)
            clean = make(m)
            clean.tick()
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "account.json")

                class Flaky(LocalPaper):
                    def submit(self, *a):
                        x = rng.random()
                        if x < 0.15:
                            raise net.NetError("落單前斷線")
                        if x < 0.25:
                            raise Crash
                        super().submit(*a)
                        if x < 0.40:
                            raise net.NetError("已成交但收不到回覆")
                        if x < 0.50:
                            raise Crash

                class Disk(Store):
                    def save(self, state):
                        if rng.random() < 0.05:
                            raise Crash
                        super().save(state)

                m.go(300, (10, 0))
                done = restarts = 0
                while done < 3:
                    restarts += 1
                    with contextlib.suppress(Crash):
                        bot = make(m, store=Disk(d), broker=Flaky(path, 10000, CFG["costs"]), cfg=tweak(risk__max_orders_per_day=20))
                        while done < 3:
                            m.sleep(70)
                            note = bot.safe_tick()
                            if "數目" in bot.state["paused"]:  # 出錯太多次，觸及每日訂單上限：由人恢復
                                bot.state.update(paused="", orders_today=0)
                            self.assertFalse(bot.state["paused"], f"seed {seed}")
                            done += "檢查完成" in note or "監察中" in note
                    self.assertLess(restarts, 150)
                got, want = LocalPaper(path, 0, CFG["costs"]).account(), clean.broker.account()
                for s in SYMS:
                    self.assertAlmostEqual(got[1].get(s, 0) * m.price(s), want[1].get(s, 0) * m.price(s), delta=60, msg=f"seed {seed} {s}")
                self.assertAlmostEqual(got[0], want[0], delta=110, msg=f"seed {seed}")

    def test_replay_ignores_the_future(self):
        """刪去未來數據，過去的結果一點都不會變。"""
        m = Market(days=520)
        with tempfile.TemporaryDirectory() as d:
            for name, n in (("full", 520), ("cut", 430)):
                with open(f"{d}/{name}.csv", "w", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["date", *ST["budgets"], "CASH"])
                    w.writerows([[m.days[i], *(m.px[s][i] for s in ST["budgets"]), 0.0001] for i in range(n)])
            a, b = (replay.run(CFG, f"{d}/{n}.csv", start=m.days[260]) for n in ("full", "cut"))
            short = b.state["history"]
            self.assertEqual(len(short), 170)
            self.assertEqual({k: a.state["history"][k] for k in short}, short)
            self.assertIn("最大回撤", replay.summary(a))


class AlpacaTest(unittest.TestCase):
    """用假伺服器測試券商接口，包括各種故障。"""

    def setUp(self):
        self.m = Market()
        self.f = FakeAlpaca()
        self.addCleanup(self.f.close)
        self.sync()
        self.broker = Alpaca("key", "secret", url=self.f.url)
        self.feed = data.AlpacaData(self.broker.headers, self.f.url, self.f.url)
        self.cfg = tweak(broker="alpaca", data=["alpaca"])
        self.said = []
        p = mock.patch.object(net.time, "sleep", lambda s: None)
        p.start(), self.addCleanup(p.stop)

    def sync(self):
        m, f = self.m, self.f
        f.quotes = {s: round(m.price(s), 2) for s in SYMS}
        f.bars = {s: list(zip(m.days[:m.i + 1], m.px[s])) for s in SYMS}
        f.stamp = m.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")

    def bot(self, store=None):
        def sleep(seconds):
            self.m.sleep(seconds)
            self.f.stamp = self.m.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return Bot(self.cfg, self.feed, self.broker, store or Memory(), notify=self.said.append, now=self.m.now, sleep=sleep)

    def assert_on_target(self, bot):
        eq = self.f.cash + sum(n * self.f.quotes[s] for s, n in self.f.qty.items())
        for s, w in bot.state["signal"]["targets"].items():
            self.assertAlmostEqual(self.f.qty.get(s, 0) * self.f.quotes[s] / eq, w, delta=0.021)
        self.assertGreater(self.f.cash, 0)

    def test_defaults_to_paper_address(self):
        self.assertEqual(Alpaca("k", "s").url, "https://paper-api.alpaca.markets")
        self.assertFalse(Alpaca("k", "s").live)

    def test_normal_rebalance(self):
        bot = self.bot()
        self.assertIn("檢查完成", bot.tick())
        self.assert_on_target(bot)
        n = len(self.f.orders)
        bot.tick()
        self.assertEqual(len(self.f.orders), n)

    def test_single_exchange_fallback(self):
        self.f.no_sip = True
        self.assertIn("檢查完成", self.bot().tick())

    def test_lost_reply_is_not_sent_twice(self):
        self.f.lose_reply = {"SPY", "IEF"}
        bot = self.bot()
        notes = [bot.safe_tick() for _ in range(4)]
        self.assertIn("略過", notes[0])
        self.assertTrue(any("檢查完成" in x for x in notes))
        self.assert_on_target(bot)
        self.assertFalse(bot.state["paused"])
        self.assertEqual(sum(o["symbol"] == "SPY" for o in self.f.orders.values()), 1)

    def test_stuck_order_is_cancelled_and_replanned(self):
        self.f.stuck = {"SPY"}
        bot = self.bot()
        self.assertIn("未完成", bot.tick())
        self.assertFalse(bot.state["pending"])
        self.assertTrue(all(o["status"] in ("filled", "canceled") for o in self.f.orders.values()))
        self.f.stuck = set()
        self.assertIn("檢查完成", bot.tick())
        self.assert_on_target(bot)

    def test_partial_fill_is_completed_later(self):
        self.f.partial = {"SPY": 0.4}
        bot = self.bot()
        self.assertIn("未完成", bot.tick())
        self.assertIn("檢查完成", bot.tick())
        self.assert_on_target(bot)
        self.assertFalse(bot.state["paused"])

    def test_rejection_is_reported_and_other_orders_survive(self):
        self.f.refuse = {"DBC"}
        bot = self.bot()
        self.assertIn("未完成", bot.tick())
        self.assertTrue(any("被拒" in t for t in self.said))
        self.assertGreater(self.f.qty["SPY"], 0)
        for _ in range(30):
            bot.safe_tick()
        self.assertTrue(bot.state["paused"], "不停被拒最終要停手，而不是無限重試")

    def test_wrong_key_does_nothing(self):
        self.broker.headers["APCA-API-KEY-ID"] = "wrong"
        self.assertIn("略過", self.bot().safe_tick())
        self.assertFalse(self.f.orders)

    def test_live_account_above_cap_is_refused(self):
        self.broker.live, self.f.cash = True, 25000.0
        bot = self.bot()
        self.assertIn("max_capital", bot.tick())
        bot.state["paused"] = ""
        self.assertIn("max_capital", bot.tick())
        self.assertFalse(self.f.orders)

    def test_weeks_of_random_trouble(self):
        """連續 60 個交易日隨機斷線、卡單、部分成交：從不沽空、不欠款；故障停止後自動回到目標。"""
        rng, recovered = random.Random(8), False
        with tempfile.TemporaryDirectory() as d:
            for k in range(300, 360):
                self.m.go(k), self.sync()
                p = 0.35 if k < 354 else 0  # 最後 6 日沒有故障
                self.f.stuck = {rng.choice(SYMS)} if rng.random() < p else set()
                self.f.lose_reply = {rng.choice(SYMS)} if rng.random() < p else set()
                self.f.partial = {rng.choice(SYMS): rng.random()} if rng.random() < p else {}
                bot = self.bot(Store(d))
                for _ in range(3):
                    if "檢查完成" in bot.safe_tick() and k >= 354:
                        self.assert_on_target(bot)
                        recovered = True
                    self.m.sleep(120)
                    self.f.stamp = self.m.now().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                    self.assertGreater(self.f.cash, 0)
                    self.assertGreaterEqual(min(self.f.qty.values(), default=0), 0)
                    self.assertFalse(bot.state["paused"], bot.state["paused"])
            self.assertGreater(len(bot.state["history"]), 55)
            self.assertTrue(recovered)


class CommandTest(unittest.TestCase):
    def run_cli(self, d, *args, cfg=None):
        path = os.path.join(d, "config.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg or CFG, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--config", path, "--state", os.path.join(d, "state"), *args])
        return code, out.getvalue()

    def test_run_status_stop_resume(self):
        m = Market()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(data.Yahoo, "snapshot", lambda self, s, n: m.snapshot(s, n)), \
                mock.patch.object(Bot, "tick", lambda bot: (setattr(bot, "now", m.now), Bot_tick(bot))[1]):
            self.assertIn("檢查完成", self.run_cli(d, "run")[1])
            self.assertIn("模擬盤", self.run_cli(d, "status")[1])
            self.assertIn("賣出", self.run_cli(d, "stop", "--sell")[1])
            m.go(301)
            self.assertIn("停止交易", self.run_cli(d, "run")[1])
            self.assertNotIn("持有 SPY", self.run_cli(d, "status")[1])
            self.assertIn("恢復", self.run_cli(d, "resume")[1])
            m.go(306)
            self.assertIn("檢查完成", self.run_cli(d, "run")[1])

    def test_loop_keeps_running_through_errors(self):
        m = Market()
        m.queue = [net.NetError("斷線")]
        waits = []
        def sleep(seconds):
            waits.append(seconds)
            if len(waits) == 3:
                raise KeyboardInterrupt
        with tempfile.TemporaryDirectory() as d, mock.patch.object(data.Yahoo, "snapshot", lambda self, s, n: m.snapshot(s, m.now())), \
                mock.patch.object(cli.time, "sleep", sleep), mock.patch.object(Bot, "tick", lambda bot: (setattr(bot, "now", m.now), Bot_tick(bot))[1]):
            text = self.run_cli(d, "run", "--loop")[1]
        self.assertIn("略過", text)
        self.assertIn("檢查完成", text)
        self.assertIn("監察中", text)
        self.assertTrue(all(5 <= w <= 3600 for w in waits))

    def test_second_instance_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, "state", "paper-local")
            os.makedirs(folder)
            with cli.lock(folder), self.assertRaisesRegex(SystemExit, "另一個"):
                self.run_cli(d, "run")

    def test_live_needs_sixty_days_of_paper(self):
        cfg, env = tweak(mode="live", broker="alpaca", data=["alpaca", "yahoo"]), {"SAFEBOT_LIVE": config.LIVE_PHRASE, "APCA_API_KEY_ID": "k", "APCA_API_SECRET_KEY": "s"}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env):
            code, text = self.run_cli(d, "run", cfg=cfg)
            self.assertEqual(code, 1)
            self.assertIn("未夠 60 日", text)
            folder = os.path.join(d, "state", "paper-alpaca")
            os.makedirs(folder)
            for halted, want in (("曾經停機", 0), ("", 60)):
                with open(os.path.join(folder, "state.json"), "w", encoding="utf-8") as f:
                    json.dump(dict(halted=halted, history={str(i): [1, 1] for i in range(60)}), f)
                self.assertEqual(cli.paper_days(os.path.join(d, "state")), want)

    def test_damaged_state_file_is_never_reset(self):
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, "state", "paper-local")
            os.makedirs(folder)
            with open(os.path.join(folder, "state.json"), "w") as f:
                f.write("{half")
            code, text = self.run_cli(d, "run")
            self.assertEqual(code, 1)
            self.assertIn("損壞", text)
            with open(os.path.join(folder, "state.json")) as f:
                self.assertEqual(f.read(), "{half")


Bot_tick = Bot.tick

if __name__ == "__main__":
    unittest.main()
