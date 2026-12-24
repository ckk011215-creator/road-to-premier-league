"""短線勝率研究的測試：不偷看未來、成交價及收費正確、與已凍結的引擎一致。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import email.message, json
import gzip
import io
import os
import sys
import tempfile
import unittest
import urllib.error
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.environ.get("WIN_RATE_SRC", os.path.join(ROOT, "research")), os.path.join(ROOT, "research")]
try:
    import numpy as np
    import pandas as pd
    import forward_win as F
    import stock_swing
    import win_data as D
    import win_exam as X
    import win_filings as S
    import win_filings_test as T
    import win_lessons as L
    import win_model as M
    import win_month as H
    import win_news as W
    import win_public_ai as P
    import win_rate as R
    import win_rawprice as B
    import forward_short as Z
    import win_blend as N
    import win_steady as Y
    import win_names as W8
    import win_chance as Q
    import win_short as K
    import win_entry as V
except ImportError:
    D = None


def world(days=900, firms=40, seed=1):
    """隨機市況：有新上市、停牌、除牌及沒有開市價的情況。"""
    rng = np.random.default_rng(seed); N = firms + 1; r = rng.normal(.0003, .01, (days, 1)) * rng.uniform(.5, 1.5, N) + rng.normal(0, .012, (days, N)); C = 50 * np.cumprod(1 + r, axis=0); gap = rng.normal(0, .004, (days, N)); O = C / (1 + r) * (1 + gap); H = np.maximum(O, C) * (1 + rng.uniform(0, .01, (days, N))); L = np.minimum(O, C) * (1 - rng.uniform(0, .01, (days, N)))
    V = rng.lognormal(15, .5, (days, N)) * C; trade = rng.random((days, N)) > .002; member = np.ones((days, N), bool); member[:300, 3] = False; last = np.full(N, days - 1); last[5] = 700; C[701:, 5] = C[700, 5]; trade[701:, 5] = False; member[701:, 5] = False; O[rng.random((days, N)) < .003] = np.nan; trade[:, -1] = True
    f = lambda x: x.astype(np.float32); return SimpleNamespace(AO=f(O), AH=f(H), AL=f(L), AC=f(C), PX=f(C), DV=f(V), trade=trade, member=member, last=last, days=pd.bdate_range("2010-01-04", periods=days).strftime("%Y-%m-%d").to_numpy(str), names=np.array([f"S{i:02d}" for i in range(firms)] + ["SPY"]))


RAW = "AO AH AL AC PX DV trade member last days names".split()


def cut(b, T):
    return SimpleNamespace(**{k: (v if k == "names" else np.minimum(v, T - 1) if k == "last" else v[:T]) for k, v in vars(b).items()})


@unittest.skipIf(D is None, "未安裝研究用套件")
class Data(unittest.TestCase):
    def test_nothing_looks_ahead(self):
        """把數據在某日切斷，切斷前的所有資料必須與用全部數據計算時完全一樣。"""
        full, part = D.prepare(world()), D.prepare(cut(world(), 760)); vix = pd.Series(np.linspace(12, 30, 900), pd.DatetimeIndex(full.days)); seen = []
        for f in D.PARTS:
            x, y = f(full), f(part)
            for n in x:
                a, b = D.ranks(full, np.asarray(x[n], np.float32))[:760], D.ranks(part, np.asarray(y[n], np.float32)); np.testing.assert_allclose(a, b, atol=1e-6, err_msg=n); seen.append(n)
        self.assertEqual(sorted(seen), sorted(D.FEATURES)); np.testing.assert_allclose(D.market(full, vix).to_numpy()[:760], D.market(part, vix[:760]).to_numpy(), atol=1e-9)

    def test_future_return_starts_next_open(self):
        b = D.prepare(world()); y = D.forward(b, 10); t, i = 400, 7; self.assertTrue(b.trade[t + 1, i]); self.assertAlmostEqual(float(y[t, i]), float(b.AO[t + 11, i] / b.AO[t + 1, i] - 1), places=6); self.assertTrue(np.isnan(y[-11:]).all())

    def test_only_members_with_a_year_of_history(self):
        b = D.prepare(world()); self.assertFalse(b.ok[:251].any()); self.assertFalse(b.ok[:300, 3].any()); self.assertFalse(b.ok[:, b.spy].any()); self.assertFalse(b.ok[701:, 5].any()); self.assertTrue(b.ok[500, 5] or not b.trade[500, 5])


@unittest.skipIf(D is None, "未安裝研究用套件")
class Training(unittest.TestCase):
    def test_answers_are_known_before_the_year_starts(self):
        days = pd.bdate_range("2000-01-03", "2012-12-31"); tb = SimpleNamespace(year=days.year.to_numpy())
        for year in range(2003, 2013):
            for kind, hold, seed in M.MEMBERS.values():
                d = M.training_days(tb, year, hold, seed); self.assertGreater(len(d), 50); self.assertLess(int(d.max()) + 1 + hold, int(np.searchsorted(tb.year, year))); self.assertGreaterEqual(int(tb.year[d.min()]), year - M.YEARS)

    def test_vote_is_the_average_rank(self):
        tb = SimpleNamespace(t=np.array([0, 0, 0, 1, 1])); a = np.array([1., 2, 3, 5, 4]); b = np.array([30., 10, 20, 1, 2]); np.testing.assert_allclose(M.vote(tb, [a, b]), [2 / 3, 1 / 2, 5 / 6, 3 / 4, 3 / 4])


@unittest.skipIf(D is None, "未安裝研究用套件")
class Engine(unittest.TestCase):
    def setUp(self):
        b = D.prepare(world()); self.b = b; f = lambda k: getattr(b, k).astype(np.float64); self.px = [f(k) for k in ("AC", "AO", "AH", "AL", "PX")]; self.gate = np.random.default_rng(3).random(900) > .2; self.score = np.random.default_rng(4).random(b.ok.shape)

    def play(self, k, hold, pct, capital, tp=0., sl=0.):
        return R.simulate(*self.px, self.b.trade, self.b.last, self.gate, self.b.ok, self.score, hold, k, pct, capital, 260, 900, tp, sl)

    def test_same_as_the_frozen_engine(self):
        for k, hold, pct, capital in ((5, 15, .001, 0.), (2, 20, .0008, 204.), (3, 10, .0005, 1000.)):
            r, e, log = self.play(k, hold, pct, capital); q, x, _, old, _ = stock_swing.simulate(self.px[0], self.px[1], self.px[4], self.b.trade, self.b.last, self.gate, self.b.ok, self.score, np.zeros(self.b.ok.shape, bool), hold, 0, k, pct, capital, 260, 900)
            np.testing.assert_allclose(r, q, atol=1e-12); np.testing.assert_allclose(e, x, atol=1e-12); self.assertEqual(sorted(a[:3] for a in log), sorted(a[:3] for a in old if a[1] >= 0)); self.assertGreater(len(log), 50)

    def test_net_result_adds_up(self):
        """逐宗扣費後的賺蝕加起來，要等於戶口的賺蝕。"""
        self.gate = np.arange(900) < 800; r, _, log = self.play(1, 20, .0008, 200.); money = 200.          # 最後一段不再買入，完結時全部是現金
        for a in log:
            money *= 1 + a[4]
        self.assertGreater(len(log), 20); self.assertAlmostEqual(money, 200 * np.prod(1 + r), places=8)

    def test_fee(self):
        self.assertAlmostEqual(R.fee(102., 2., 0., 204.), .35); self.assertAlmostEqual(R.fee(20., 2., 0., 204.), .20); self.assertAlmostEqual(R.fee(10000., 1000., 0., 204.), 3.5); self.assertAlmostEqual(R.fee(100., 1., .002, 0.), .2)

    def test_take_profit_and_stop(self):
        """單一股票：開市價跳過目標就用開市價成交；同一日高低位兩邊都到，當作先止蝕。"""
        flat = lambda v: np.array(v, float)[:, None]; one = np.ones((5, 1), bool); go = lambda O, H, L, tp, sl: R.simulate(flat([10, 10, 10, 10, 10]), flat(O), flat(H), flat(L), flat([10] * 5), one, np.array([4]), np.array([True, False, False, False, False]), one, np.zeros((5, 1)), 9, 1, 0., 0., 1, 5, tp, sl)[2]
        self.assertAlmostEqual(go([10, 10, 10, 10, 10], [10, 10, 10.6, 10, 10], [10, 10, 10, 10, 10], .05, 0.)[0][3], .05); self.assertAlmostEqual(go([10, 10, 11, 10, 10], [10, 10, 11, 10, 10], [10, 10, 10, 10, 10], .05, 0.)[0][3], .10)
        a = go([10, 10, 10, 10, 10], [10, 10, 11, 10, 10], [10, 10, 9, 10, 10], .05, .05)[0]; self.assertAlmostEqual(a[3], -.05); self.assertEqual(a[5], 2); self.assertAlmostEqual(go([10, 10, 9, 10, 10], [10, 10, 9, 10, 10], [10, 10, 9, 10, 10], 0., .05)[0][3], -.10)


@unittest.skipIf(D is None, "未安裝研究用套件")
class Lessons(unittest.TestCase):
    def test_leaving_early(self):
        """止賺止蝕的成交價：跳空就用開市價，同一日兩邊都到當作先止蝕，沒有碰到就揸滿日數。"""
        flat = lambda v: np.array(v, float)[:, None]; one = np.ones((5, 1), bool); go = lambda O, H, L_, tp, sl: [x[0] for x in L.leave(np.array([0]), np.array([0]), flat(O), flat(H), flat(L_), flat([10] * 5), one, 3, tp, sl)]
        self.assertEqual(go([10, 10, 11, 10, 12], [10, 10, 11, 10, 12], [10] * 5, .05, 0.)[1], 2); self.assertAlmostEqual(go([10, 10, 11, 10, 12], [10, 10, 11, 10, 12], [10] * 5, .05, 0.)[0], .10); self.assertAlmostEqual(go([10] * 5, [10, 10, 11, 10, 10], [10, 10, 9, 10, 10], .05, .05)[0], -.05); self.assertAlmostEqual(go([10, 10, 10, 10, 12], [10, 10, 10, 10, 12], [10] * 5, .05, 0.)[0], .20); self.assertAlmostEqual(go([10, 10, 9, 10, 10], [10, 10, 9, 10, 10], [10, 10, 9, 10, 10], 0., .05)[0], -.10)

    def test_month_countdown(self):
        days = pd.bdate_range("2020-01-01", "2020-04-10").strftime("%Y-%m-%d").to_numpy(str); n = H.countdown(days); at = dict(zip(days, n)); self.assertEqual(at["2020-01-31"], 1); self.assertEqual(at["2020-01-28"], 4); self.assertEqual(at["2020-02-28"], 1); self.assertEqual(at["2020-04-07"], 99)


@unittest.skipIf(D is None, "未安裝研究用套件")
class Whole(unittest.TestCase):
    """用隨機市況走一次：整理資料、最後考試及虛擬交易。"""
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(); cls.path = cls.dir.name; b = D.prepare(world()); D.save(b, pd.Series(np.linspace(12, 30, 900), pd.DatetimeIndex(b.days)), cls.path, workers=2); cls.b, cls.tb = D.load(cls.path), M.Table(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_exam(self):
        pn = R.Panel(self.path); calm = pn.full & (pn.grid(np.load(f"{self.path}/r_vol60.npy").astype(float)) <= .5); score = np.random.default_rng(1).random(pn.ok.shape); r = R.exam(pn, {"現有模型": (pn.current(), "ibkr"), "甲": (R.Version(score, calm, 2, 20, pn.always, "較平穩的一半"), "ibkr")}, "2012-01-02", times=8); a = r["versions"]["甲"]
        self.assertGreater(a["zero"]["net"], a["free"]["net"]); self.assertGreater(a["free"]["net"], a["ibkr"]["net"]); self.assertLessEqual(a["ibkr"]["total_low"], a["ibkr"]["total"]); self.assertGreaterEqual(a["ibkr"]["total_high"], a["ibkr"]["total"]); self.assertIn("全部成分股", a["beats"]["control"]); self.assertIn("較平穩的一半", a["beats_pool"]["control"])
        for q in ("beats", "beats_pool"):
            self.assertTrue(all(0 <= v <= 1 for k, v in a[q].items() if k != "control"))
        c, passed = R.verdict(r, "甲"); self.assertEqual(len(c), 4); self.assertEqual(passed, all(c.values()))

    def test_history_is_cut_before_the_exam(self):
        pn = R.Panel(self.path, "2012-06-29"); self.assertEqual(pn.days[-1], "2012-06-29"); self.assertEqual(len(pn.AC), pn.T); self.assertLess(pn.t.max(), pn.T); self.assertLess(pn.last.max(), pn.T)

    def test_paper_trades(self):
        b, tb, start = self.b, self.tb, "2013-03-01"; rule = dict(pool="較平穩的一半", k=2, hold=20); score = lambda tb, k: np.random.default_rng(5).random(len(tb.t))[k]; rows, days, nxt = F.record(b, tb, rule, start, 160., score=score); T = len(b.days); at = {d: n for n, d in enumerate(b.days)}; calm = np.full(b.ok.shape, np.nan); calm[tb.t, tb.i] = np.load(f"{self.path}/r_vol60.npy"); name = {n: j for j, n in enumerate(b.names)}
        self.assertEqual(rows[0]["bought"], start); self.assertEqual(len(days), T - at[start]); self.assertEqual(nxt["after"], b.days[-1]); self.assertEqual(len(nxt["buy"]), 2); self.assertEqual(sum(d["done"] for d in days), T - 20 - at[start])
        for x in rows:
            t, i = at[x["bought"]], name[x["ticker"]]; self.assertTrue(b.trade[t, i]); self.assertLessEqual(calm[t - 1, i], .5); self.assertEqual(x["done"], t + 20 < T); self.assertLess(x["net"], x["gross"])
            if x["done"] and np.isfinite(b.AO[[t, t + 20], i]).all():
                self.assertAlmostEqual(x["gross"], float(b.AO[t + 20, i]) / float(b.AO[t, i]) - 1, places=9)
        s = F.summary(rows, days); self.assertEqual(s["finished"] + s["open"], len(rows)); self.assertTrue(0 <= s["win"] <= 1); self.assertLess(abs(s["link"]), .2)

    def test_paper_trades_ignore_later_days(self):
        """之後的數據不可以改變之前揀出來的股票。"""
        score = lambda tb, k: np.random.default_rng(5).random(len(tb.t))[k]; rule = dict(pool="較平穩的一半", k=2, hold=20); a = F.record(self.b, self.tb, rule, "2013-03-01", 160., score=score)[0]; T = 880; part = D.prepare(cut(SimpleNamespace(**{k: getattr(self.b, k) for k in RAW}), T)); keep = self.tb.t < T; tb = SimpleNamespace(t=self.tb.t[keep], i=self.tb.i[keep], full=self.tb.full[keep], path=self.path, start=self.tb.start, rows=self.tb.rows)
        c = F.record(part, tb, rule, "2013-03-01", 160., score=lambda _, k: np.random.default_rng(5).random(len(self.tb.t))[k])[0]; self.assertEqual([(x["bought"], x["ticker"]) for x in c], [(x["bought"], x["ticker"]) for x in a][:len(c)]); self.assertGreater(len(c), 80)

    def test_low_short_paper_trades(self):
        """低沽空版的虛擬交易：只買較平穩、會郁動、沽空比例最低的兩隻，次日開市價買入，而且不受之後的數據影響。"""
        few = mock.patch.object(K, "LEAST", 20); few.start(); self.addCleanup(few.stop)                               # 測試樣本只有約 40 間公司
        b, start = self.b, "2012-03-01"; rng = np.random.default_rng(6); S = np.stack([rng.uniform(1, 5, b.full.shape), np.full(b.full.shape, 10.)]); rule = json.load(open(f"{Z.HERE}/results/win_rate_short.json"))["forward"]; rows, days, nxt = Z.record(b, S, rule, start, 160.); T = len(b.days); at = {d: n for n, d in enumerate(b.days)}; name = {n: j for j, n in enumerate(b.names)}
        self.assertEqual((rule["k"], rule["holds"], rule["days"], rule["need"], rule["still"]), (2, [60, K.HOLD], 20, 15, K.STILL)); self.assertEqual(rows[0]["bought"], start); self.assertEqual(len(days), T - at[start]); self.assertEqual(nxt["after"], b.days[-1]); ratio = K.ratio(S); vol = D.roll(b.R, 60).std().to_numpy(); moves = K.moving(b.AC); m = pd.Series(b.AC[:, b.spy].astype(float)); up = (m > m.rolling(200).mean()).to_numpy(); self.assertEqual({up[at[d["bought"]] - 1] for d in days}, {True, False})
        for h in rule["holds"]:
            self.assertEqual(sum(d[str(h)]["done"] for d in days), T - h - at[start])
        for x in rows:
            t, i = at[x["bought"]], name[x["ticker"]]; q = pd.Series(np.where(b.full[t - 1], vol[t - 1], np.nan)).rank(pct=True).to_numpy(); ok = b.full[t - 1] & (q <= .5) & moves[t - 1]; self.assertTrue(ok[i]); self.assertLessEqual(ratio[t - 1, i], np.sort(ratio[t - 1][ok])[1]); self.assertTrue(b.trade[t, i]); self.assertEqual(x["up"], up[t - 1])
            for h in rule["holds"]:
                y = x[str(h)]; self.assertLess(y["net"], y["gross"]); self.assertEqual(y["done"], t + h < T)
                if y["done"] and np.isfinite(b.AO[[t, t + h], i]).all():
                    self.assertAlmostEqual(y["gross"], float(b.AO[t + h, i]) / float(b.AO[t, i]) - 1, places=9)
        s = Z.summary(rows, days, rule["holds"]); self.assertEqual(s["20"]["finished"] + s["20"]["open"], len(rows)); self.assertGreater(s["20"]["finished"], s["60"]["finished"]); self.assertLess(abs(s["20"]["signal"]), .02)                    # 隨機數據不應該有訊號
        only = [x["60"]["net"] for x in rows if x["60"]["done"] and x["up"]]; self.assertAlmostEqual(s["60"]["up_net"], float(np.mean(only))); empty = Z.summary([], [], rule["holds"]); self.assertIsNone(empty["60"]["win"]); self.assertEqual(empty["60"]["finished"], 0)
        self.assertEqual(rule["take"], .05); done = [x["take"] for x in rows if x["take"]["done"]]; self.assertEqual(s["take"]["finished"], s["60"]["finished"]); self.assertAlmostEqual(s["take"]["win"], np.mean([x["net"] > 0 for x in done])); self.assertGreater(s["take"]["win"], s["60"]["win"]); self.assertTrue(any(x["take"]["sold"] and not x["take"]["done"] for x in rows))        # 已止賺但整批未滿日數的，不計入勝率
        for x in rows:                                                                                                # 止賺參考版本：與逐日翻查最高價相同
            t, i, y = at[x["bought"]], name[x["ticker"]], x["take"]; p = b.AO[t, i] if np.isfinite(b.AO[t, i]) else b.AC[t, i]; e = min(t + 60, T); reach = [d for d in range(t, e) if b.trade[d, i] and b.AH[d, i] >= p * 1.05]
            if reach:
                o = b.AO[reach[0], i]; self.assertTrue(y["sold"]); self.assertEqual(y["held"], reach[0] - t + 1); self.assertAlmostEqual(y["gross"], max(o / p if reach[0] > t and np.isfinite(o) else 1, 1.05) - 1, places=6)
            else:
                self.assertAlmostEqual(y["gross"], x["60"]["gross"], places=9); self.assertEqual(y["sold"], x["60"]["done"])
            self.assertLess(y["net"], y["gross"])
        fast = rule["fast"]; self.assertEqual((fast["take"], fast["hold"], fast["cost"]), (.04, 20, ["ibkr", "free"])); t, i = (np.array(v) for v in ([at[x["bought"]] - 1 for x in rows], [name[x["ticker"]] for x in rows])); ok = t + 21 < T; g, held = V.touch(b, t[ok], i[ok], .04, 20); y = [x["fast"] for x in rows]; self.assertEqual([x["done"] for x in y], ok.tolist()); np.testing.assert_allclose([x["gross"] for x, z in zip(y, ok) if z], g, atol=2e-6); self.assertEqual([x["held"] for x, z in zip(y, ok) if z], held.tolist())        # 短炒參考版本：與第二十二輪的程式相同
        done = [x for x in y if x["done"]]; q = s["fast"]; self.assertEqual(q["finished"], len(done)); self.assertAlmostEqual(q["free"]["win"], np.mean([x["free"] > 0 for x in done])); self.assertAlmostEqual(np.median([x["gross"] - x["free"] for x in y]), .004, places=3); self.assertGreater(q["free"]["net"], q["ibkr"]["net"] + .003); self.assertEqual(empty["fast"]["finished"], 0)
        mean = lambda d: float(np.nanmean(np.where(b.full[d], ratio[d], np.nan)))                                     # 觀察欄：與逐日手算相同，分成兩邊之後宗數不變，不影響買賣
        for x in days[::40]:
            d = at[x["bought"]] - 1; m = np.array([mean(e) for e in range(d - 249, d + 1)]); self.assertAlmostEqual(x["market"], (m[-1] - m.mean()) / m.std(ddof=1), places=3)
        q = s["market"]; self.assertEqual(q["低於平常"]["finished"] + q["高於平常"]["finished"], s["60"]["finished"]); low = [x["60"]["net"] for x in rows if x["60"]["done"] and x["market"] < 0]; self.assertAlmostEqual(q["低於平常"]["net"], np.mean(low)); self.assertEqual(q["低於平常"]["finished"], len(low)); self.assertIsNone(empty["market"]["高於平常"]["win"])
        k = rule["basket"]; self.assertEqual((k["sizes"], k["hold"], k["cost"]), ([10, 20], 60, "free")); seen = 0; price = lambda d, i: float(b.AO[d, i] if np.isfinite(b.AO[d, i]) else b.AC[d, i])               # 籃子版：與逐隻手算相同；整批合計才算賺蝕
        for x in days[::25]:
            t, y = at[x["bought"]], x["basket"]; q = pd.Series(np.where(b.full[t - 1], vol[t - 1], np.nan)).rank(pct=True).to_numpy(); ok = np.flatnonzero(b.full[t - 1] & (q <= .5) & moves[t - 1]); ok = ok[np.argsort(ratio[t - 1, ok])]; self.assertEqual(y["tickers"], [str(b.names[i]) for i in ok[:20]]); self.assertEqual(y["done"], t + 60 < T)
            if y["done"]:
                net = lambda v: np.mean([g - .002 - .002 * (1 + g) for g in (price(t + 60, i) / price(t, i) - 1 for i in v if b.trade[t, i])]); seen += 1; self.assertAlmostEqual(y["10"], net(ok[:10]), places=6); self.assertAlmostEqual(y["20"], net(ok[:20]), places=6); self.assertAlmostEqual(y["pool"], net(ok), places=6)
        done = [x["basket"] for x in days if x["basket"]["done"]]; q = s["basket"]; self.assertGreater(seen, 5); self.assertEqual((q["finished"], q["open"]), (len(done), len(days) - len(done))); self.assertEqual(set(q) - {"finished", "open"}, {"10", "20", "pool"}); self.assertAlmostEqual(q["10"]["win"], np.mean([x["10"] > 0 for x in done])); self.assertAlmostEqual(q["pool"]["net"], np.mean([x["pool"] for x in done])); self.assertEqual(nxt["basket"][:2], nxt["buy"]); self.assertEqual(empty["basket"]["finished"], 0)
        k = rule["goal"]; self.assertEqual((k["size"], k["rise"], k["hold"], k["draws"]), (10, .03, 60, 20)); ways = set()                                    # 整籃止賺：逐日收市計算，達到目標就在下一個開市全部賣出
        for x in days[::25]:
            t, y = at[x["bought"]], x["goal"]; i = [name[n] for n in x["basket"]["tickers"][:10] if b.trade[t, name[n]]]; worth = lambda d, f: np.mean([f(d, j) / price(t, j) for j in i]); out = next((d + 1 for d in range(t, min(t + 59, T)) if worth(d, lambda d, j: float(b.AC[d, j])) >= 1.03), t + 60)
            g = worth(out, price) if out < T else worth(T - 1, lambda d, j: float(b.AC[d, j])); self.assertAlmostEqual(y["net"], .998 ** 2 * g - 1, places=6); self.assertEqual((y["sold"], y["done"], y["held"]), (out < T, t + 60 < T, min(out, T) - t)); ways.add((y["sold"], y["held"] < 60, y["done"]))
        done = [x["goal"] for x in days if x["goal"]["done"]]; q = s["goal"]; self.assertTrue({(True, True, True), (True, False, True)} <= ways); self.assertEqual((q["finished"], q["open"]), (len(done), len(days) - len(done))); self.assertAlmostEqual(q["win"], np.mean([x["net"] > 0 for x in done])); self.assertAlmostEqual(q["luck_win"], np.mean([x["luck_win"] for x in done])); self.assertGreater(q["win"], s["basket"]["10"]["win"]); self.assertLess(abs(q["net"] - q["luck"]), .02); self.assertEqual(empty["goal"]["finished"], 0)
        again = Z.record(b, S, rule, days[-40]["bought"], 160.)[1]; self.assertEqual([x["goal"] for x in again], [x["goal"] for x in days[-40:]])                       # 隨機對照每次重新計算都一樣
        first = at[start] - 1; none = S.copy(); none[:, :first - 100] = np.nan; early = Z.record(b, none, rule, start, 160.)[0]; self.assertIsNone(early[0]["market"]); self.assertEqual([x["ticker"] for x in early], [x["ticker"] for x in rows]); self.assertEqual(Z.BACK, 20 + 249)
        T = 880; part = D.prepare(cut(SimpleNamespace(**{k: getattr(b, k) for k in RAW}), T)); c = Z.record(part, S[:, :T], rule, start, 160.)[0]; keys = ("bought", "ticker", "up", "market"); self.assertEqual([[x[k] for k in keys] for x in c], [[x[k] for k in keys] for x in rows][:len(c)]); self.assertGreater(len(c), 80)

    def test_short_files_must_be_complete(self):
        """沽空檔案未公布或者不齊全就停止，不可以用缺少一日的數據計分；已下載的不會再下載。"""
        old = S.get
        with tempfile.TemporaryDirectory() as path:
            try:
                asked = []; S.get = lambda url, agent: asked.append(url) or b"x" * 200_000; Z.fetch(["2026-12-01", "2026-12-02"], path, "test"); Z.fetch(["2026-12-01", "2026-12-02"], path, "test"); self.assertEqual(len(asked), 2); self.assertIn("20261201", asked[0])
                for bad in (None, b"", b"x" * 500):
                    S.get = lambda url, agent: bad
                    with self.assertRaises(SystemExit):
                        Z.fetch(["2026-12-03"], path, "test")
                self.assertFalse(os.path.exists(f"{path}/2026-12-03.txt.gz"))
            finally:
                S.get = old

    def test_every_day_is_a_buying_day(self):
        """第三輪的核實：每日買兩隻的平均，與逐日手算相同。"""
        rng = np.random.default_rng(12); b = D.prepare(world(760, 90, 13)); S = np.stack([rng.uniform(1, 5, b.full.shape), np.full(b.full.shape, 10.)]).astype(np.float32); keep = K.FIRST, K.MIDDLE
        with tempfile.TemporaryDirectory() as path:
            np.save(f"{path}/short.npy", S)
            try:
                K.FIRST, K.MIDDLE = "2011-06-01", "2012-06-01"; D.load, load = (lambda _: b), D.load; r = K.everyday("", path)
            finally:
                K.FIRST, K.MIDDLE = keep; D.load = load
        ratio, moves, vol, y = K.ratio(S.astype(float)), K.moving(b.AC), D.roll(b.R, 60).std().to_numpy(), D.forward(b, 60).astype(float); cost = R.round_trip(2, *R.costs()["ibkr"]); a, w, q = [], [], []
        for t in np.flatnonzero((b.days >= "2011-06-01") & (b.days < "2012-06-01")):
            calm = pd.Series(np.where(b.full[t], vol[t], np.nan)).rank(pct=True).to_numpy() <= .5; ok = np.flatnonzero(b.full[t] & calm & moves[t] & np.isfinite(ratio[t]) & np.isfinite(y[t])); best = ok[np.argsort(ratio[t, ok], kind="stable")[:2]]
            if len(ok) > 30:
                a.append(y[t, best].mean() - cost); w.append((y[t, best] > cost).mean()); q.append((y[t, ok] > cost).mean())
        x = r["2 隻，IBKR 收費｜60 日｜任何時候"]["2009-09 至 2018-07"]; self.assertEqual(len(a), x["days"]); self.assertGreater(len(a), 200); self.assertAlmostEqual(np.mean(a), x["net"], places=7); self.assertAlmostEqual(np.mean(w), x["net_win"]); self.assertAlmostEqual(np.mean(q), x["pool_win"])

    def test_longer_holding(self):
        """第三輪：持有愈久，收費攤得愈薄；沽空數據是隨機的，所以不應該明顯勝過隨便抽。"""
        rng = np.random.default_rng(8); old = K.SPLIT["old"]
        with tempfile.TemporaryDirectory() as path:
            np.save(f"{path}/short.npy", np.stack([rng.uniform(1, 5, self.b.full.shape), np.full(self.b.full.shape, 10.)]).astype(np.float32))
            try:
                K.SPLIT["old"] = ("2011-06-01", "2013-05-31"); r = K.longer(self.path, path, "old", 6)
            finally:
                K.SPLIT["old"] = old
        self.assertEqual(len(r), 16); a, b = (r[f"2 隻，IBKR 收費｜{h} 日｜任何時候"]["luck"] for h in (10, 60)); self.assertGreater(a["trades"], 4 * b["trades"]); self.assertAlmostEqual(a["gross"] - a["net"], b["gross"] - b["net"], delta=.004); self.assertLess(r["2 隻，IBKR 收費｜20 日｜大市在 200 日線之上"]["version"]["invested"], r["2 隻，IBKR 收費｜20 日｜任何時候"]["version"]["invested"])
        q = K.better(r); self.assertEqual(len(q), 7); self.assertNotIn("2 隻，IBKR 收費｜20 日｜任何時候", q); self.assertTrue(all(len(x) == 4 for x in q.values()))

    def test_short_files_must_be_complete(self):
        """沽空檔案未公布或者不齊全就停止，不可以用缺少一日的數據計分；已下載的不會再下載。"""
        old = S.get
        with tempfile.TemporaryDirectory() as path:
            try:
                asked = []; S.get = lambda url, agent: asked.append(url) or b"x" * 200_000; Z.fetch(["2026-12-01", "2026-12-02"], path, "test"); Z.fetch(["2026-12-01", "2026-12-02"], path, "test"); self.assertEqual(len(asked), 2); self.assertIn("20261201", asked[0])
                for bad in (None, b"", b"x" * 500):
                    S.get = lambda url, agent: bad
                    with self.assertRaises(SystemExit):
                        Z.fetch(["2026-12-03"], path, "test")
                self.assertFalse(os.path.exists(f"{path}/2026-12-03.txt.gz"))
            finally:
                S.get = old

    def test_changed_model_changes_the_fingerprint(self):
        with tempfile.TemporaryDirectory() as path:
            write = lambda s: gzip.open(f"{path}/a.txt.gz", "wt").write(s); write("一"); a = F.fingerprint(path); write("二"); self.assertNotEqual(a, F.fingerprint(path))


@unittest.skipIf(D is None, "未安裝研究用套件")
class News(unittest.TestCase):
    def test_company_names(self):
        self.assertEqual(W.tidy(b"The Coca-Cola Co."), (b"coca cola", True)); self.assertEqual(W.tidy(b"Goldman Sachs Group Inc"), (b"goldman sachs", True)); self.assertEqual(W.tidy(b"Target"), (b"target", False)); self.assertEqual(W.tidy(b"Inc"), (b"inc", False))

    def test_common_words_need_a_company_ending(self):
        b = W.book(["AAPL", "TGT", "GS"]); self.assertEqual(b[b"target"], [(1, True)]); self.assertEqual(b[b"goldman sachs"], [(2, False)]); self.assertEqual(b[b"apple"], [(0, True)])

    def test_articles(self):
        line = lambda org, tone, theme: b"\t".join([b"x"] * 7 + [theme] + [b"x"] * 6 + [org, tone, b"x", b"rest"]); member = np.array([True, True, False])
        raw = b"\n".join([line(b"apple inc,10;target,20", b"-3.5,1,2", b"ECON_STOCKMARKET"), line(b"target corp,5;goldman sachs,9", b"2.0,1,2", b"X"), line(b"", b"1,1", b"X"), b"broken"])
        with tempfile.TemporaryDirectory() as path:
            np.savez(f"{path}/base.npz", names=np.array(["AAPL", "TGT", "GS"]), member=member[None], days=np.array(["2016-01-04"])); W.setup(path, path)
        r, n = W.articles(raw, member); self.assertEqual(n, 3); np.testing.assert_allclose(r, [[0, 1, -3.5, 1], [1, 1, 2., 0]])

    def test_only_reads_news_before_the_close(self):
        self.assertLess(max(int(h) for h in W.HOURS), 2000)       # 夏令時間美股 20:00（世界時間）收市


@unittest.skipIf(D is None, "未安裝研究用套件")
class PublicAI(unittest.TestCase):
    def test_qlib_features(self):
        """與按官方定義、用另一種方法計算的數字一致。"""
        rng = np.random.default_rng(4); C = 50 * np.cumprod(1 + rng.normal(0, .02, (150, 2)), axis=0); H, L_, O = C * 1.01, C * .985, C * 1.002; V = rng.lognormal(10, .4, C.shape); d, j = 149, 1; x = P.alpha158(np.array([d]), np.array([j]), O, H, L_, C, V)[0]
        o, h, l, c, v = (pd.Series(a[:, j]) for a in (O, H, L_, C, V)); at = lambda s: float(s.iloc[-1]); dc, dv = c.diff(), v.diff(); fit = lambda q: np.polyfit(np.arange(len(q)), q, 1); pv = (c / c.shift(1) - 1).abs() * v
        want = {(0, 60): c.shift(60) / c, (2, 20): c.rolling(20).std() / c, (3, 10): c.rolling(10).apply(lambda q: fit(q)[0], raw=True) / c, (4, 30): c.rolling(30).apply(lambda q: np.corrcoef(np.arange(30), q)[0, 1] ** 2, raw=True), (5, 5): c.rolling(5).apply(lambda q: q[-1] - np.polyval(fit(q), 4), raw=True) / c, (8, 20): c.rolling(20).quantile(.8) / c, (10, 60): c.rolling(60).rank(pct=True), (12, 30): h.rolling(30).apply(lambda q: q.argmax() + 1, raw=True) / 30, (15, 20): c.rolling(20).corr(np.log(v + 1)), (16, 10): (c / c.shift(1)).rolling(10).corr(np.log(v / v.shift(1) + 1)), (22, 20): dc.rolling(20).sum() / dc.abs().rolling(20).sum(), (24, 30): v.rolling(30).std() / v, (25, 60): pv.rolling(60).std() / pv.rolling(60).mean(), (28, 10): dv.rolling(10).sum() / dv.abs().rolling(10).sum()}
        self.assertAlmostEqual(float(x[0]), at((c - o) / o), places=6)
        for (g, w), s in want.items():
            self.assertAlmostEqual(float(x[12 + g * 5 + list(P.WINDOWS).index(w)]), at(s), places=5, msg=f"{g} {w}")

    def test_features_ignore_later_days(self):
        rng = np.random.default_rng(5); C = 50 * np.cumprod(1 + rng.normal(0, .02, (150, 1)), axis=0); V = rng.lognormal(10, .4, C.shape); one = np.array([0]); a = P.alpha158(np.array([100]), one, C, C * 1.01, C * .99, C, V); C[101:], V[101:] = 1, 1; np.testing.assert_array_equal(a, P.alpha158(np.array([100]), one, C, C * 1.01, C * .99, C, V))

    def test_dropout_strategy(self):
        rng = np.random.default_rng(6); C = 50 * np.cumprod(1 + rng.normal(0, .01, (60, 8)), axis=0); S = np.tile(np.arange(8.), (60, 1)); r, turn = P.dropout(S, C, 1, 59, 0., top=3, drop=1); self.assertEqual(turn, 0); self.assertAlmostEqual(float(np.prod(1 + r)), float((C[59, 5:] / C[1, 5:]).mean()), places=9)
        self.assertAlmostEqual(P.dropout(S, C, 1, 59, .01, top=3, drop=1)[0][0] + 1, .99 * (r[0] + 1), places=9); S[30:] = -S[30:]; self.assertGreater(P.dropout(S, C, 1, 59, 0., top=3, drop=1)[1], 0)



@unittest.skipIf(D is None, "沒有安裝研究用的套件")
class Filings(unittest.TestCase):
    """公司財報及沽空量：還原真實股價、改正單位、分辨拆股、不偷看未來。"""
    start = 734503                                                                                   # 2012 年 1 月 1 日

    def docs(self, shares, n=12):
        d = lambda k: self.start + 91 * k
        return [dict(filed=d(k) + 40, end=d(k), cover=(d(k) + 30, shares(k)), public=None, v=dict(
            shares={(d(k) - 90, d(k)): shares(k), (d(k) - 455, d(k) - 365): shares(k)}, ni={(d(k) - 90, d(k)): 1e7 + k * 1e6}, eps={(d(k) - 90, d(k)): .1 + .01 * k, (d(k) - 455, d(k) - 365): .08 + .01 * k}, assets={(d(k), d(k)): 5e9 + k * 1e8})) for k in range(n)]

    def test_true_prices_from_whole_cents(self):
        rng = np.random.default_rng(3); days = pd.bdate_range("2011-01-03", periods=700).strftime("%Y-%m-%d").to_numpy().astype(str); f = np.where(np.arange(700) < 300, 3 / .87, np.where(np.arange(700) < 500, 1 / .87, 1.))
        true = np.round(60 * np.cumprod(1 + rng.normal(0, .015, 700)) * np.where(np.arange(700) < 300, 3, 1), 2); A, events = B.path((true / f).astype(np.float32).astype(float), days, 0)        # 第 300 日一拆三，第 500 日分拆業務
        self.assertGreater(np.mean(np.abs(A / f - 1) < 1e-4), .99); self.assertEqual(len(events), 2); [self.assertAlmostEqual(r, x, places=3) for (_, r), x in zip(events, (1 / .87, 3.))]; [self.assertLess(abs(int(np.searchsorted(days, d)) - k), 4) for (d, _), k in zip(events, (500, 300))]

    def test_wrong_units_are_fixed(self):
        docs = self.docs(lambda k: 1e8); docs[4]["v"]["shares"] = {p: x / 1000 for p, x in docs[4]["v"]["shares"].items()}; self.assertEqual({S.latest_shares(q) for q in S.units(docs, lambda d: 50.)}, {1e8})

    def test_split_or_spinoff(self):
        when = [["2013-01-15", 2.]]; kinds, per = S.splits(self.docs(lambda k: 1e8 if k < 4 else 2e8), when); self.assertEqual([k[2] for k in kinds], [True]); self.assertEqual(per.tolist(), [2.] * 4 + [1.] * 8)
        kinds, per = S.splits(self.docs(lambda k: 1e8), [["2013-01-15", 1.15]]); self.assertEqual([k[2] for k in kinds], [False]); self.assertEqual(set(per), {1.})

    def test_quarter_and_year(self):
        b, y = S.Book(), self.start; b.add(dict(v=dict(ni={(y, y + 90): 10., (y, y + 181): 25., (y, y + 273): 45., (y, y + 365): 70., (y + 366, y + 456): 14.})), 1.)
        self.assertEqual([b.quarter("ni", y + e) for e in (90, 181, 273, 365)], [10., 15., 20., 25.]); self.assertEqual((b.year("ni", y + 365), b.year("ni", y + 456)), (70., 74.)); self.assertTrue(np.isnan(b.year("ni", y + 181)))

    def test_reports_ignore_later_filings(self):
        docs = self.docs(lambda k: 1e8 * (1 + k / 100)); docs[8]["v"]["ni"][(docs[3]["end"] - 90, docs[3]["end"])] = -5e8; per = np.ones(12); whole = S.reports(docs, per); self.assertEqual(len(whole), 12)       # 第 9 份改寫了第 4 期的盈利
        for n in (3, 6, 9):
            np.testing.assert_equal(S.reports(docs[:n], per[:n]), whole[:n])

    def test_old_symbols(self):
        self.assertEqual([S.symbols("META", d)[0] for d in ("2015-01-05", "2022-06-08", "2022-06-09")], ["FB", "FB", "META"]); self.assertEqual(S.symbols("ABC-201001", "2009-08-03"), ["ABC"])
        self.assertEqual([S.symbols("ETFC", d)[0] for d in ("2010-06-01", "2010-06-02", "2010-06-29", "2010-06-30")], ["ETFC", "ETFCD", "ETFCD", "ETFC"]); self.assertEqual([S.symbols("CB", d) for d in ("2016-01-14", "2016-01-15")], [["ACE"], ["CB"]])         # CB 以前是另一間公司，不可以混用

    def test_short_interest_dates(self):
        self.assertEqual(S.settlements(pd.bdate_range("2021-05-20", "2021-08-04").strftime("%Y-%m-%d")), ["2021-05-31", "2021-06-15", "2021-06-30", "2021-07-15", "2021-07-30"])

    def test_short_interest_table(self):
        """兩種檔案寫法都讀得到；結算日之後第 10 個交易日才可以使用；用當時的代號。"""
        days = pd.bdate_range("2021-05-03", periods=80).strftime("%Y-%m-%d").to_numpy().astype(str); at = {d: k for k, d in enumerate(days)}; row = lambda s, n: ["20210615", s, "名稱", "A", "NYSE", str(n), "1", "", "1", "1", "", "1", "1", "2021-06-15"]
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(f"{t}/interest"); one = np.ones((80, 4)); np.savez(f"{t}/base.npz", days=days, names=np.array(["AA", "BRK-B", "META", "X"]), PX=10 * one, DV=2e7 * one); np.save(f"{t}/multiple.npy", 2 * one); np.save(f"{t}/value.npy", 2e9 * one)          # 真實股價 20，每日 100 萬股，全公司 1 億股
            for d, mark, n in (("2021-06-15", "", 5e6), ("2021-06-30", '"', 8e6)):
                with gzip.open(f"{t}/interest/{d}.txt.gz", "wt", encoding="utf-8") as f:
                    f.write("\n".join("|".join(mark + x + mark for x in row(s, int(n * k))) for s, k in (("AA", 1), ("BRKB", 2), ("FB", 3), ("META", 9))))
            r = S.interest_table(t, t)
        a, b = at["2021-06-15"] + 10, at["2021-06-30"] + 10; self.assertTrue(np.isnan(r[:, :a]).all()); self.assertTrue(np.isnan(r[:, :, 3]).all())
        for k, n in ((a, 5e6), (b - 1, 5e6), (b, 8e6)):
            np.testing.assert_allclose(r[0, k, :3], n * np.array([1, 2, 3]) / 1e8, rtol=1e-5); np.testing.assert_allclose(r[1, k, :3], n * np.array([1, 2, 3]) / 1e6, rtol=1e-5)

    def test_upcoming_results_use_last_year_only(self):
        p = SimpleNamespace(days=pd.bdate_range("2018-01-01", periods=560).strftime("%Y-%m-%d").to_numpy().astype(str), T=560, names=np.array(["A", "B"]), out="")
        real = {"A": [40, 290], "B": [40]}                                                             # A 比去年提早公布；第 290 日收市之後就不再算
        with mock.patch.object(T, "companies", return_value={n: n for n in "AB"}), mock.patch.object(T, "announced", side_effect=lambda ids, out, dates: real[ids]):
            r = T.upcoming(p)
        self.assertEqual(np.flatnonzero(r[:400, 0]).tolist(), list(range(280, 290))); self.assertEqual(np.flatnonzero(r[:, 1]).tolist(), list(range(280, 299)))       # 預計日為第 300 日

    def test_missing_file_is_not_a_refusal(self):
        def reply(code, body, zipped):
            h = email.message.Message(); h["Content-Encoding"] = "gzip" if zipped else "identity"; return urllib.error.HTTPError("https://example.com", code, "", h, io.BytesIO(gzip.compress(body) if zipped else body))
        gone = b"<?xml version='1.0'?><Error><Code>AccessDenied</Code></Error>"
        for code, body, zipped in ((404, b"", False), (403, gone, False), (403, gone, True)):
            with mock.patch("urllib.request.urlopen", side_effect=reply(code, body, zipped)):
                self.assertIsNone(S.get("https://example.com", "test", 0))
        for code, body in ((403, b"<html>blocked</html>"), (429, b"")):                               # 真正被拒絕：馬上停止，不會重試
            with mock.patch("urllib.request.urlopen", side_effect=reply(code, body, True)) as m, self.assertRaises(SystemExit):
                S.get("https://example.com", "test", 0)
            self.assertEqual(m.call_count, 1)

    def test_short_files(self):
        with tempfile.TemporaryDirectory() as out:
            rows = "".join(f"20090803|Z{k}|1|2|Q\n" for k in range(1100)); path = f"{out}/a.txt.gz"
            with gzip.open(path, "wt") as f:                                                         # 2009 年每行五欄、2011 年起六欄，三份檔案接在一起
                f.write("Date|Symbol|ShortVolume|TotalVolume|Market\n" + rows + "20090803|AAPL|10|40|Q\n1101\nDate|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n20090803|AAPL|5|1|20|N\n1\n")
            r = S._short_day((path, "2009-08-03", ["AAPL", "MSFT", ""])); self.assertEqual(r[:, 0].tolist(), [15., 60.]); self.assertTrue(np.isnan(r[:, 1:]).all())

    def panel(self, out, S0):
        p = T.Panel.__new__(T.Panel); p.days = pd.bdate_range("2018-04-02", periods=200).strftime("%Y-%m-%d").to_numpy().astype(str); p.T, p.first, p.out, n = 200, 0, out, S0.shape[2]; p.t, p.i = np.repeat(np.arange(200), n), np.tile(np.arange(n), 200); p.full = p.k = np.ones(200 * n, bool); np.save(f"{out}/short.npy", S0); return p

    def test_old_and_new_short_data_never_mix(self):
        rng = np.random.default_rng(4); V = rng.uniform(1e5, 1e6, (200, 60)); A = np.stack([V * rng.uniform(.2, .8, V.shape), V]).astype(np.float32); k = None
        with tempfile.TemporaryDirectory() as out:
            p = self.panel(out, A); k = int(np.searchsorted(p.days, "2018-08-01")); old, new = [T.shorting(p, *s)["沽空比例（20 日）"].reshape(200, 60) for s in (("2009-08-03", "2018-08-01"), ("2018-08-01", "2027-01-01"))]
            self.assertTrue(np.isfinite(old[14:k]).all() and np.isnan(old[k:]).all() and np.isnan(new[:k + 14]).all() and np.isfinite(new[k + 14:]).all()); self.assertAlmostEqual(old[40, 7], -A[0, 21:41, 7].sum(dtype=float) / A[1, 21:41, 7].sum(dtype=float), places=6)
            X2 = A.copy(); X2[0, k:] *= .5; p = self.panel(out, X2); np.testing.assert_array_equal(T.shorting(p, "2009-08-03", "2018-08-01")["沽空比例（20 日）"].reshape(200, 60), old)
            X2 = A.copy(); X2[0, :k] *= .5; p = self.panel(out, X2); np.testing.assert_array_equal(T.shorting(p, "2018-08-01", "2027-01-01")["沽空比例（20 日）"].reshape(200, 60), new)

    def test_best_fifth_against_average(self):
        with tempfile.TemporaryDirectory() as out:
            p = self.panel(out, np.zeros((2, 200, 100), np.float32)); v = np.tile(np.arange(100.), 200); p.y = {20: v / 1000}; d = p.gap(v); self.assertAlmostEqual(d[5], .0895 - .0495, places=9); self.assertTrue(np.isnan(d[-22:]).all())

    def test_verdict(self):
        r = lambda a, b, t: T.verdict({"a": dict(extra=a), "b": dict(extra=b), "c": dict(t=t)}); self.assertEqual([r(1, 1, 3.1), r(1, 1, 2.5), r(1, 1, 1.9), r(-1, 1, 4)], ["有證據", "有跡象，未夠證據", "未證明有用", "未證明有用"])


class LowShort(unittest.TestCase):
    """沽空比例低的做法：只用當日已知的資料，幾乎不動的公司不買，指數以外的公司選得正確。"""
    def test_ratio_uses_totals_and_past_only(self):
        s, v = np.full((30, 1), 2.), np.full((30, 1), 10.); s[5], v[5] = 90, 100; r = K.ratio(np.stack([s, v]))
        self.assertTrue(np.isnan(r[:14]).all()); self.assertAlmostEqual(r[19, 0], (19 * 2 + 90) / (19 * 10 + 100)); self.assertAlmostEqual(r[25, 0], .2)       # 第 25 日起，第 5 日已經不在 20 日之內
        later = np.stack([s, v]); later[:, 26:] = 7; np.testing.assert_array_equal(K.ratio(later)[:26], r[:26])

    def test_still_stocks(self):
        rng = np.random.default_rng(1); a = np.exp(np.cumsum(rng.normal(0, [.001, .02], (60, 2)), 0)); m = K.moving(a); self.assertFalse(m[:, 0].any()); self.assertTrue(m[15:, 1].all()); self.assertFalse(m[:14].any())

    def test_strict_t(self):
        x = np.random.default_rng(2).normal(.1, 1, 4000); self.assertAlmostEqual(K.apart(x), .1 * np.sqrt(200), delta=.8); y = np.repeat(np.random.default_rng(3).normal(0, 1, 200), 20); self.assertLess(abs(K.apart(y)), 3)          # 重複二十次的數據不會被當成二十倍證據

    def group(self):
        rng = np.random.default_rng(4); T, N = 400, 60; short = rng.uniform(.2, .7, (T, N)); y = rng.normal(0, .05, (T, N)) - .1 * (short - .45); vol = rng.uniform(.01, .03, (T, N)); moves = np.ones((T, N), bool); moves[:, 0] = False; short[:, 0] = .01
        return K.Group(pd.bdate_range("2012-01-02", periods=T).strftime("%Y-%m-%d").to_numpy().astype(str), np.ones((T, N), bool), y, short, vol, moves)

    def test_group_finds_planted_signal(self):
        g = self.group(); s = {"全期": ("2012-01-01", "2014-01-01")}; r = g.spans(s)["全期"]; self.assertGreater(r["extra"], .01); self.assertGreater(r["t"], 3); self.assertGreater(r["low"], 0); self.assertLess(K.Group(g.days, g.can, g.y, 1 - g.short, g.short, g.moves).spans(s)["全期"]["extra"], 0)
        t, i = g.pick(g.short, g.can & g.moves, 2); self.assertFalse((i == 0).any()); self.assertEqual(np.bincount(t).max(), 2); np.testing.assert_array_equal(np.sort(i[t == 7]), np.sort(np.argsort(np.where(g.moves[7], g.short[7], 9))[:2]))
        w = g.small(s)["全部，2 隻，IBKR 收費"]; self.assertGreater(w["沽空比例低"]["全期"]["net"], w["隨便抽"]["全期"]["net"])

    def test_outsiders(self):
        """成分股、太便宜、成交太少、代號對錯的公司都不可以入選。"""
        T, N = 40, 7; one = np.ones((T, N)); member = np.zeros((T, N), bool); member[:20, 1] = True; PX, DV = 50 * one, 5e7 * one; PX[:, 2] = 3; DV[:, 3] = 1e6; S = np.stack([1e5 * one, 3e5 * one]); S[1, :, 4] = 1e3; S[1, :, 3] = 6e3
        b = SimpleNamespace(member=member, trade=np.ones((T, N), bool), old=np.ones((T, N), bool), AO=PX, AH=PX, PX=PX, DV=DV, spy=6); r = K.outsiders(b, S, np.full((T, N), np.nan)); self.assertEqual(np.flatnonzero(r[10]).tolist(), [0, 5]); self.assertEqual(np.flatnonzero(r[30]).tolist(), [0, 1, 5])


class Blend(unittest.TestCase):
    """第二輪改進：每年揀選資料時不可以偷看之後的數據；合成名次時方向、組別及缺少資料要處理正確。"""
    def days(self):
        return pd.bdate_range("2003-01-01", "2016-12-30").strftime("%Y-%m-%d").to_numpy().astype(str)

    def test_choose_uses_only_known_results(self):
        d = self.days(); rng = np.random.default_rng(5); good = rng.normal(.0035, .01, len(d)); late = np.where(d >= "2013-01-01", .02, 0) + rng.normal(0, .01, len(d)); edge = np.where((d >= "2012-12-01") & (d < "2013-01-01"), 5., 0) + rng.normal(0, .01, len(d))
        g = {("有用", 1): good, ("之後才有用", 1): late, ("年底未知結果", 1): edge, ("太短", 1): np.where(d > "2012-06-01", .01 + good, np.nan)}; c = N.choose(g, d, 2013); self.assertEqual(list(c), [("有用", 1)])
        self.assertIn(("之後才有用", 1), N.choose(g, d, 2016)); end = int(np.searchsorted(d, "2013-01-01")) - N.H.HOLD - 2; changed = {k: np.where(np.arange(len(d)) >= end, 99., v) for k, v in g.items()}; self.assertEqual(N.choose(changed, d, 2013), c)          # 改動年初未知道結果的日子，揀選不變

    def test_average(self):
        r = {"甲": np.array([.9, .1, np.nan]), "乙": np.array([.7, .3, np.nan]), "丙": np.array([.2, .8, .5]), "丁": np.array([np.nan, .4, np.nan])}; g = {"甲": "一", "乙": "一", "丙": "二", "丁": "三"}
        np.testing.assert_allclose(N.average(r, g, [("甲", 1), ("乙", 1), ("丙", -1)]), [.8, .2, .5]); v = N.average(r, g, [("甲", 1), ("丙", -1), ("丁", 1)]); np.testing.assert_allclose(v[:2], [.85, (.1 + .2 + .4) / 3]); self.assertTrue(np.isnan(v[2]))      # 三組只有一組有資料，不計分

    def test_verdict(self):
        way = "較平穩的一半，2 隻，IBKR 收費"; old, new = N.SPANS
        def x(t, extra, win, net): return dict(top={old: dict(t=t), new: dict(extra=extra)}, small={way: {"評分最高": {new: dict(net_win=win, net=net)}, "隨便抽": {new: dict(net_win=.5, net=.001)}}})
        r = {N.A: x(2, .002, .52, .002), N.B: x(3, .004, .55, .004), N.C: x(1, .009, .9, .09)}; v = N.verdict(r); self.assertEqual(v["chosen"], N.B); self.assertIn("有改善", v["result"]); r[N.B] = x(3, .004, .49, .004); self.assertEqual(N.verdict(r)["result"], "保留版本甲"); r[N.A] = x(4, .002, .52, .002); self.assertEqual(N.verdict(r)["result"], "保留版本甲")

    def test_both_sides(self):
        """最高及最低五分之一的額外回報，與逐日手算相同；最後 22 日未有結果，不計。"""
        rng = np.random.default_rng(11); T, n = 60, 80; t = np.repeat(np.arange(T), n); y = rng.normal(0, .05, T * n); q = np.concatenate([rng.permutation(n) + 1. for _ in range(T)]) / n; y[5], q[9] = np.nan, np.nan; p = SimpleNamespace(t=t, T=T, y={20: y}); high, low = N.both(p, q); ok = np.isfinite(y) & np.isfinite(q)
        for d in (0, 17, 37):
            k = ok & (t == d); self.assertAlmostEqual(high[d], y[k & (q > .8)].mean() - y[k].mean()); self.assertAlmostEqual(low[d], y[k & (q <= .2)].mean() - y[k].mean())
        self.assertTrue(np.isnan(high[T - 22:]).all()); self.assertTrue(np.isfinite(high[:T - 22]).all())

    def test_groups_cover_every_item(self):
        names = [n for n in ("預計 2 至 20 日後除淨", "五年成交量趨勢", "三年前至一年前升跌", "一年半前至一年前升跌", "2 至 5 年前同一個月份回報")]; g = [next(k for k, q in N.MORE.items() if any(n.startswith(z) or (k == "季節" and z in n) for z in q)) for n in names]; self.assertEqual(g, ["派息", "成交量", "長期反轉", "長期反轉", "季節"])


class Steady(unittest.TestCase):
    """第五輪：分開日子買入、分散行業的模擬戶口。"""
    @classmethod
    def setUpClass(cls):
        w = world(760, 40, 21); w.trade[:701] = True; cls.w = w; full = w.member.copy(); full[:, -1] = False; cls.pn = SimpleNamespace(AC=w.AC.astype(float), AO=w.AO.astype(float), AH=w.AH.astype(float), AL=w.AL.astype(float), PX=w.PX.astype(float), trade=w.trade, last=w.last, days=w.days, T=760, full=full); cls.score = np.random.default_rng(22).random(full.shape); cls.kind = np.arange(full.shape[1]) % 4

    def test_same_as_the_main_engine(self):
        """不分開日子、不分行業時，買賣與主要引擎完全相同。"""
        pn = self.pn; ret, _, log = R.simulate(pn.AC, pn.AO, pn.AH, pn.AL, pn.PX, pn.trade, pn.last, np.ones(760, bool), pn.full, self.score, 60, 2, *R.costs()["ibkr"], 100, 760, 0., 0.); v, mine = Y.ladder(pn, self.score, pn.full, self.kind, 100); key = lambda x: sorted((int(q[0]), int(q[1]), int(q[2]), round(q[3], 9)) for q in x); self.assertEqual(key(mine), key(log)); self.assertGreater(len(mine), 15); self.assertEqual(len(v), 660)
        first = [q for q in mine if q[0] == 100]; e = next(q for q in log if q[0] == 100 and q[2] == first[0][2]); self.assertAlmostEqual(first[0][4], e[4], delta=2e-4); self.assertAlmostEqual(v[30] / v[0], np.prod(1 + ret[1:31]), delta=5e-4)            # 主要引擎由總現金付第一注的收費，這裏每注各自付，所以有極小分別

    def test_dates_and_industries(self):
        pn = self.pn; _, log = Y.ladder(pn, self.score, pn.full, self.kind, 100, 30, True); buys = sorted(q[0] for q in log); self.assertEqual(buys[:4], [100, 130, 160, 190]); self.assertTrue(all(q[1] - q[0] == 60 for q in log)); hold = [(a, b, self.kind[i]) for a, b, i, *_ in log]
        self.assertFalse(any(x is not y and x[0] < y[1] and y[0] < x[1] and x[2] == y[2] for x in hold for y in hold)); names = [(a, b, i) for a, b, i, *_ in log]; self.assertFalse(any(x is not y and x[0] <= y[1] and y[0] <= x[1] and x[2] == y[2] for x in names for y in names))

    def test_three_or_four_shares(self):
        """第九輪：每注相隔 60 ÷ 隻數 日，各自持有 60 日；一齊持有的股票不會重複。"""
        pn = self.pn
        for k in (3, 4):
            v, log = Y.ladder(pn, self.score, pn.full, self.kind, 100, 60 // k, False, k); buys = sorted(q[0] for q in log); self.assertEqual(buys[:k + 1], [100 + n * 60 // k for n in range(k + 1)]); self.assertTrue(all(q[1] - q[0] == 60 for q in log)); hold = [(a, b, i) for a, b, i, *_ in log]; self.assertFalse(any(x is not y and x[0] <= y[1] and y[0] <= x[1] and x[2] == y[2] for x in hold for y in hold))
        x = Y.look(pn, self.score, pn.full, None, pn.days[100], 20, False, 2, 3); v = [Y.ladder(pn, self.score, pn.full, None, 100 + j, 20, False, 3)[0][39:] for j in range(2)]; self.assertAlmostEqual(x["total"], np.mean([u[-1] / u[0] - 1 for u in v])); self.assertAlmostEqual(x["good_quarter"], np.mean([(u[60:] > u[:-60]).mean() for u in v]))

    def test_alarm(self):
        """第十輪：警號出現時不買新股票；離場版本在警號後的下一個開市賣出，警號消失後的下一個開市才再買。"""
        pn = self.pn; a = np.zeros(760, bool); a[150:170] = a[300:305] = True; run = lambda **k: Y.ladder(pn, self.score, pn.full, None, 100, 0, False, **k); plain = run()[1]; none = np.zeros(760, bool); self.assertEqual(run(stop=none, leave=none)[1], plain)
        days = lambda log: sorted({(q[0], q[1]) for q in log}); self.assertEqual(days(run(stop=a)[1])[:4], [(100, 160), (171, 231), (231, 291), (291, 351)]); v, log = run(stop=a, leave=a); self.assertEqual(days(log)[:5], [(100, 151), (171, 231), (231, 291), (291, 301), (306, 366)]); self.assertEqual(len(set(np.round(v[151 - 100:171 - 100], 9))), 1)              # 離場之後是現金，總值不變
        late = np.zeros(760, bool); late[158] = True; self.assertEqual(days(run(stop=late, leave=late)[1])[0], (100, 159)); late[158], late[159] = False, True; self.assertEqual(days(run(stop=late, leave=late)[1])[:2], [(100, 160), (161, 221)])               # 到期前一日收市才有警號：照原定日子賣出，但不即時再買
        m = np.cumprod(1 + np.random.default_rng(3).normal(0, .01, 760)); x = Y.alarms(SimpleNamespace(AC=m[:, None], spy=0)); y = Y.alarms(SimpleNamespace(AC=m[:500, None], spy=0)); self.assertTrue(all((x[k][:500] == y[k]).all() for k in x)); self.assertEqual(bool(x["標普 500 低於 200 日線"][400]), bool(m[400] < m[201:401].mean()))

    def test_take_profit_and_stop_loss(self):
        """第十一輪：每宗的賣出日及回報與主要引擎相同；賣出之後，原定 60 日期滿之前不會再買同一隻。"""
        pn = self.pn
        for take, cut in ((.1, 0), (0, .1), (.08, .08)):
            log = Y.ladder(pn, self.score, pn.full, None, 100, 0, False, take=take, cut=cut)[1]; main = R.simulate(pn.AC, pn.AO, pn.AH, pn.AL, pn.PX, pn.trade, pn.last, np.ones(760, bool), pn.full, self.score, 60, 2, *R.costs()["ibkr"], 100, 760, take, cut)[2]; same = {(int(q[0]), int(q[2])): (int(q[1]), float(q[3])) for q in main}; both = [q for q in log if (q[0], q[2]) in same]; self.assertGreater(len(both), 5)
            for q in both:
                e, g = same[q[0], q[2]]; self.assertEqual(q[1], e); self.assertAlmostEqual(q[3], g, places=9)
            early = [q for q in log if q[1] - q[0] < 60]; self.assertGreater(len(early), 5); self.assertFalse(any(x[2] == y[2] and x[0] < y[0] <= x[0] + 60 for x in log for y in log if x is not y)); self.assertTrue(all(q[3] >= take - 1e-9 or q[3] <= 1e-9 - cut for q in early if take and cut)); self.assertTrue(all(q[4] < q[3] for q in log))
        flat = SimpleNamespace(**vars(pn)); flat.AO, flat.AC, flat.AH, flat.AL = (np.full(pn.AC.shape, 10.) for _ in range(4)); flat.AH[105, :] = 12.; flat.AL[105, :] = 8.; self.assertEqual(Y.target(flat, 100, 160, 1, 10., .1, .1), (105, 9.)); self.assertEqual(Y.target(flat, 100, 160, 1, 10., .1, 0), (105, 11.)); self.assertIsNone(Y.target(flat, 106, 160, 1, 10., .1, .1)); flat.AO[105, :] = 11.5; self.assertEqual(Y.target(flat, 100, 160, 1, 10., .1, 0), (105, 11.5))              # 兩個價位都到：先止蝕；開市已越過：用開市價

    def test_every_day_exits(self):
        """逐宗核實：不設止賺止蝕時，與一般計法相同；有設時，與戶口模擬的同一宗相同。"""
        pn = self.pn; y = D.forward(SimpleNamespace(AO=pn.AO, AC=pn.AC, trade=pn.trade, days=pn.days), 60); t = np.repeat(np.arange(100, 500, 7), 2); i = np.tile([1, 6], len(t) // 2); x = Y.outcomes(pn, t, i, 0, 0, .0085); self.assertTrue(np.allclose(x[:, 0], y[t, i] - .0085, atol=1e-6)); self.assertTrue((x[:, 1] == 60).all())
        log = Y.ladder(pn, self.score, pn.full, None, 100, 0, False, take=.08, cut=.08)[1][:12]; x = Y.outcomes(pn, np.array([q[0] - 1 for q in log]), np.array([q[2] for q in log]), .08, .08, 0.); self.assertTrue(np.allclose(x[:, 0], [q[3] for q in log])); self.assertTrue(all(d == min(q[1] - q[0] + 1, 60) for d, q in zip(x[:, 1], log)))

    def test_surest(self):
        x = lambda win, year, down: dict(net_win=win, yearly=year, drawdown=down); old = {Y.PLAIN: x(.71, .18, -.23), "甲": x(.9, .1, -.2), "乙": x(.8, .13, -.235), "丙": x(.85, .15, -.25)}; self.assertEqual(Y.surest(old)["chosen"], "乙"); new = {Y.PLAIN: x(.63, .18, -.32), "乙": x(.67, .13, -.32)}
        self.assertEqual(Y.surest(old, new)["result"], "採用"); self.assertTrue(all(Y.surest(old, new | {"乙": u})["result"] == "保留現有做法" for u in (x(.65, .13, -.32), x(.7, .11, -.32), x(.7, .13, -.34))))

    def test_calmest(self):
        x = lambda year, down, good: dict(yearly=year, drawdown=down, good_year=good); old = {Y.SAME: x(.18, -.23, .89), "甲": x(.14, -.1, .9), "乙": x(.16, -.2, .9), "丙": x(.17, -.21, .9)}; self.assertEqual(Y.calmest(old)["chosen"], "乙"); new = {Y.SAME: x(.18, -.32, .78), "乙": x(.16, -.28, .78)}
        self.assertEqual(Y.calmest(old, new)["result"], "採用"); self.assertEqual(Y.calmest(old, new | {"乙": x(.16, -.295, .78)})["result"], "保留現有做法"); self.assertEqual(Y.calmest(old, new | {"乙": x(.14, -.2, .9)})["result"], "保留現有做法"); self.assertEqual(Y.calmest(old, new | {"乙": x(.17, -.2, .77)})["result"], "保留現有做法")

    def test_steadier(self):
        x = lambda year, good, down, win=.6: dict(yearly=year, good_year=good, drawdown=down, net_win=win); old = {Y.NOW: x(.18, .89, -.23), "甲": x(.14, .99, -.1), "乙": x(.16, .953, -.21), "丙": x(.155, .95, -.18), "丁": x(.17, .94, -.15)}; self.assertEqual(Y.steadier(old)["chosen"], "丙")         # 甲回報低太多；乙、丙機會相近，選跌幅較小的
        new = {Y.NOW: x(.18, .78, -.32), "丙": x(.15, .80, -.30)}; self.assertEqual(Y.steadier(old, new)["result"], "採用"); self.assertEqual(Y.steadier(old, new | {"丙": x(.15, .80, -.33)})["result"], "保留現有版本"); self.assertEqual(Y.steadier(old, new | {"丙": x(.15, .80, -.30, .58)})["result"], "保留現有版本"); self.assertEqual(Y.steadier({Y.NOW: old[Y.NOW]}, new)["result"], "保留現有版本")

    def test_only_past_scores_are_used(self):
        pn = self.pn; later = self.score.copy(); later[400:] = np.random.default_rng(5).random(later[400:].shape); a, b = (Y.ladder(pn, s, pn.full, self.kind, 100, 30, True)[1] for s in (self.score, later)); early = lambda x: sorted(q[:3] for q in x if q[0] <= 400); self.assertEqual(early(a), early(b)); self.assertNotEqual(sorted(q[:3] for q in a), sorted(q[:3] for q in b))

    def test_delisted_and_costs(self):
        """持有期間除牌：以最後收市價離場，次日再買；收費令扣費後回報較低。"""
        w = world(760, 40, 21); pn = SimpleNamespace(**vars(self.pn)); pn.last = pn.last.copy(); i = int(np.argmin(np.where(pn.full[99], self.score[99], 9))); pn.last[i] = 120; pn.AC = pn.AC.copy(); pn.AC[121:, i] = pn.AC[120, i]; pn.trade = pn.trade.copy(); pn.trade[121:, i] = False; v, log = Y.ladder(pn, self.score, pn.full, self.kind, 100); q = next(x for x in log if x[2] == i); self.assertEqual(q[:2], (100, 121)); self.assertAlmostEqual(q[3], pn.AC[120, i] / pn.AO[100, i] - 1); self.assertEqual(sorted(x[0] for x in log)[2], 122); self.assertTrue(all(x[4] < x[3] for x in log)); self.assertTrue(np.isfinite(v).all())

    def test_choose(self):
        x = lambda win, down, year: dict(net_win=win, drawdown=down, yearly=year); old = {"原本": x(.6, -.3, .1), "分開日子": x(.595, -.25, .1), "不同行業": x(.58, -.1, .1), "兩樣都做": x(.6, -.28, .1)}; self.assertEqual(Y.choose(old)["chosen"], "分開日子")
        self.assertEqual(Y.choose(old, old)["result"], "採用"); new = dict(old, 分開日子=x(.6, -.35, .1)); self.assertEqual(Y.choose(old, new)["result"], "保留原本做法"); self.assertEqual(Y.choose(old, dict(old, 分開日子=x(.6, -.25, .05)))["result"], "保留原本做法")


class Names(unittest.TestCase):
    """第八輪：是不是只靠幾間公司。"""
    @classmethod
    def setUpClass(cls):
        b = D.prepare(world(760, 90, 31)); rng = np.random.default_rng(32); s = rng.uniform(.2, .6, b.full.shape); s[:, 7] = .01; cls.b, cls.g = b, K.Group(b.days, b.full, D.forward(b, 20).astype(float), s, D.roll(b.R, 60).std().to_numpy(), K.moving(b.AC))

    def test_most_chosen(self):
        g = self.g; i, n, x = W8.chosen(g, 2, "2012-01-01"); days = np.flatnonzero((g.days >= "2012-01-01") & (g.can.sum(1) >= 2)); self.assertEqual(i[0], 7); self.assertEqual(n.sum(), 2 * len(days)); self.assertTrue((np.diff(n) <= 0).all()); self.assertAlmostEqual(x[0], sum(g.y[t, 7] - g.y[t, g.can[t]].mean() for t in days if g.can[t, 7]), places=6)

    def test_halves(self):
        """全部公司一齊計時，與之前的計法相同；每一半只包括自己的公司。"""
        g = self.g; r, whole = W8.halves(g, "2012-01-01", "2013-01-01", 3); z = (g.days >= "2012-01-01") & (g.days < "2013-01-01"); self.assertAlmostEqual(whole, float(np.nanmean(g.gap()[z])), places=9); self.assertEqual(r.shape, (3, 2)); half = np.zeros(g.can.shape[1], bool); half[np.random.default_rng(1).permutation(g.can.shape[1])[:g.can.shape[1] // 2]] = True
        for j, m in enumerate((half, ~half)):
            self.assertAlmostEqual(r[0, j], float(np.nanmean(g.gap(within=m[None])[z])), places=9)


class Chance(unittest.TestCase):
    """第四輪：AI 直接預測勝率。"""
    def test_levels(self):
        rng = np.random.default_rng(9); c = rng.uniform(.3, .7, 40000); w = (rng.random(40000) < c).astype(float); year = np.where(np.arange(40000) % 2, 2015, 2022); w[:50] = np.nan; r = Q.levels(c, w, year)
        for x in r.values():
            self.assertEqual(len(x), 10); self.assertTrue(all(abs(u["predicted"] - u["actual"]) < .05 for u in x)); self.assertTrue(all(np.diff([u["predicted"] for u in x]) > 0))

    def test_verdict(self):
        old, new = N.SPANS; base = "較平穩的一半，2 隻，IBKR 收費"
        def x(a, b): return {w: {"評分最高": {old: dict(net_win=a[0], net=a[1]), new: dict(net_win=b[0], net=b[1])}, "隨便抽": {old: dict(net_win=.52, net=.002), new: dict(net_win=.5, net=.001)}} for w in (Q.WAY, base)}
        r = {Q.ONE: x((.55, .003), (.54, .005)), Q.TWO: x((.60, .001), (.6, .01)), Q.THREE: x((.53, .004), (.6, .01)), Q.LOW: x((.55, .004), (.53, .004))}; v = Q.verdict(r); self.assertEqual(v["chosen"], Q.ONE); self.assertIn("有改善", v["result"])       # 丁二每宗平均低於隨便抽，不可以入選
        r[Q.LOW] = x((.55, .004), (.55, .004)); self.assertEqual(Q.verdict(r)["result"], "保留原本版本"); self.assertIsNone(Q.verdict({k: x((.5, 0), (.6, .01)) for k in r})["chosen"])

    def test_learns_and_never_sees_the_answers(self):
        """訓練日子的答案全部早於預測那年的第一日；有規律時學得到。"""
        days = pd.bdate_range("2004-01-01", "2013-12-31"); year = days.year.to_numpy(); T, n = len(days), 20; rng = np.random.default_rng(10); t = np.repeat(np.arange(T), n); x = rng.random((T * n, 3)).astype(np.float32); y = (.04 * (x[:, 0] - .5) + rng.normal(0, .02, T * n) + Q.COST).astype(np.float32); first = int(np.searchsorted(year, 2013)); y[t >= first - 21] = np.nan
        tb = SimpleNamespace(year=year, t=t, full=np.ones(T * n, bool), y={20: y}, rows=lambda d: np.flatnonzero(np.isin(t, d)), matrix=lambda k: x[k]); k = np.flatnonzero(t >= first); c = Q.fit(tb, 2013, 1).predict(x[k]); self.assertGreater(np.corrcoef(c, x[k, 0])[0, 1], .9); self.assertTrue(np.isfinite(y[np.isin(t, M.training_days(tb, 2013, 20, 1))]).all())
        z = y.copy(); z[t >= first - 61] = np.nan; tb.y[60] = z; self.assertTrue(np.isfinite(z[np.isin(t, M.training_days(tb, 2013, 60, 1))]).all()); self.assertLess(M.training_days(tb, 2013, 60, 1).max() + 61, first); self.assertGreater(np.corrcoef(Q.fit(tb, 2013, 1, hold=60).predict(x[k]), x[k, 0])[0, 1], .9)              # 第七輪：60 日的答案

    def test_far_verdict(self):
        old, new = N.SPANS; x = lambda a, b: {k: dict(net_win=w, pool_win=.55, net=m, pool_net=.01) for k, (w, m) in ((old, a), (new, b))}; r = {"戊一｜全部": x((.70, .005), (.7, .05)), "戊二｜全部": x((.65, .02), (.63, .03)), "戊二｜較平穩的一半": x((.64, .03), (.7, .05)), Q.BASE: x((.68, .03), (.62, .029))}
        v = Q.far_verdict(r); self.assertEqual(v["chosen"], "戊二｜全部"); self.assertIn("有改善", v["result"])                 # 戊一每宗平均低於同一範圍，基準亦不可以入選
        r[Q.BASE] = x((.68, .03), (.62, .031)); self.assertEqual(Q.far_verdict(r)["result"], "保留低沽空版"); self.assertIsNone(Q.far_verdict({Q.BASE: r[Q.BASE], "戊一｜全部": x((.7, .005), (.7, .05))})["chosen"])


if __name__ == "__main__":
    unittest.main()
