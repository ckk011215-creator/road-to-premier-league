"""用美國證監會的公開財報選股。規則見 WIN_RATE.md「公司財報測試」。

用法：python win_filings.py fetch --data win_data 的輸出 --out 資料夾 --agent "程式名稱及聯絡方法"      從 data.sec.gov 下載，約 1GB
      python win_filings.py shorts --data 同上 --out 同上 --agent 同上                                     從 cdn.finra.org 下載每日沽空量，約 0.2GB
      python win_filings.py build --data 同上 --out 同上                                                  整理成每日可用的資料
      python win_filings.py test  --data 同上 --out 同上                                                  測試並寫入結果檔
證監會要求自動程式在名稱寫明聯絡方法，並限制每秒最多 10 次請求；這裏每秒最多 5 次。
"""
import argparse, gzip, json, os, re, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); SITE = "https://data.sec.gov"; START = "2009-06-01"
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
            if e.code == 404:
                return None
            if e.code in (403, 429):
                raise SystemExit(f"證監會網站拒絕請求（{e.code}），停止下載")
            time.sleep(2 ** n)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(2 ** n)
    raise SystemExit(f"下載失敗：{url}")


def save(path, b):
    with gzip.open(path + ".part", "wb", 5) as f:
        f.write(b)
    os.replace(path + ".part", path)


def frames(out, agent, last):
    """每季有申報總資產的公司名單，用來對照已除牌公司的編號。"""
    os.makedirs(f"{out}/frames", exist_ok=True)
    for y in range(2009, last + 1):
        for q in range(1, 5):
            p = f"{out}/frames/{y}Q{q}.json.gz"
            if not os.path.exists(p):
                b = get(f"{SITE}/api/xbrl/frames/us-gaap/Assets/USD/CY{y}Q{q}I.json", agent)
                if b:
                    save(p, b)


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
    """每日沽空成交量，由 2018 年 8 月起，每個交易日一個檔案。"""
    os.makedirs(f"{out}/short", exist_ok=True); days = [str(d) for d in np.load(f"{path}/base.npz")["days"] if d >= "2018-08-01"]
    def one(d):
        p = f"{out}/short/{d}.txt.gz"
        if not os.path.exists(p):
            b = get(f"https://cdn.finra.org/equity/regsho/daily/CNMSshvol{d.replace('-', '')}.txt", agent); save(p, b or b"")
    with ThreadPoolExecutor(workers) as pool:
        for n, _ in enumerate(pool.map(one, days), 1):
            if n % 200 == 0 or n == len(days):
                print(f"{n}/{len(days)} 日", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("stage"); ap.add_argument("--data"); ap.add_argument("--out", required=True); ap.add_argument("--agent"); a = ap.parse_args()
    if a.stage == "frames":
        frames(a.out, a.agent, 2026)
    if a.stage == "fetch":
        fetch(a.out, a.agent)
    if a.stage == "shorts":
        shorts(a.data, a.out, a.agent)
