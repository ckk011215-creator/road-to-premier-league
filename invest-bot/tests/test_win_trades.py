"""第九十九輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。沒有 C 編譯器的話，略過讀檔的測試。"""
import io, os, shutil, subprocess, sys, tempfile, unittest, zipfile
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
if base.D is not None:
    import numpy as np
    import win_next as N, win_short as H, win_trades as W, win_trades_ai as I
SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "research", "trades.c")


def packed(lines, name="x.txt", way=zipfile.ZIP_DEFLATED):
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w", way) as z:
        z.writestr(name, "\r\n".join(lines))
    return f.getvalue()


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Trades(base.Sample):
    @unittest.skipIf(shutil.which("gcc") is None, "沒有 C 編譯器")
    def test_reads_a_month_and_sorts_every_trade(self):
        with tempfile.TemporaryDirectory() as d:
            tool, tick, out = f"{d}/trades", f"{d}/tickers.txt", f"{d}/x.bin"; subprocess.run(["gcc", "-O2", "-Wall", "-Werror", "-o", tool, SOURCE, "-lz"], check=True); open(tick, "w").write("AAA\nBRK.B\nAA\n")
            rows = ["Q|AAA|20120103|9:31:08|S|100|35.955||", "Q|AAA|20120103|09:59:59|S|10|35.950100||", "N|AAA|20120103|10:00:00|E|200.5|35.9599||", "Q|AAA|20120103|15:30:00|S|10000|35.95||", "Q|BRK.B|20120131|16:00:00|S|7|80||", "Q|AA|20120103|8:21:52|S|300|10.0039||", "Q|ZZZ|20120103|10:00:00|S|1|1||", "Q|AA|20120103|11:00:00|S|1000|10.0061||"]
            say = lambda b: subprocess.run([tool, tick, out], input=b, capture_output=True); r = say(packed(["MarketCenter|Symbol|Date|Time|ShortType|Size|Price|LinkIndicator|"] + rows + [str(len(rows))])); self.assertEqual(r.returncode, 0); self.assertEqual(r.stdout.split(), [b"10", b"7", b"0", b"8"])
            x = np.fromfile(out, np.float32).reshape(31, 3, 129); v, c = x[..., :64].reshape(31, 3, 4, 4, 4), x[..., 64:128].reshape(31, 3, 4, 4, 4); self.assertEqual(v[2, 0, 2, 1, 0], 100); self.assertEqual(v[2, 0, 1, 0, 0], 10); self.assertEqual(v[2, 0, 3, 1, 1], 200.5); self.assertEqual(x[2, 0, 128], 200.5); self.assertEqual(v[2, 0, 0, 3, 2], 10000); self.assertEqual(v[30, 1, 0, 0, 3], 7); self.assertEqual(v[2, 2, 1, 1, 3], 300); self.assertEqual(v[2, 2, 3, 1, 1], 1000)
            self.assertEqual(c.sum(), 7); self.assertAlmostEqual(v.sum(), 100 + 10 + 200.5 + 10000 + 7 + 300 + 1000); big = packed(["Q|AAA|20120103|9:31:08|S|100|35.955||"] * 200000 + ["200000"]); say(big); self.assertEqual(np.fromfile(out, np.float32).sum(), 200000 * 101)                                     # 跨越多個緩衝區
            r = say(packed(["MarketCenter|Symbol|Date|Time|ShortType|Size|Price|LinkIndicator", "D|AAA|20120103|9:31:08|S|100|35.95|", "1"], way=zipfile.ZIP_STORED)); self.assertEqual(r.stdout.split(), [b"3", b"1", b"0", b"1"]); self.assertEqual(np.fromfile(out, np.float32).sum(), 101)          # 沒有壓縮的細檔案
            self.assertNotEqual(say(big[:len(big) // 2]).returncode, 0); self.assertNotEqual(say(b"<html>").returncode, 0)                                                                 # 檔案不完整或不是 zip，要報錯

    def test_symbols_of_the_day_and_check_against_daily_files(self):
        names = ["META", "KO", "SPY"]; t = W.tickers(names); self.assertEqual(t, ["FB", "KO", "META", "SPY"]); spots = {s: j for j, s in enumerate(t)}; x = np.zeros((31, 4, 129)); x[6, 0, 0] = x[6, 0, 64] = 50; x[7, 0, 0], x[7, 0, 64] = 60, 1; x[8, 2, 0], x[8, 2, 64] = 70, 1; x[8, 0, 0], x[8, 0, 64] = 999, 1; x[8, 1, 3], x[8, 1, 67] = 5, 1                               # 2022-06-08 或之前用 FB
        M, D = W.own(x, "2022-06", names, spots); self.assertEqual(M[0, 0], 50 + 60 + 70); self.assertEqual(D[8, 0], 70); self.assertEqual(M[1, 3], 5); self.assertEqual(D[8, 1], 0); self.assertTrue(np.isnan(D[5, 0]))                                                                                     # 正常時間以外不計入核對

    def test_only_published_months_are_used(self):
        ms = W.months("2011-11", "2012-02"); self.assertEqual(ms, ["2011-11", "2011-12", "2012-01", "2012-02"]); self.assertEqual(W.latest(["2011-12-14", "2011-12-15", "2012-01-14", "2012-01-17", "2012-02-14", "2012-02-15"], ms).tolist(), [-1, 0, 0, 1, 1, 2])

    def test_shares_and_measures_by_hand(self):
        X = np.zeros((1, 2, 129), np.float32); at = lambda kind, big, when: kind * 16 + big * 4 + when; X[0, 0, at(3, 1, 1)], X[0, 0, at(1, 0, 0)], X[0, 0, at(0, 3, 2)], X[0, 0, at(2, 1, 1)], X[0, 0, at(3, 3, 3)] = 20, 10, 40, 30, 500; p = W.split(X); self.assertAlmostEqual(p["buy"][0, 0], .2); self.assertAlmostEqual(p["sell"][0, 0], .1); self.assertAlmostEqual(p["rest"][0, 0], .7); self.assertAlmostEqual(p["large"][0, 0], .4); self.assertTrue(np.isnan(p["buy"][0, 1]))
        m = W.measures(np.array([[.5, .5], [.5, .5]]), p, np.array([-1, 0])); self.assertTrue(all(np.isnan(v[0]).all() for v in m.values())); S, V = 50., 100.; a, b, c, d = .2, .1, .7, .4; self.assertAlmostEqual(m[W.MAIN][1, 0], (1 - a) * S / (V - a * S)); self.assertAlmostEqual(m[W.REST][1, 0], c * S / (V - a * S - b * S)); self.assertAlmostEqual(m[W.SHORTS][1, 0], b * S / V); self.assertAlmostEqual(m[W.LARGE][1, 0], d * S / V); self.assertAlmostEqual(m[W.BUYS][1, 0], -a * S / V)

    def test_download_rule(self):
        r = lambda **k: {n: dict(fifth={W.OLD: dict(t=k.get(n, 0.))}) for n in (W.NOW, *W.WAYS)}; x = W.choose(r(**{W.NOW: 2.8, W.MAIN: 2.5}), W.OLD); self.assertTrue(x["go_on"]); self.assertEqual(x["judge"], [W.MAIN]); x = W.choose(r(**{W.NOW: 2.8, W.MAIN: 2.4, W.LARGE: 3.}), W.OLD); self.assertFalse(x["go_on"]); self.assertEqual(x["judge"], [])
        x = W.choose(r(**{W.NOW: 2.8, W.MAIN: 2.4, W.LARGE: 3.2}), W.OLD); self.assertTrue(x["go_on"]); self.assertEqual(x["judge"], [W.MAIN, W.LARGE])

    def test_whole_round_on_made_up_months(self):
        """用假的每月合計走一次全部步驟。"""
        p = self.pool(); days = [str(d) for d in p.b.days]; ms = W.months(days[0][:7], days[-1][:7]); X = np.random.default_rng(0).gamma(2., 100., (len(ms), len(p.b.names), 129)).astype(np.float32); part, at = W.split(X), W.latest(days, ms); m = W.measures(p.short, part, at); can = p.can & np.logical_and.reduce([np.isfinite(v) for v in m.values()]); self.assertGreater(can.sum(), 100)
        with self.spans():
            r = W.compare(p, m, can, N.TWO)
        self.assertEqual(set(r), {W.NOW, *W.WAYS, "與現有的名次相關"}); x = W.choose(r, N.OLD); self.assertIn(x["best"], W.WAYS); v = W.confirm(r, W.MAIN, N.NEW); self.assertEqual(len(v["checks"]), 3); q = W.picture(part, can, at, ms); self.assertAlmostEqual(sum(q["yearly"][days[-1][:4]][k] for k in ("buy", "sell", "rest")), 1.)

    def test_time_of_day(self):
        X = np.zeros((1, 2, 129), np.float32); at = lambda kind, big, when: kind * 16 + big * 4 + when; X[0, 0, at(0, 0, 0)], X[0, 0, at(1, 2, 1)], X[0, 0, at(3, 1, 2)], X[0, 0, at(2, 1, 3)] = 20, 50, 30, 900; h = W.clock(X); np.testing.assert_allclose(h[0, 0], [.2, .5, .3]); self.assertTrue(np.isnan(h[0, 1]).all())
        m = W.hours(np.array([[.4, .4], [.4, .4]]), h, np.array([-1, 0])); self.assertTrue(all(np.isnan(v[0]).all() for v in m.values())); self.assertAlmostEqual(m[W.OPEN][1, 0], .08); self.assertAlmostEqual(m[W.MIDDAY][1, 0], .2); self.assertAlmostEqual(m[W.EARLY][1, 0], .28)
        r = lambda **k: {n: dict(fifth={W.OLD: dict(t=k.get(n, 0.))}) for n in (W.NOW, *W.CLOCK)}; self.assertEqual(W.pick(r(**{W.NOW: 2.8, W.EARLY: 3.2}), W.OLD), dict(t={W.NOW: 2.8, W.OPEN: 0., W.MIDDAY: 0., W.EARLY: 3.2}, best=W.EARLY, go_on=True)); self.assertFalse(W.pick(r(**{W.NOW: 2.8, W.OPEN: 3.}), W.OLD)["go_on"])

    def test_ai_sees_only_the_last_published_month(self):
        X = np.zeros((1, 1, 129), np.float32); at = lambda kind, big, when: kind * 16 + big * 4 + when; X[0, 0, at(3, 1, 1)], X[0, 0, at(0, 2, 3)] = 30, 70; X[0, 0, 64 + at(3, 1, 1)], X[0, 0, 64 + at(0, 2, 3)] = 3, 1; m = dict(zip(I.NAMES, I.mix(X)[0, 0])); self.assertEqual(len(m), 40); self.assertAlmostEqual(m["0.6 至 1 美仙，佔股數"], .3, 6); self.assertAlmostEqual(m["整數美仙，佔宗數"], .25, 6); self.assertAlmostEqual(m["20,000 至 200,000 美元，佔股數"], .7, 6); self.assertAlmostEqual(m["正常時間以外，佔宗數"], .25, 6); self.assertAlmostEqual(m["整數美仙，20,000 至 200,000 美元，佔股數"], .7, 6)
        p = self.pool(); days = [str(d) for d in p.b.days]; ms = W.months(days[0][:7], days[-1][:7]); X = np.random.default_rng(0).gamma(2., 100., (len(ms), len(p.b.names), 129)).astype(np.float32); times = np.ones(p.b.AC.shape); a = I.Rows(p.b, p.S, times, ms, X); self.assertEqual(a.X.shape[1], len(a.names)); self.assertEqual(a.names[-40:], I.NAMES); t = 700; k = W.latest(days, ms)[t]; Y = X.copy(); Y[k + 1:] = np.random.default_rng(1).gamma(2., 100., Y[k + 1:].shape); b = I.Rows(p.b, p.S, times, ms, Y); z = a.t <= t; np.testing.assert_array_equal(a.X[z], b.X[z]); self.assertFalse(np.array_equal(np.nan_to_num(a.X), np.nan_to_num(b.X)))
        d = a.t == t; i = a.i[d]; q = I.mix(X)[k, i, 3]; self.assertEqual(np.argsort(q).tolist(), np.argsort(a.X[d, -40 + 3]).tolist())

    def test_ai_rules(self):
        r = lambda **k: {n: dict(fifth={W.OLD: dict(t=k[n])}, two={W.OLD: dict(net_win=k[n] / 10, net=k[n] / 100)}) for n in k}; x = {W.NOW: 2.6, I.PLAIN: 2.4, I.RICH: 2.95}; self.assertTrue(I.go(r(**x), W.OLD)["go_on"]); self.assertFalse(I.go(r(**(x | {I.PLAIN: 2.7})), W.OLD)["go_on"]); v = I.confirm(r(**x), W.OLD); self.assertEqual(len(v["checks"]), 4); self.assertTrue(all(v["checks"].values())); self.assertFalse(all(I.confirm(r(**(x | {I.PLAIN: 3.})), W.OLD)["checks"].values()))

    def test_average_of_two_ranks(self):
        """第一百零四輪：兩個名次的平均，只在可以選的公司之中排；揀選條件兩項都要符合。"""
        short, retail, can = np.array([[.1, .2, .3, .4, .0]]), np.array([[.04, .01, .02, .03, .0]]), np.array([[True, True, True, True, False]]); x = W.both(short, retail, can); np.testing.assert_allclose(x[0, :4], [(.25 + 1.) / 2, (.5 + .25) / 2, (.75 + .5) / 2, (1. + .75) / 2]); self.assertTrue(np.isnan(x[0, 4]))
        q = lambda t, w, n: dict(fifth={W.OLD: dict(t=t)}, two={W.OLD: dict(net_win=w, net=n)}); now = q(2.8, .74, .048); go = lambda *v: W.worth({W.NOW: now, W.BOTH: q(*v)}, W.OLD)["go_on"]; self.assertTrue(go(3.1, .74, .048)); self.assertFalse(go(3.05, .75, .05)); self.assertFalse(go(3.5, .73, .05)); self.assertFalse(go(3.5, .75, .047))


if __name__ == "__main__":
    unittest.main()
