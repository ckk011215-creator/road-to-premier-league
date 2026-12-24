"""第八十九至九十二輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
import test_win_luck as luck
if base.D is not None:
    import numpy as np, pandas as pd
    import win_luck as L, win_ruler as U, win_short as H, win_sift as W


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Sift(base.Sample):
    market = luck.Luck.market

    def test_classes_only_use_what_is_known(self):
        plan = np.full((40, 2), W.Q.NEVER); plan[:, 0] = 30; real = np.zeros((40, 2), bool); real[12, 1] = True; x = W.classes(plan, real); np.testing.assert_array_equal(np.flatnonzero(x[W.SOON][:30, 0]), np.arange(20, 30)); np.testing.assert_array_equal(np.flatnonzero(x[W.SOONER][:30, 0]), np.arange(10, 30)); np.testing.assert_array_equal(np.flatnonzero(x[W.DONE][:, 1]), np.arange(12, 22)); self.assertFalse(x[W.SOONER][:, 1].any()); self.assertFalse(x[W.DONE][:, 0].any())

    def test_residual_against_a_plain_version(self):
        """逐間公司用最直接的寫法重做一次。"""
        rng = np.random.default_rng(4); f = rng.normal(0, .01, (252, 3)); x = f @ rng.normal(1, .5, (3, 120)) + rng.normal(0, .01, (252, 120)); s = W.residual(x); sd = x.std(0, ddof=1); y = (x - x.mean(0)) / sd; w, v = np.linalg.eigh(np.corrcoef(x.T)); v = v[:, np.argsort(w)[::-1][:15]]; g = x[-60:] @ (v / sd[:, None]); m, size, ok = np.full(120, np.nan), np.full(120, np.nan), np.zeros(120, bool)
        for i in range(120):
            A = np.c_[np.ones(60), g]; e = x[-60:, i] - A @ np.linalg.solve(A.T @ A, A.T @ x[-60:, i]); X = np.cumsum(e); b, a = np.polyfit(X[:-1], X[1:], 1); left = X[1:] - a - b * X[:-1]; ok[i] = 0 < b < np.exp(-1 / 30)
            if ok[i]:
                m[i], size[i] = a / (1 - b), np.sqrt(left @ left / 57 / (1 - b * b))
        np.testing.assert_array_equal(np.isfinite(s), ok); self.assertGreater(ok.sum(), 60); np.testing.assert_allclose(s[ok], (-(m - np.nanmean(m)) / size)[ok], rtol=1e-6)

    def test_a_recent_own_fall_gets_a_low_score(self):
        rng = np.random.default_rng(5); T, n = 330, 130; f = rng.normal(0, .01, (T, 1)); e = np.zeros((T, n))
        for t in range(1, T):
            e[t] = .8 * e[t - 1] + rng.normal(0, .01, n)
        x = f * rng.uniform(.5, 1.5, n) + np.diff(e, axis=0, prepend=0.); b = SimpleNamespace(R=pd.DataFrame(x), ok=np.ones((T, n), bool), days=np.arange(T).astype(str)); b.days = np.array([f"{k:04d}" for k in range(T)]); s = W.scores(b, "0300"); own = e[-1] - e[-6]; k = np.isfinite(s[-1]); self.assertGreater(k.sum(), 100); self.assertGreater(np.corrcoef(s[-1][k], own[k])[0, 1], .4); self.assertTrue(np.isnan(s[:300]).all()); b.R = pd.DataFrame(np.vstack([x[:320], x[320:] * 5])); np.testing.assert_allclose(W.scores(b, "0300")[:320], s[:320])

    def test_halves(self):
        p = self.pool(); ok, x = W.halves(p); self.assertTrue((x[W.SMALL] ^ x[W.LARGE] == ok).all()); self.assertTrue((x[W.UP] ^ x[W.DOWN] == ok).all()); t = -40; size = pd.DataFrame(p.b.DV.astype(float)).rolling(60, min_periods=48).mean().to_numpy()[t]; self.assertLess(size[x[W.SMALL][t]].max(), size[x[W.LARGE][t]].min()); back = p.b.AC[t - 20] / p.b.AC[t - 250] - 1; self.assertGreater(back[x[W.UP][t]].min(), back[x[W.DOWN][t]].max())

    def test_rounds_run_and_judge(self):
        p = self.pool(); p.y |= {h: W.D.forward(p.b, h).astype(float) for h in (5, 10)}; T, n = p.can.shape; plan = np.full((T, n), W.Q.NEVER); real = np.zeros((T, n), bool)
        for i in range(n):
            for q in range(20 + i % 63, T, 63):
                plan[max(q - 60, 0):q, i] = q; real[q, i] = True
        with self.spans(), mock.patch.object(W.Q, "calendar", return_value=(plan, real, None)), mock.patch.object(W, "NEED", 2), mock.patch.object(W, "FIRST", {}):
            s = np.where(p.can, np.random.default_rng(1).random(p.can.shape), np.nan); r = W.near(p, None), W.half(p), W.reverse(p, s)
        self.assertIn(r[0]["verdict"]["chosen"], W.NEAR); self.assertIn(r[1]["verdict"]["chosen"], W.HALVES); self.assertIn(r[2]["verdict"]["chosen"], W.HOLDS); self.assertEqual(r[0][W.SOON]["two"][W.NEW]["days"], r[0][W.SOON]["same_days"][W.NEW]["days"])

    def test_judging(self):
        cell = lambda t, x: {W.OLD: dict(t=t, extra=x), W.NEW: dict(t=t, extra=x)}; two = lambda w, m, a=.5, c=.0: {W.NEW: dict(net_win=w, net=m, pool_win=a, pool_net=c)}
        x = {n: dict(fifth=cell(3 if n == W.SOONER else 1, .004), rest=cell(1, .001), two=two(.6, .02), same_days=two(.55, .01)) for n in W.NEAR}; self.assertEqual(W.sooner(x)["chosen"], W.SOONER); self.assertNotIn("保留", W.sooner(x)["result"]); x[W.SOONER]["same_days"] = two(.55, .03); self.assertIn("保留", W.sooner(x)["result"])
        y = {n: dict(fifth=cell(3, .01), two=two(.6, .02), short=cell(2, 0), both=cell(2.5, 0)) for n in W.HOLDS}; self.assertNotIn("保留", W.fades(y)["result"]); y[W.fades(y)["chosen"]]["both"] = cell(1.9, 0); self.assertIn("保留", W.fades(y)["result"])
        z = {n: dict(fifth=cell(4 if n == W.UP else 2.6, .003 if n == W.UP else .002), two=two(.6, .02)) for n in W.HALVES} | {W.NOW: dict(fifth=cell(2, 0), two=two(.55, .01))}; self.assertEqual(W.sharper(z)["chosen"], W.UP); self.assertNotIn("保留", W.sharper(z)["result"]); z[W.DOWN]["fifth"] = cell(2.6, .004); self.assertIn("保留", W.sharper(z)["result"])

    def test_ruler_matches_the_existing_accounts(self):
        pn, s, can = self.market(); first = pn.days[80]; r = U.every(pn, [(s, True)], can, first, U.BASKET); a = L.account(pn, s, can, first, L.TEN, dict(goal=.03, k=10, hold=60)); j = U.mixes(U.BASKET).index(dict(goal=.03, k=10, hold=60)); x = r[U.BASKET][12 * j:12 * j + 12]; [self.assertAlmostEqual(np.mean([v[k] for v in x]), a[k]) for k in a]
        r = U.every(pn, [(s, True)], can, first, U.TEN); a = L.account(pn, s, can, first, L.PAIR, dict(hold=60, k=10)); j = U.mixes(U.TEN).index(dict(hold=60, k=10)); x = r[U.TEN][12 * j:12 * j + 12]; [self.assertAlmostEqual(np.mean([v[k] for v in x]), a[k]) for k in a]; self.assertEqual(set(r), {U.TEN, *U.PART}); part = r[f"{U.TEN}，只投入 50%"]; self.assertTrue(all(abs(p["drawdown"]) < abs(q["drawdown"]) for p, q in zip(part, r[U.TEN])))

    def test_fresh_scores_replace_the_given_ones(self):
        """每一個結果用自己的一套隨機評分；給回同一套就與原本完全相同。"""
        pn, s, can = self.market(); first = pn.days[80]; seen = []; same = U.every(pn, [(s, True)], can, first, U.PAIR); a = U.every(pn, [(None, True)], can, first, U.PAIR, lambda m: seen.append(m) or s); self.assertEqual(a, same); self.assertEqual(seen, list(range(36))); b = U.every(pn, [(None, True)], can, first, U.PAIR, lambda m: np.random.default_rng(m).random(s.shape)); self.assertGreater(len({x["yearly"] for x in b[U.PAIR]}), 30)

    def test_measure_by_hand(self):
        flat = U.measure(np.linspace(1, 2, 300), np.ones(3), np.r_[np.full(50, 9.), np.linspace(1, 1.5, 300)]); self.assertEqual([flat[f"beat_{m}"] for m in ("1", "3", "6", "12")], [1.] * 4); down = U.measure(np.r_[np.ones(100), np.full(100, .5)], np.ones(1), np.ones(200)); self.assertEqual(down["beat_1"], 0); self.assertNotIn("beat_12", down); self.assertNotIn("beat_1", U.measure(np.ones(50), np.ones(1)))
        x = U.later(np.linspace(1, 2, 800), np.ones(3), np.linspace(1, 1.5, 800)); self.assertEqual([x[k] for k in ("good_24", "good_36", "beat_1", "beat_36")], [1.] * 4); w = np.linspace(1, 2, 800); self.assertAlmostEqual(x["year_50"], np.median(w[252:] / w[:-252] - 1)); self.assertLess(x["year_10"], x["year_90"]); self.assertNotIn("year_10", U.later(np.ones(100), np.ones(1)))
        v = np.array([1., 1.5, .75, 2]); r = U.measure(v, np.array([.1, -.1, 0.])); self.assertAlmostEqual(r["yearly"], 2 ** 63 - 1); self.assertAlmostEqual(r["drawdown"], -.5); self.assertAlmostEqual(r["net_win"], 1 / 3); r = U.measure(np.linspace(1, 2, 300), np.ones(3)); self.assertEqual([r[f"good_{m}"] for m in ("1", "3", "6", "12")], [1.] * 4); q = U.middle([dict(yearly=k / 10, drawdown=-k / 10, net_win=.5) for k in range(11)]); self.assertAlmostEqual(q["yearly"], .5); self.assertAlmostEqual(q["low"], .1); self.assertAlmostEqual(q["high"], .9); self.assertAlmostEqual(q["deep"], -.9)


del luck
if __name__ == "__main__":
    unittest.main()
