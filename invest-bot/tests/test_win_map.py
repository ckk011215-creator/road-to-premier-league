"""第一百零五及一百零六輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_map as W, win_share as P, win_wait as A


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Map(unittest.TestCase):
    market = other.Luck.market

    def test_without_a_goal_it_is_the_waiting_rule(self):
        """沒有止賺目標時，與第一百零三輪完全相同；最長日數等於期滿日數時，與第九十八輪相同。"""
        pn, s, can = self.market(n=60); pn.last[:6] = [130, 180, 200, 240, 300, 350]
        for i in range(6):
            pn.trade[pn.last[i] + 1:, i] = False; pn.AC[pn.last[i] + 1:, i] = pn.AC[pn.last[i], i]; can[pn.last[i] + 1:, i] = False; s[:, i] = .001 * i
        for hold in (60, 20):
            self.assertEqual(W.plan(pn, s, can, 70, None, hold, hold), P.plan(pn, s, can, 70, hold // 10, 10, hold)); self.assertEqual(W.plan(pn, s, can, 70, None, hold, 120), A.plan(pn, s, can, 70, hold // 10, 10, hold, 120))

    def test_when_to_leave(self):
        pn, _, _ = self.market(T=80, n=4); pn.trade[:] = True; pn.last[:] = 79; pn.AO[:] = pn.AC[:] = 10.; pn.AC[13:16, 0] = 10.6; pn.AC[16:40, 0] = 9.; pn.AC[40:, 0] = 10.2; go = lambda *w: W.leave(pn, 10, 0, *w)
        self.assertEqual(go(.05, 10, 10), 14)                                    # 第 13 日收市賺夠 5%，下一日開市賣出
        self.assertEqual(go(.10, 10, 10), 20); self.assertEqual(go(.10, 10, 20), 30); self.assertEqual(go(.10, 10, 60), 41); self.assertEqual(go(None, 10, 60), 41)      # 未夠一成；期滿時虧蝕就等
        self.assertEqual(go(.0605, 10, 10), 20)                                  # 10.6 扣除收費後不足 6%
        self.assertEqual(go(None, 5, 60), 15)                                    # 第 14 日收市不蝕，期滿準時賣出
        pn.last[0] = 35; self.assertEqual(go(None, 10, 60), 70)                  # 除牌之後的價錢不計

    def test_only_prices_until_yesterday(self):
        pn, s, can = self.market(T=700, n=40)
        for rule in ((.05, 60, 120), (.20, 20, 60)):
            deals = [x for x in W.plan(pn, s, can, 70, *rule) if x[1] < pn.T]; self.assertGreater(len(deals), 20)
            for t, e, _, i, _ in deals:
                old = pn.AC[:, i].copy(); a = W.leave(pn, t, i, *rule); pn.AC[a:, i] *= np.random.default_rng(t).choice([.2, 5.]); self.assertEqual(W.leave(pn, t, i, *rule), a); pn.AC[:, i] = old

    def test_the_whole_map_and_the_unsold(self):
        pn, s, can = self.market(T=1300, n=60); r = W.every(pn, [(s, True)], can, pn.days[70], pn.AC[:, 0], [W.LONG, (.05, 60, 120), (None, 60, 250)]); a, b, c = r.values(); old = A.every(pn, [(s, True)], can, pn.days[70], pn.AC[:, 0])[A.TEN][A.NOW]
        for k in ("yearly", "drawdown", "net_win", "held"):
            self.assertAlmostEqual(a[k], old[k])
        self.assertGreater(b["net_win"], a["net_win"]); self.assertLess(b["held"], a["held"]); self.assertGreater(c["held"], a["held"]); self.assertLessEqual(c["strict"], c["net_win"]); self.assertEqual(a["strict"], a["net_win"]); self.assertEqual(len({W.name(x) for x in W.RULES}), 35)

    def test_choice_uses_only_the_early_years(self):
        q = lambda y, z, w, h=60: dict(yearly=y, drawdown=z, net_win=w, held=h); early = {W.name(x): q(.10, -.18, .99) for x in W.RULES}; early[W.name(W.LONG)] = q(.20, -.18, .70); early[W.name(W.SHORT)] = q(.18, -.18, .60, 20); early[W.name((.05, 60, 250))] = q(.195, -.195, .90); early[W.name((.03, 60, 250))] = q(.19, -.21, .95); early[W.name((.03, 20, 60))] = q(.175, -.19, .85, 15); early[W.name((.03, 20, 120))] = q(.175, -.19, .88, 26)
        r = dict(real_old=early); c = W.choose(r); self.assertEqual(c["不限日數"]["rule"], [.05, 60, 250]); self.assertEqual(c["短炒"]["rule"], [.03, 20, 60])
        late = {W.name(x): q(.14, -.33, .62) for x in W.RULES}; late[c["不限日數"]["name"]] = q(.135, -.345, .85); late[c["短炒"]["name"]] = q(.135, -.36, .85); fall = {n: q(0., -.48, .6) for n in late}; r |= dict(chosen=c, real_new=late, crash_2000=fall, crash_2008=fall); j = W.judge(r); self.assertEqual(j["不限日數"]["result"], "合格"); self.assertEqual(j["短炒"]["result"], "不合格")

    def test_part_of_the_money(self):
        """第一百零六輪：同一批買賣，投入一半的跌幅較淺；判斷要兩段時間都符合。"""
        pn, s, can = self.market(T=1300, n=60); d = W.plan(pn, s, can, 70, None, 60, 120); a, b = (W.tell(pn, d, 70, 60, 120, pn.AC[:, 0], w, True) for w in (.5, 1.)); self.assertEqual(a["net_win"], b["net_win"]); self.assertGreater(a["drawdown"], b["drawdown"])
        q = lambda y, z, w: dict(yearly=y, drawdown=z, net_win=w); one = lambda *v: {W.name(W.LONG): {f"投入 {p}%": q(.08, -.17, .62) for p in (50, 75)}, W.name((None, 60, 120)): {f"投入 {p}%": q(*v) for p in (50, 75)}}; self.assertTrue(all(v["result"] == "合格" for v in W.verdict(dict(safe_all=one(.078, -.18, .8), safe_new=one(.078, -.18, .8))).values())); self.assertTrue(all(v["result"] == "不合格" for v in W.verdict(dict(safe_all=one(.078, -.18, .8), safe_new=one(.07, -.18, .8))).values()))

    def test_middle_of_the_map(self):
        """第一百零八輪：只看未用過的年代及兩次大跌市；差一項都不合格。"""
        q = lambda y, z, w: dict(yearly=y, drawdown=z, net_win=w); base = W.name(W.LONG); a, b = (W.name(x) for x in W.MIDDLE.values()); one = lambda z: {base: q(.09, -.45, .60), a: q(.085, -.46, .85), b: q(.075, -.45, .80)}; fall = lambda z: {base: q(0., -.48, .5), a: q(0., z, .8), b: q(0., -.48, .8)}
        r = W.settle(dict(middle_fresh=one(0), middle_2000=fall(-.50), middle_2008=fall(-.50))); self.assertEqual([v["result"] for v in r.values()], ["合格", "不合格"]); self.assertEqual(W.settle(dict(middle_fresh=one(0), middle_2000=fall(-.50), middle_2008=fall(-.52)))["甲"]["result"], "不合格"); self.assertEqual(a, "賺 3% 就賣；第 60 日起，不蝕就賣，最長 120 日"); self.assertEqual(b, "賺 3% 就賣；最長持有 60 日"); self.assertLess(W.FRESH[1], W.H.FIRST)


if __name__ == "__main__":
    unittest.main()
