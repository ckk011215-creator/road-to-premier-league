"""用美國證監會的公開財報選股。規則見 WIN_RATE.md「公司財報測試」。

用法：python win_filings.py fetch  --out 資料夾 --agent "程式名稱及聯絡方法"                    從 data.sec.gov 下載財報
      python win_filings.py shorts --out 同上 --agent 同上 --data win_data 的輸出              從 cdn.finra.org 下載每日沽空量
      python win_filings.py interest --out 同上 --agent 同上 --data 同上                       從 cdn.finra.org 下載每半月短倉
      python win_rawprice.py --data 同上 --out 同上                                            反推當日真實股價，用來計市值
      python win_filings.py build  --data 同上 --out 同上                                      整理成每日可用的資料：filings.npy、value.npy（市值）、short.npy、interest.npy
      python win_filings_test.py   --data 同上 --out 同上                                      測試並寫入結果檔
證監會要求自動程式在名稱寫明聯絡方法，並限制每秒最多 10 次請求；這裏每秒最多 5 次。

原則：每份財報只在申報日或之後使用，當時未知道的數字不會用。拆股比例及單位更正會用到之後的文件，但只用來還原當時的真實數字。
"""
import argparse, functools, gzip, json, os, re, threading, time, urllib.error, urllib.request, warnings
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import date, datetime
from zoneinfo import ZoneInfo
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); SITE = "https://data.sec.gov"; START = "2009-06-01"; SHORT_START, SHORT_MERGED = "2009-08-03", "2018-08-01"
_lock, _next = threading.Lock(), [0.0]


def get(url, agent, pause=.2):
    """下載一個檔案；找不到就傳回 None。被拒絕（403、429）就停止，不會重試。"""
    with _lock:
        wait = _next[0] - time.time(); _next[0] = max(_next[0], time.time()) + pause
    if wait > 0:
        time.sleep(wait)
    for n in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": agent, "Accept-Encoding": "gzip"}), timeout=60) as r:
                b = r.read(); return gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b
        except urllib.error.HTTPError as e:
            b = e.read(); b = gzip.decompress(b) if e.headers.get("Content-Encoding") == "gzip" else b
            if e.code == 404 or e.code == 403 and b"<Code>AccessDenied</Code>" in b:                      # 後者是檔案儲存系統對「沒有這個檔案」的標準回應
                return None
            if e.code in (403, 429):
                raise SystemExit(f"網站拒絕請求（{e.code}），停止下載")
            time.sleep(2 ** n)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(2 ** n)
    raise SystemExit(f"下載失敗：{url}")


def save(path, b):
    with gzip.open(path + ".part", "wb", 5) as f:
        f.write(b)
    os.replace(path + ".part", path)


def companies():
    """股票代號對證監會編號；公司轉過編號的話，「@日期」之後改用新編號。"""
    out = {}
    for line in open(f"{HERE}/filings_companies.txt", encoding="utf-8"):
        name, ids = line.strip().split("=")
        out[name] = [(int(c.split("@")[0]), c.split("@")[1] if "@" in c else "0000-00-00") for c in ids.split(",")]
    return out


KEEP = ("8-K", "10-Q", "10-K", "10-KT", "10-QT", "4", "4/A")


def filings(j):
    """申報清單只留下需要的幾種文件，每份一行。"""
    return [[j[k][i] for k in ("form", "filingDate", "reportDate", "acceptanceDateTime", "items")] for i, f in enumerate(j["form"]) if f in KEEP]


def company(cik, out, agent):
    """一間公司的全部財務數字（companyfacts）及申報清單（submissions，包括較舊的分頁）。"""
    a, b = f"{out}/facts/{cik}.json.gz", f"{out}/lists/{cik}.json.gz"
    if not os.path.exists(a):
        x = get(f"{SITE}/api/xbrl/companyfacts/CIK{cik:010d}.json", agent); save(a, x or b"{}")
    if not os.path.exists(b):
        x = get(f"{SITE}/submissions/CIK{cik:010d}.json", agent); j = json.loads(x) if x else {"filings": {"recent": {"form": []}, "files": []}}; rows = filings(j["filings"]["recent"])
        for f in j["filings"]["files"]:
            if f["filingTo"] >= "2009-01-01":
                y = get(f"{SITE}/submissions/{f['name']}", agent); rows += filings(json.loads(y)) if y else []
        save(b, json.dumps(dict(name=j.get("name"), sic=j.get("sic"), rows=rows)).encode())


def fetch(out, agent, workers=4):
    for d in ("facts", "lists"):
        os.makedirs(f"{out}/{d}", exist_ok=True)
    ids = sorted({c for v in companies().values() for c, _ in v}); t = time.time()
    with ThreadPoolExecutor(workers) as pool:
        for n, _ in enumerate(pool.map(lambda c: company(c, out, agent), ids), 1):
            if n % 50 == 0 or n == len(ids):
                print(f"{n}/{len(ids)} 間公司，{time.time() - t:.0f} 秒", flush=True)


def shorts(path, out, agent, workers=4):
    """每日沽空成交量，每個交易日一個檔案。2018 年 8 月之前官方分開三份（兩個場外成交申報系統及另類報價系統），這裏接成一個。"""
    os.makedirs(f"{out}/short", exist_ok=True); days = [str(d) for d in np.load(f"{path}/base.npz")["days"] if d >= SHORT_START]
    def one(d):
        p = f"{out}/short/{d}.txt.gz"
        if not os.path.exists(p):
            save(p, b"".join(get(f"https://cdn.finra.org/equity/regsho/daily/{k}shvol{d.replace('-', '')}.txt", agent) or b"" for k in (("CNMS",) if d >= SHORT_MERGED else ("FNSQ", "FNYX", "FNRA"))))
        return os.path.getsize(p) > 5000
    with ThreadPoolExecutor(workers) as pool:
        empty = 0
        for n, ok in enumerate(pool.map(one, days), 1):
            empty = 0 if ok else empty + 1
            if empty > 10:
                raise SystemExit("連續多日沒有檔案，停止下載")
            if n % 200 == 0 or n == len(days):
                print(f"{n}/{len(days)} 日", flush=True)


def settlements(days):
    """短倉結算日：每月 15 日（或之前最近的交易日）及每月最後一個交易日。"""
    m = pd.Series(list(days), index=[d[:7] for d in days]); half = m[[d[8:] <= "15" for d in days]].groupby(level=0).last(); half = half if m.iloc[-1][8:] >= "15" else half[half.index < m.index[-1]]
    return sorted(set(half) | set(m.groupby(level=0).last().iloc[:-1]))                           # 最後一個月未過完，不計月底；未到 15 日，不計月中


def interest(path, out, agent):
    """每半月公布一次的短倉：每隻股票有多少股已沽空而未買回。2021 年 6 月起才包括交易所上市的股票。"""
    os.makedirs(f"{out}/interest", exist_ok=True); days, n = [str(d) for d in np.load(f"{path}/base.npz")["days"] if d >= "2021-05-20"], 0
    for d in settlements(days):
        p = f"{out}/interest/{d}.txt.gz"
        if not os.path.exists(p):
            b = get(f"https://cdn.finra.org/equity/otcmarket/biweekly/shrt{d.replace('-', '')}.csv", agent)
            if b:
                save(p, b)
        n += os.path.exists(p)
    print(f"{n} 份短倉報告")


# ---------------------------------------------------------------- 讀取財報

TAGS = {                                               # 同一項數字在不同公司、不同年份有不同名稱，前面的優先；營業額取最大的一個，因為細項必定小過總額
    "rev": "Revenues SalesRevenueNet RevenueFromContractWithCustomerExcludingAssessedTax RevenueFromContractWithCustomerIncludingAssessedTax RevenuesNetOfInterestExpense RegulatedAndUnregulatedOperatingRevenue RealEstateRevenueNet HealthCareOrganizationRevenue SalesRevenueGoodsNet SalesRevenueServicesNet RevenuesExcludingInterestAndDividends SalesRevenueGoodsGross OilAndGasRevenue OilAndCondensateRevenue RevenueMineralSales ElectricUtilityRevenue RevenuesAndOtherIncome",
    "interest": "InterestAndDividendIncomeOperating", "fees": "NoninterestIncome", "ni": "NetIncomeLoss NetIncomeLossAvailableToCommonStockholdersBasic ProfitLoss",
    "eps": "EarningsPerShareDiluted EarningsPerShareBasicAndDiluted EarningsPerShareBasic IncomeLossFromContinuingOperationsPerDilutedShare",
    "shares": "WeightedAverageNumberOfDilutedSharesOutstanding WeightedAverageNumberOfShareOutstandingBasicAndDiluted WeightedAverageNumberOfSharesOutstandingBasic",
    "cfo": "NetCashProvidedByUsedInOperatingActivities NetCashProvidedByUsedInOperatingActivitiesContinuingOperations", "fin": "NetCashProvidedByUsedInFinancingActivities NetCashProvidedByUsedInFinancingActivitiesContinuingOperations",
    "gross": "GrossProfit", "cost": "CostOfRevenue CostOfGoodsAndServicesSold CostOfGoodsSold CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization CostOfGoodsSoldExcludingDepreciationDepletionAndAmortization CostOfServices",
    "tax": "IncomeTaxExpenseBenefit", "assets": "Assets", "equity": "StockholdersEquity StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "stock": "InventoryNet",
    "dividend": "PaymentsOfDividendsCommonStock PaymentsOfDividends PaymentsOfOrdinaryDividends", "buyback": "PaymentsForRepurchaseOfCommonStock PaymentsForRepurchaseOfEquity", "issue": "ProceedsFromIssuanceOfCommonStock ProceedsFromIssuanceOrSaleOfEquity",
    "option": "ProceedsFromStockOptionsExercised ProceedsFromIssuanceOfSharesUnderIncentiveAndShareBasedCompensationPlansIncludingStockOptions ProceedsFromIssuanceOfSharesUnderIncentiveAndShareBasedCompensationPlans",
}
FEATURES = {                                           # 名稱：（組別，買入哪一邊：1 高、-1 低）
    "盈利驚喜": ("盈利", 1), "營業額驚喜": ("盈利", 1), "稅項變化": ("盈利", 1), "業績公布反應": ("盈利", 1), "營業額／市值": ("估值", 1), "經營現金流／市值": ("估值", 1), "股東權益／市值": ("估值", 1),
    "淨派發率": ("派發及融資", 1), "淨對外融資": ("派發及融資", -1), "一年股數變化": ("派發及融資", -1), "一年資產增長": ("質素", -1), "季度資產回報": ("質素", 1), "毛利／總資產": ("質素", 1), "應計項目": ("質素", -1), "存貨變化": ("質素", -1),
}
NAMES = list(FEATURES); KEEP_DAYS, KEEP_EVENT = 150, 80; NY = ZoneInfo("America/New_York"); num = lambda d: date.fromisoformat(d).toordinal()


@functools.lru_cache(4)
def facts(cik, out):
    """一間公司的全部文件：{文件編號: 申報日、各項數字 {(開始, 結束): 數值}}，另加封面股數及公眾持股市值。"""
    j = json.load(gzip.open(f"{out}/facts/{cik}.json.gz")).get("facts", {}); g, docs, seen = j.get("us-gaap", {}), {}, {}
    for key, tags in TAGS.items():
        for rank, tag in enumerate(tags.split()):
            for unit, rows in g.get(tag, {}).get("units", {}).items():
                for r in rows if unit in ("USD", "USD/shares", "shares") else ():
                    if r.get("form", "").startswith(("10-K", "10-Q")) and r.get("val") is not None:
                        e = num(r["end"]); p = num(r["start"]) if "start" in r else e, e; x = float(r["val"]); k = r["accn"], key, p; v = docs.setdefault(r["accn"], dict(filed=num(r["filed"]), v={}))["v"].setdefault(key, {})
                        if p not in v or (x > v[p] if key == "rev" else rank < seen[k]):
                            v[p], seen[k] = x, rank
    d = j.get("dei", {}); one = lambda tag, unit: {r["accn"]: (num(r["end"]), float(r["val"])) for r in d.get(tag, {}).get("units", {}).get(unit, []) if r.get("val")}
    return docs, one("EntityCommonStockSharesOutstanding", "shares"), one("EntityPublicFloat", "USD")


def documents(ids, out):
    """一隻股票的文件，按申報日排列；公司轉過編號的話，按日期接上。"""
    r = []
    for n, (cik, since) in enumerate(ids):
        docs, cover, public = facts(cik, out); a, b = (1 if since < "1000" else num(since)), num(ids[n + 1][1]) if n + 1 < len(ids) else 10 ** 7
        for k, q in docs.items():
            ends = [e for c in ("ni", "cfo", "rev", "eps") for s, e in q["v"].get(c, {}) if e < q["filed"] and e - s > 60]
            if a <= q["filed"] < b and ends:
                r.append(dict(filed=q["filed"], end=max(ends), v=dict(q["v"]), cover=cover.get(k), public=public.get(k)))
    return sorted(r, key=lambda q: (q["filed"], q["end"]))


def latest_shares(q):
    z = [(e - s, x) for (s, e), x in q["v"].get("shares", {}).items() if abs(e - q["end"]) <= 10]; return min(z)[1] if z else np.nan


def units(docs, price):
    """有些文件把單位填錯一千倍或一百萬倍。股數用三種來源核對：財報股數、封面股數、公眾持股市值除以股價。"""
    med = lambda a: float(np.median(a)) if len(a) else np.nan
    for c in ("shares", "assets", "equity", "rev", "ni", "cfo"):
        mid = med([abs(x) for q in docs for x in q["v"].get(c, {}).values() if x]); whole = c in ("rev", "ni", "cfo")
        if c == "shares":
            est = [mid, med([q["cover"][1] for q in docs if q["cover"] and q["cover"][1] > 0]), med([y for y in (q["public"][1] / price(q["public"][0]) for q in docs if q["public"] and q["public"][1] > 0) if np.isfinite(y) and y > 0])]; est = sorted(e for e in est if np.isfinite(e))
            mid = np.nan if not est else est[len(est) // 2] if len(est) != 2 else min(est, key=lambda e: abs(np.log10(e) - 8.5))
        for q in docs if mid > 0 else ():
            v = q["v"].get(c)
            if v:
                top = max(abs(x) for x in v.values()); fixed = {}
                for p, x in v.items():
                    b = top if whole else abs(x); k = np.log10(mid / b) if b else 0; fixed[p] = x * next((10. ** m for m in (3, 6, -3, -6) if abs(k - m) < (1. if c == "shares" else .7)), 1.)
                q["v"][c] = fixed
    return docs


def splits(docs, events):
    """股價每次調整是拆股（股數會變）還是分拆業務（股數不變）：比較前後兩份財報的股數。per 是每份文件之後的拆股倍數。"""
    n = [latest_shares(q) for q in docs]; filed = np.array([q["filed"] for q in docs]); per, join, out = np.ones(len(docs)), [], []
    for d, r in events:
        if r is not None and d[0] in "12":
            if join and join[-1][0] - num(d) <= 10:
                join[-1] = [num(d), join[-1][1] * r]                                             # 相隔十日之內的兩次調整當作一次
            else:
                join.append([num(d), r])
    for d, r in join:
        if abs(np.log(r)) < .03:
            continue
        at = int(np.searchsorted(filed, d)) - 1; c = [(abs(np.log(n[k + 1] / n[k] / r)), k) for k in (at - 1, at, at + 1) if 0 <= k < len(docs) - 1 and n[k] > 0 and n[k + 1] > 0]
        if c:
            e, k = min(c); split = e < abs(np.log(n[k + 1] / n[k])) and e < .25
        else:
            k, split = at, min(abs(np.log(r / u)) for u in (2, 3, 1.5, 4, 5, 10, .1, .5, .25, .125, .2, .05, 7, 20)) < .005
        out.append((d, r, bool(split)))
        if split and k >= 0:
            per[:k + 1] *= r
    return out, per


class Book:
    """去到某份文件為止所有已知數字；同一期間之後有更新就用新數字。"""
    def __init__(self):
        self.k = {}

    def add(self, q, per):
        for c, v in q["v"].items():
            self.k.setdefault(c, {}).update({p: x / per if c == "eps" else x for p, x in v.items()})

    def quarter(self, c, E):
        """單季數字：文件有就直接用，沒有就用「年初至今」相減。"""
        z = self.k.get(c, {}); p = [(abs(e - E), s - e, (s, e)) for s, e in z if abs(e - E) <= 10 and 75 <= e - s + 1 <= 125]
        return z[min(p)[2]] if p else next((x - y for (s, e), x in z.items() if abs(e - E) <= 10 and e - s > 125 for (s2, e2), y in z.items() if abs(s2 - s) <= 6 and 75 <= e - e2 <= 125), np.nan)

    def year(self, c, E):
        """過去一年合計：全年數字；或今年至今＋上年全年−上年同期；再沒有就用一年內最近的全年數字。"""
        z = self.k.get(c, {}); p = [(abs(e - E), s - e, (s, e)) for s, e in z if abs(e - E) <= 10 and 340 <= e - s + 1 <= 390]
        if p:
            return z[min(p)[2]]
        for (s, e), x in sorted(z.items()):
            if abs(e - E) <= 10 and 75 <= e - s + 1 < 340:
                full = [y for (s2, e2), y in z.items() if abs(e2 - s + 1) <= 10 and 340 <= e2 - s2 + 1 <= 390]; part = [y for (s2, e2), y in z.items() if abs(e2 - e + 365) <= 10 and abs(e2 - s2 - e + s) <= 12]
                if full and part:
                    return x + full[0] - part[0]
        old = [(e, y) for (s, e), y in z.items() if 340 <= e - s + 1 <= 390 and E - 380 <= e <= E]; return max(old)[1] if old else np.nan

    def at(self, c, E, tol=12):
        z = [(abs(e - E), x) for (s, e), x in self.k.get(c, {}).items() if s == e and abs(e - E) <= tol]; return min(z)[1] if z else np.nan


def reports(docs, per):
    """每份財報一行：本季、去年同季、過去一年及資產負債表的數字，全部只用該份文件或之前的文件。"""
    b, out, top, cover = Book(), [], 0, []
    for q, f in zip(docs, per):
        b.add(q, f); E, Y = q["end"], q["end"] - 365
        if E < top:                                                                                 # 修訂舊一期的文件：只更新已知數字
            continue
        top = E; r = dict(filed=q["filed"], end=E) | {k: b.quarter(c, E) for k, c in (("eps", "eps"), ("rev", "rev"), ("tax", "tax"), ("ni", "ni"))} | {k + "_old": b.quarter(k, Y) for k in ("eps", "rev", "tax")} | {k + "_year": b.year(k, E) for k in ("ni", "cfo", "rev", "gross", "dividend", "buyback", "issue", "option", "fin")}
        for k, get, e in (("rev", b.quarter, E), ("rev_old", b.quarter, Y), ("rev_year", b.year, E)):                                                                     # 銀行：利息收入＋非利息收入
            if not np.isfinite(r[k]):
                r[k] = get("interest", e) + get("fees", e)
        if not np.isfinite(r["gross_year"]):
            r["gross_year"] = r["rev_year"] - b.year("cost", E)
        r |= dict(assets=b.at("assets", E), assets_quarter=b.at("assets", E - 91, 20), assets_old=b.at("assets", Y), equity=b.at("equity", E), stock=b.at("stock", E), stock_old=b.at("stock", Y)); z = q["v"].get("shares", {}); now, old = np.nan, np.nan
        for (s, e), x in sorted(z.items(), key=lambda u: u[0][1] - u[0][0]):                                                                                          # 同一份文件之內比較，拆股不會影響
            y = [y for (s2, e2), y in z.items() if abs(e2 - e + 365) <= 10 and abs(e2 - s2 - e + s) <= 12]
            if abs(e - E) <= 10 and y and y[0] > 0:
                now, old = x, y[0]; break
        if not now > 0 and q["cover"] and q["cover"][1] > 0:                                          # 沒有加權股數，就用封面股數與一年前的文件比較
            y = [y for e, y in cover if 330 <= E - e <= 400]; now, old = q["cover"][1], y[-1] / f if y else np.nan
        if q["cover"] and q["cover"][1] > 0:
            cover.append((E, q["cover"][1] * f))
        out.append(r | dict(shares=now * f, shares_old=old * f))
    return out


# ---------------------------------------------------------------- 整理成每日資料

def announced(ids, out, days):
    """每次業績公布（8-K 第 2.02 項）之後第一個收市的交易日。"""
    r = set()
    for n, (cik, since) in enumerate(ids):
        until = ids[n + 1][1] if n + 1 < len(ids) else "9999"
        for form, filed, _, when, items in json.load(gzip.open(f"{out}/lists/{cik}.json.gz"))["rows"]:
            if form == "8-K" and "2.02" in (items or "") and max(since, "2009") <= filed < until:
                t = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(NY); d = t.date().toordinal(); k = int(np.searchsorted(days, d)); r.add(k + (k < len(days) and days[k] == d and t.hour >= 16))
    return sorted(k for k in r if k < len(days))


def daily(i, name, ids, out, z, multiple, events):
    """一隻股票的 15 項資料及市值，每日一格。"""
    days = np.array([num(str(d)) for d in z["days"]]); T = len(days); X, size = np.full((len(NAMES), T), np.nan, np.float32), np.full(T, np.nan, np.float32); put = lambda n, a, b, v: X[NAMES.index(n)].__setitem__(slice(a, b), v); hit = [k for k in announced(ids, out, days) if 2 <= k <= z["last"][i]]
    for n, k in enumerate(hit):
        move = z["AC"][k] / z["AC"][k - 2] - 1; g = z["member"][k] & np.isfinite(move); put("業績公布反應", k, min(k + KEEP_EVENT, hit[n + 1] if n + 1 < len(hit) else T), move[i] - move[g].mean())
    docs = documents(ids, out)
    if not docs:
        return X, size, {}
    raw = z["PX"][:, i] * multiple; price = lambda d: raw[min(int(np.searchsorted(days, d)), T - 1)]; docs = units(docs, price); kinds, per = splits(docs, events); rows = reports(docs, per); unit = 1500. if name == "BRK-B" else 1.                       # 巴郡的股數以 A 股計，1 股 A 股等於 1,500 股 B 股
    for d, r, split in kinds:
        if split:
            raw[days < d] /= r                                                                     # 變成「拆股已調整、分拆業務未調整」的股價，配合已調整的股數
    check = [q["public"][1] / (raw[min(int(np.searchsorted(days, q["public"][0])), T - 1)] * latest_shares(q) * f * unit) for q, f in zip(docs, per) if q["public"]]; ratio = float(np.nanmedian(check)) if np.isfinite(check).any() else np.nan
    if .085 < ratio < .115:                                                                        # 除牌前股價有三位小數，令倍數大了十倍
        raw /= 10
    sic = json.load(gzip.open(f"{out}/lists/{ids[-1][0]}.json.gz")).get("sic"); bank = 6000 <= int(sic or 0) < 7000; past = dict(eps=[], rev=[])
    for n, r in enumerate(rows):
        a = int(np.searchsorted(days, r["filed"])); b = min(int(np.searchsorted(days, rows[n + 1]["filed"])) if n + 1 < len(rows) else T, a + KEEP_DAYS); E, A = r["end"], r["assets"] if r["assets"] > 0 else np.nan; over = lambda x, y: x / y if y > 0 else np.nan
        for c, label in (("eps", "盈利驚喜"), ("rev", "營業額驚喜")):
            change, old = r[c] - r[c + "_old"], [y for e, y in past[c] if 60 < E - e < 800][-8:]
            if np.isfinite(change):
                if len(old) >= 6 and np.std(old, ddof=1) > 0:
                    put(label, a, b, change / np.std(old, ddof=1))
                if not past[c] or E - past[c][-1][0] > 60:
                    past[c].append((E, change))
        put("稅項變化", a, b, (r["tax"] - r["tax_old"]) / A); put("季度資產回報", a, b, over(r["ni"], r["assets_quarter"])); put("一年資產增長", a, b, over(A, r["assets_old"]) - 1); put("一年股數變化", a, b, over(r["shares"], r["shares_old"]) - 1)
        if not bank:
            put("淨對外融資", a, b, r["fin_year"] / A); put("毛利／總資產", a, b, r["gross_year"] / A); put("應計項目", a, b, over(r["ni_year"] - r["cfo_year"], abs(r["ni_year"]))); put("存貨變化", a, b, (r["stock"] - r["stock_old"]) / A)
        if not r["shares"] > 0:                                                                    # 有多類股份的公司沒有合計股數，用年報的公眾持股市值代替
            old = [q["public"] for q in docs if q["public"] and q["filed"] <= r["filed"] and r["filed"] - q["public"][0] < 900 and q["public"][1] > 0]
            if old:
                k = int(np.searchsorted(days, old[-1][0])); r["shares"] = old[-1][1] / raw[k] / unit if k <= z["last"][i] and raw[k] > 0 else np.nan
        if r["shares"] > 0 and b > a:
            cap = raw[a:b] * r["shares"] * unit; cap = size[a:b] = np.where(cap > 1e6, cap, np.nan); flow = [r[k + "_year"] for k in ("dividend", "buyback", "issue", "option")]; pay = np.nansum(flow[:2]) - np.nansum(flow[2:]) if np.isfinite(flow + [r["fin_year"]]).any() else np.nan
            put("營業額／市值", a, b, r["rev_year"] / cap); put("股東權益／市值", a, b, r["equity"] / cap); put("淨派發率", a, b, pay / cap)
            if not bank:
                put("經營現金流／市值", a, b, r["cfo_year"] / cap)
    return X, size, dict(bank=bank, reports=len(rows), splits=[(date.fromordinal(d).isoformat(), round(r, 4), s) for d, r, s in kinds], ratio=ratio)


def _part(job):
    warnings.simplefilter("ignore"); data, out, names = job; f = np.load(f"{data}/base.npz"); z = {k: f[k] for k in ("days", "names", "PX", "AC", "member", "last")}; z["PX"], z["AC"] = z["PX"].astype(float), z["AC"].astype(float); pos = {str(n): i for i, n in enumerate(z["names"])}; M, events, ids = np.load(f"{out}/multiple.npy", mmap_mode="r"), json.load(open(f"{out}/events.json")), companies()
    return [(pos[n], n, *daily(pos[n], n, ids[n], out, z, M[:, pos[n]], events[n])) for n in names]


def build(data, out, workers=3):
    names = list(companies()); f = np.load(f"{data}/base.npz"); first = int(np.searchsorted(f["days"], START)); X = np.full((len(NAMES), len(f["days"]) - first, len(f["names"])), np.nan, np.float32); V, info = np.full(X.shape[1:], np.nan, np.float32), {}
    with ProcessPoolExecutor(workers) as pool:
        for part in pool.map(_part, [(data, out, names[k::workers]) for k in range(workers)]):
            for i, n, x, v, r in part:
                X[:, :, i] = x[:, first:]; V[:, i] = v[first:]; info[n] = r
    np.save(f"{out}/filings.npy", X); np.save(f"{out}/value.npy", V); json.dump(info, open(f"{out}/filings_info.json", "w"), ensure_ascii=False); return X, info


# ---------------------------------------------------------------- 沽空量

RENAMED = """META=2022-06-08:FB ELV=2014-12-02:WLP,2022-06-27:ANTM BKR=2017-07-03:BHI,2019-10-17:BHGE SKYD=2019-12-04:CBS,2022-02-16:VIAC,2025-08-06:PARA,2026-10-01:PSKY GEN=2019-11-04:SYMC,2022-11-07:NLOK GL=2019-08-08:TMK DOC=2019-11-04:HCP,2024-03-01:PEAK TFC=2019-12-06:BBT
J=2019-12-09:JEC RTX=2020-04-02:UTX HWM=2016-10-31:AA,2020-03-31:ARNC TT=2020-02-28:IR IR=2020-02-28:GDI VTRS=2020-11-16:MYL LUMN=2020-09-17:CTL BBWI=2013-11-29:LTD,2021-08-02:LB CTRA=2021-10-01:COG DINO=2022-03-14:HFC RVTY=2023-05-15:PKI BALL=2022-05-09:BLL WTW=2022-01-07:WLTW
EG=2023-07-07:RE COR=2023-08-29:ABC FBIN=2022-12-14:FBHS CPAY=2024-03-22:FLT DAY=2024-01-31:CDAY BFH=2022-04-01:ADS GAP=2024-08-21:GPS LHX=2019-06-28:HRS CPRI=2018-12-31:KORS DD=2019-05-31:DWDP WBD=2022-04-08:DISCA BRK-B=2013-12-12:BRK.B,2099:BRK/B BF-B=2013-12-12:BF.B,2099:BF/B
LIN=2018-10-30:PX MRSH=2026-01-13:MMC FISV=2023-06-06:FISV,2025-11-10:FI BNY=2026-06-30:BK ECHO=2026-07-31:SATS VMRK=2026-09-30:EQR CHK=2024-10-01:CHK,2099:EXE
AABA=2017-06-16:YHOO ANDV-201809=2017-07-31:TSO AON=2009-11-30:AOC ATGE=2017-05-23:DV BEAM-201404=2011-10-03:FO BTUUQ-201704=2016-04-12:BTU CBRE=2018-03-19:CBG DXC=2017-03-31:CSC EA=2011-12-19:ERTS EKDKQ-201309=2012-01-18:EK FOXA-201903=2013-06-28:NWSA GHC=2013-11-27:WPO
GOOGL=2014-04-02:GOOG HSH-201408=2012-06-28:SLE KDP=2018-07-09:DPS MDLZ=2012-10-01:KFT MSI=2011-01-03:MOT NEE=2010-06-22:FPL RSHCQ-201510=2015-02-02:RSH SPGI=2013-05-13:MHP,2016-04-27:MHFI SUNEQ-201712=2013-05-30:WFR TGNA=2015-06-26:GCI TMUS=2013-04-30:PCS TPR=2017-10-30:COH
VIAB=2011-11-30:VIA.B VIAV=2015-08-03:JDSU WBA=2014-12-30:WAG WELL=2018-02-27:HCN WFM-201708=2011-05-05:WFMI WM=2009-08-04:WMI WYND=2018-05-31:WYN ZBH=2015-06-26:ZMH BKNG=2018-02-26:PCLN LDOS=2013-09-27:SAI APTV=2017-12-04:DLPH ES=2015-02-18:NU JEF=2018-05-23:LUK
UAA=2016-12-06:UA UA=2016-12-06:UA/C JCI=2016-09-02:TYC JOY-201704=2011-12-05:JOYG AGN=2013-01-23:WPI,2015-06-12:ACT IQV=2017-11-14:Q CB=2016-01-14:ACE ETFC=2010-06-01:ETFC,2010-06-29:ETFCD ANRZQ-201607=2015-07-16:ANR"""      # 股價數據用最新代號，官方檔案用當時的代號：「至某日:舊代號」。改名日期由每日成交量核對
LOOSE = {"LIN", "MRSH", "FISV", "BNY", "ECHO", "VMRK", "SKYD"}                                        # 改名日期不肯定：當日找不到就試其他代號


def symbols(name, day, table={k: [tuple(x.split(":")) for x in v.split(",")] for k, v in (r.split("=") for r in RENAMED.split())}):
    """當日應該用的代號。有明確改名日期的只用當時的代號，因為新代號可能曾屬於另一間公司。"""
    old, new = table.get(name, []), name.split("-")[0]; return ([s for d, s in old if day <= d][:1] or [new]) + ([new] + [s for _, s in old] if name in LOOSE else [])


def _short_day(job):
    path, day, names = job; v = {}
    for line in gzip.open(path, "rt"):
        q = line.rstrip().split("|")                                                                  # 日期、代號、沽空量、（2011 年起多一欄）、總成交量、市場
        if len(q) >= 5 and q[0].isdigit():
            x = v.get(q[1], (0., 0.)); v[q[1]] = x[0] + float(q[2]), x[1] + float(q[-2])
    r = np.full((2, len(names)), np.nan, np.float32)
    for i, n in enumerate(names) if len(v) > 1000 else ():
        s = next((s for s in symbols(n, day) if s in v), None)
        if s:
            r[:, i] = v[s]
    return r


def short_table(data, out, workers=3):
    """每日每隻股票的沽空成交量及總成交量（只包括場外成交）。"""
    f = np.load(f"{data}/base.npz"); days, names, member = [str(d) for d in f["days"]], [str(n) for n in f["names"]], f["member"]; first = days.index(SHORT_START); used = set(np.flatnonzero(member[first:].any(0))); names = [n if i in used else "" for i, n in enumerate(names)]; A = np.full((2, len(days), len(names)), np.nan, np.float32)
    with ProcessPoolExecutor(workers) as pool:
        for k, r in zip(range(first, len(days)), pool.map(_short_day, [(f"{out}/short/{d}.txt.gz", d, names) for d in days[first:]], chunksize=50)):
            A[:, k] = r
    np.save(f"{out}/short.npy", A); return A


DELAY = 10                                             # 官方在結算日之後約 7 至 8 個交易日公布，保守地由第 10 個交易日才使用


def interest_table(data, out):
    """每日已公布的短倉：佔公司股數的比例、相當於多少日成交量。全部在結算日計算，所以不受之後拆股影響。"""
    f = np.load(f"{data}/base.npz"); days, names = [str(d) for d in f["days"]], [str(n) for n in f["names"]]; at, first = {d: k for k, d in enumerate(days)}, days.index(next(d for d in days if d >= START)); raw = f["PX"].astype(float) * np.load(f"{out}/multiple.npy"); traded, V = f["DV"] / raw, np.load(f"{out}/value.npy"); A = np.full((2, len(days), len(names)), np.nan, np.float32); S = sorted(x[:10] for x in os.listdir(f"{out}/interest"))
    for n, d in enumerate(S):
        v, k = {}, at[d]
        for line in gzip.open(f"{out}/interest/{d}.txt.gz", "rt", encoding="utf-8", errors="replace"):
            q = line.replace('"', "").rstrip("\n").split("|")                                           # 較新的檔案每欄加上引號
            if len(q) >= 14 and q[5].isdigit():
                v[q[1]] = float(q[5])
        short = np.array([next((v[s] for s in (re.sub("[./-]", "", x) for x in symbols(x, d)) if s in v), np.nan) for x in names]); a, b = k + DELAY, at[S[n + 1]] + DELAY if n + 1 < len(S) else k + DELAY + 25
        A[0, a:b], A[1, a:b] = short * raw[k] / V[k - first], short / np.nanmean(traded[k - 19:k + 1], 0)
    np.save(f"{out}/interest.npy", A); return A


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["fetch", "shorts", "interest", "build"]); ap.add_argument("--data"); ap.add_argument("--out", required=True); ap.add_argument("--agent"); a = ap.parse_args()
    if a.stage == "fetch":
        fetch(a.out, a.agent)
    elif a.stage == "shorts":
        shorts(a.data, a.out, a.agent)
    elif a.stage == "interest":
        interest(a.data, a.out, a.agent)
    else:
        X, info = build(a.data, a.out); short_table(a.data, a.out); interest_table(a.data, a.out); r = np.array([v["ratio"] for v in info.values() if np.isfinite(v.get("ratio", np.nan))]); print(f"{sum(bool(v) for v in info.values())} 隻股票有財報；公眾持股市值 ÷ 計算市值：中位數 {np.median(r):.3f}，八成在 {np.quantile(r, .1):.2f} 至 {np.quantile(r, .9):.2f}")
