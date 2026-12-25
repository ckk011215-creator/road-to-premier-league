"""「十隻分開買」虛擬交易的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
from test_win_rate import cut, world
if base.D is not None:
    import numpy as np
    import forward_short as F, forward_ten as W, win_steady as Y


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Ten(base.Sample):
    def small(self, T=760, sets=3, start=600, slump=None, **k):
        """slump：把指數在這些日子的價格減半，即低於 200 日平均線（這個隨機市況之中，指數本來一直高於平均線）。"""
        b = base.D.prepare(cut(world(760, 240, 21), T))
        for x in (b.AC, b.AO, b.AH, b.AL, b.PX) if slump else ():
            x[slump[0]:slump[1], b.spy] *= .5
        return b, W.tell(b, self.S[:, :T], str(self.b.days[start]), sets, **k)

    def test_same_stocks_as_the_frozen_version(self):
        """每日排名最前的兩隻，與已經凍結的低沽空版相同。"""
        b, f = self.b, base.X.json.load(open(f"{base.X.HERE}/results/win_rate_short.json"))["forward"]; s, can = W.signal(b, self.S); rows = F.record(b, self.S, f, str(b.days[740]), 160)[0]
        for t in range(740, 760):
            i = np.flatnonzero(can[t - 1]); best = i[np.argsort(s[t - 1, i], kind="stable")[:2]]; self.assertEqual([str(b.names[j]) for j in best if b.trade[t, j]], [x["ticker"] for x in rows if x["bought"] == str(b.days[t])])

    def test_added_days_do_not_change_the_account(self):
        b = self.b; s, can = W.signal(b, self.S); pn = SimpleNamespace(T=760, AC=b.AC.astype(float), AO=b.AO.astype(float), AH=b.AH.astype(float), AL=b.AL.astype(float), PX=b.PX.astype(float), trade=b.trade, last=b.last)
        for way in W.WAYS.values():
            more = way["hold"] + 5; pad = lambda x, v: np.concatenate([x, np.full((more, x.shape[1]), v)]); v, sold, have, nxt = W.account(W.longer(b, more), 760, pad(s, np.nan), pad(can, False), 600, way, .002); w, log = Y.ladder(pn, s, can, None, 600, way["step"], k=10, hold=way["hold"], fee=(.002, 0.))
            np.testing.assert_allclose(v, w / (W.R.CAPITAL * W.R.FX)); self.assertEqual([x[:3] for x in sold], [x[:3] for x in log]); self.assertEqual(len(have) + len(nxt), 10 + sum(x[1] == 760 for x in have)); days = [x[0] for x in sorted(sold + have)][:10]; self.assertEqual(days[0], 600); self.assertEqual([d - 600 for d in days], [n * way["step"] for n in range(10)])
            self.assertTrue(all(x[1] - x[0] >= way["hold"] for x in sold if b.last[x[2]] >= 759)); one = {(x[0], x[2]) for x in have}; self.assertEqual(len({i for _, i in one}), len(have))

    def test_random_scores_never_change(self):
        """加入新的日子或新的公司之後，已經抽出的評分不變。"""
        b = self.b; can = W.signal(b, self.S)[1]; a = W.luck(b, can, 700, 1); part = W.luck(b, can[:730], 700, 1); np.testing.assert_array_equal(a[:730], part); more = SimpleNamespace(days=b.days, names=np.r_[["AAA"], b.names]); wide = np.c_[np.zeros(len(can), bool), can]; np.testing.assert_array_equal(W.luck(more, wide, 700, 1)[:, 1:], a); self.assertTrue((np.isfinite(a[700:]) == can[700:]).all()); self.assertFalse(np.array_equal(a, W.luck(b, can, 700, 2), equal_nan=True))

    def test_earlier_trades_stay_the_same(self):
        full, part = self.small()[1], self.small(720)[1]
        for n in W.WAYS:
            a, b = full["ways"][n], part["ways"][n]; self.assertEqual(a["trades"][:len(b["trades"])], b["trades"]); held = {(x["bought"], x["ticker"]) for x in b["holding"]}; later = {(x["bought"], x["ticker"]) for x in a["trades"] + a["holding"]}; self.assertLessEqual(held, later); nxt = str(self.b.days[720]); self.assertEqual({(nxt, x) for x in b["next"]["buy"]} - later, set()); self.assertEqual({(x["sold"], x["ticker"]) for x in a["trades"] if x["sold"] == nxt}, {(nxt, x) for x in b["next"]["sell"]})

    def test_report(self):
        b, r = self.small(judge="2000-01-01"); self.assertEqual(r["days"], 160); m = b.AC[:, b.spy]; self.assertAlmostEqual(r["market"]["gain"], m[-1] / b.AO[600, b.spy] - 1, places=5); self.assertEqual(len(r["lowest"]), 12)
        for n, v in r["ways"].items():
            x, y = (v["fees"][f] for f in W.FEES); self.assertGreater(x["gain"], y["gain"]); self.assertEqual(x["sold"], len(v["trades"])); self.assertLessEqual(x["random"]["10"], x["random"]["90"]); self.assertEqual(len(v["holding"]) + len(v["next"]["buy"]), 10 + len(v["next"]["sell"])); self.assertEqual(set(r["verdict"][n]), {"回報高過隨機評分的中位數", "勝率高過隨機評分"})
        self.assertIsNone(self.small()[1]["verdict"])

    def test_half_invested_account_follows_the_same_trades(self):
        """丙：買賣與甲相同，每次買入用戶口總值的 5%。用手計一次。"""
        b, r = self.small(); way = W.WAYS["甲：各持有 60 日"]; x = r["ways"]["甲：各持有 60 日"]; at = {str(d): k for k, d in enumerate(b.days)}; name = {str(n): i for i, n in enumerate(b.names)}; o = lambda t, i: b.AO[t, i] if np.isfinite(b.AO[t, i]) else b.AC[t, i]; cash, have, v = 1., {}, []
        trades = [(at[q["bought"]], name[q["ticker"]], at[q["sold"]]) for q in x["trades"]] + [(at[q["bought"]], name[q["ticker"]], 9999) for q in x["holding"]]; self.assertTrue(all(b.last[i] >= 759 for _, i, _ in trades))
        for t in range(600, 760):
            for bought, i, sold in trades:
                if sold == t:
                    cash += have.pop((bought, i)) * o(t, i) * (1 - .0005)
            for bought, i, _ in trades:
                if bought == t:
                    spend = min(cash, .05 * (cash + sum(q * o(t, j) for (_, j), q in have.items()))); cash -= spend; have[bought, i] = spend * (1 - .0005) / o(t, i)
            v.append(cash + sum(q * b.AC[t, j] for (_, j), q in have.items()))
        h = r["half"][W.HALF][W.MAIN]; self.assertAlmostEqual(h["gain"], v[-1] - 1, places=6); w = np.r_[1., v]; self.assertAlmostEqual(h["drawdown"], (w / np.maximum.accumulate(w) - 1).min(), places=6); self.assertGreater(h["drawdown"], x["fees"][W.MAIN]["drawdown"])

    def test_waiting_accounts_by_hand(self):
        """丁、戊、己、庚、辛：用手逐日計一次。收市後決定賣不賣，下一個開市賣出，同一個開市再買排名最前、昨日收市時未持有的一隻。
        己：現金放在一起，每次買入用總值的 5%；昨日指數收市低於 200 日平均線就不買，之後每日再看，返回線上就補買。"""
        b, r = self.small(slump=(620, 655)); m = b.AC[:, b.spy].astype(float); s, can = W.signal(b, self.S[:, :760]); o = lambda t, i: float(b.AO[t, i] if np.isfinite(b.AO[t, i]) else b.AC[t, i]); day = lambda t: str(b.days[t]); seen = set(); self.assertEqual(list(r["patient"]), list(W.LATER))
        for n, (goal, hold, cap) in W.LATER.items():
            x, calm, parts = r["patient"][n], n == W.CALM, W.SIZE.get(n, 10); self.assertEqual(x.get("paused"), False if calm else None)
            for f, side in W.FEES.items():
                have, cash, sold, v, late_buy = {}, {-1: 1.} if calm else {k: 1 / parts for k in range(parts)}, [], [], set(); due = set()
                for t in range(600, 760):
                    taken = {i for i, _, _ in have.values()}
                    for k in range(parts):
                        if t < 600 + 60 // parts * k:
                            continue
                        if k in have:
                            i, at, q = have[k]; net = b.AC[t - 1, i] * (1 - side) ** 2 / o(at, i) - 1; rich = goal is not None and net >= goal
                            if not (k in due or rich or t - at >= cap or (t - at >= hold and net >= 0)):
                                continue
                            if not b.trade[t, i]:                                        # 當日停牌，順延到有成交的一日
                                due.add(k); seen.add("停牌"); continue
                            due.discard(k)
                            seen.add("賺夠" if rich and t - at < hold else "等過" if t - at > hold else "準時"); cash[-1 if calm else k] += q * o(t, i) * (1 - side); sold.append((at, t, i, (1 - side) ** 2 * o(t, i) / o(at, i) - 1)); del have[k]
                        if calm and m[t - 1] < m[t - 200:t].mean():
                            seen.add("停買"); late_buy.add(k); continue
                        if k in late_buy:
                            seen.add("補買"); late_buy.remove(k)
                        z = np.where(can[t - 1], s[t - 1], np.inf); z[list(taken)] = np.inf; i = int(np.argmin(z)); self.assertTrue(b.trade[t, i] and b.last[i] >= 759); spend = min(cash[-1], .05 * (cash[-1] + sum(q * o(t, j) for j, _, q in have.values()))) if calm else cash[k]; cash[-1 if calm else k] -= spend; have[k] = (i, t, spend * (1 - side) / o(t, i)); taken.add(i)
                    v.append(sum(cash.values()) + sum(q * b.AC[t, i] for i, _, q in have.values()))
                y, w, won, late = x["fees"][f], np.r_[1., v], sum(z[3] > 0 for z in sold), sum(760 - at > hold for _, at, _ in have.values()); self.assertEqual((y["sold"], y["late"]), (len(sold), late)); self.assertAlmostEqual(y["gain"], v[-1] - 1, places=6); self.assertAlmostEqual(y["drawdown"], (w / np.maximum.accumulate(w) - 1).min(), places=6); self.assertAlmostEqual(y["win"], won / len(sold)); self.assertAlmostEqual(y["strict"], won / (len(sold) + late)); self.assertAlmostEqual(y["net"], np.mean([z[3] for z in sold]), places=6)
                if f == W.MAIN:
                    self.assertEqual({(z["bought"], z["sold"], z["ticker"]) for z in x["trades"]}, {(day(a), day(e), str(b.names[i])) for a, e, i, _ in sold}); self.assertEqual({(z["bought"], z["ticker"]) for z in x["holding"]}, {(day(a), str(b.names[i])) for i, a, _ in have.values()})
        self.assertEqual(seen, {"賺夠", "等過", "準時", "停牌", "停買", "補買"})

    def test_waiting_accounts_say_what_to_do_next(self):
        """只有第 720 日或之前的資料時，之前的買賣不變；列出的下一個開市買賣，與之後真正發生的一樣。"""
        nxt = str(self.b.days[720]); some = 0
        for slump, n in [(None, n) for n in W.LATER] + [((700, 730), W.CALM)]:
            a, c = self.small(slump=slump)[1]["patient"][n], self.small(720, slump=slump)[1]["patient"][n]; key = lambda v: {(x["bought"], x["ticker"]) for x in v}; self.assertEqual([x for x in a["trades"] if x["sold"] < nxt], c["trades"]); self.assertEqual({x["ticker"] for x in a["trades"] if x["sold"] == nxt}, set(c["next"]["sell"])); self.assertEqual({i for d, i in key(a["trades"] + a["holding"]) if d == nxt}, set(c["next"]["buy"])); some += len(c["next"]["sell"])
            if n == W.CALM:
                self.assertEqual(c["paused"], slump is not None); self.assertTrue(slump is None or c["next"]["buy"] == [])
        self.assertGreater(some, 0)

    def test_the_calm_account_differs_only_by_money_when_the_market_is_high(self):
        """指數一直高於平均線：己的買賣與戊完全相同，跌幅較小；指數低於平均線時，其他戶口完全不受影響。"""
        names = list(W.LATER); a, c = self.small()[1]["patient"], self.small(slump=(620, 655))[1]["patient"]; e, calm = a[names[1]], a[W.CALM]; self.assertEqual([calm[k] for k in ("trades", "holding", "next")], [e[k] for k in ("trades", "holding", "next")])
        for f in W.FEES:
            self.assertEqual([calm["fees"][f][k] for k in ("sold", "win", "net")], [e["fees"][f][k] for k in ("sold", "win", "net")]); self.assertGreater(calm["fees"][f]["drawdown"], e["fees"][f]["drawdown"])
        self.assertEqual([a[n] for n in names[:2]], [c[n] for n in names[:2]]); self.assertNotEqual(calm["trades"], c[W.CALM]["trades"]); days = {str(d) for d in self.b.days[621:656]}; self.assertFalse(days & {x["bought"] for x in c[W.CALM]["trades"] + c[W.CALM]["holding"]})

    def test_before_the_first_day(self):
        """開始日之前，只列出第一個開市日要買的一隻。"""
        b, r = self.small(600); self.assertEqual(r["days"], 0); self.assertNotIn("market", r); s, can = W.signal(b, self.S[:, :600]); i = np.flatnonzero(can[-1]); best = str(b.names[i[np.argmin(s[-1, i])]])
        for v in r["ways"].values():
            self.assertEqual(v["next"], dict(sell=[], buy=[best])); self.assertEqual(v["trades"] + v["holding"], [])
        for v in r["patient"].values():
            self.assertEqual(v["next"], dict(sell=[], buy=[best])); self.assertEqual(v["trades"] + v["holding"], []); self.assertEqual(v["fees"][W.MAIN]["sold"], 0); self.assertNotIn("gain", v["fees"][W.MAIN])
        v = self.small(600, slump=(590, 600))[1]["patient"]; self.assertEqual([x["next"]["buy"] for x in v.values()], [[best], [best], [], [best], [best]]); self.assertTrue(v[W.CALM]["paused"])


if __name__ == "__main__":
    unittest.main()
