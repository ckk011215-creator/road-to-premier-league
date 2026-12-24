"""短線勝率研究的測試：不偷看未來、成交價及收費正確、與已凍結的引擎一致。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import gzip
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.environ.get("WIN_RATE_SRC", os.path.join(ROOT, "research")), os.path.join(ROOT, "research")]
try:
    import numpy as np
    import pandas as pd
    import forward_win as F
    import stock_swing
    import win_data as D
    import win_exam as X
    import win_lessons as L
    import win_model as M
    import win_month as H
    import win_news as W
    import win_public_ai as P
    import win_rate as R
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


if __name__ == "__main__":
    unittest.main()
