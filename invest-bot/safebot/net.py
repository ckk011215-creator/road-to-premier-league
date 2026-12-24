"""極簡 HTTP，只用標準程式庫。查詢（GET）會自動重試；落單（POST）絕不自動重試，避免重複落單。"""
import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request


class NetError(Exception):
    """連線失敗、超時或伺服器錯誤：結果未知。"""


class HttpError(NetError):
    def __init__(self, status, text):
        super().__init__(f"HTTP {status}：{text[:200]}")
        self.status, self.text = status, text


def call(method, url, params=None, body=None, headers=None, timeout=20, tries=3, pause=2.0):
    if not url.startswith(("https://", "http://127.0.0.1:")):
        raise NetError("只容許加密連線（https）")
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = None if body is None else json.dumps(body).encode()
    head = {"User-Agent": "Mozilla/5.0", "Accept": "application/json", **({"Content-Type": "application/json"} if data else {}), **(headers or {})}
    tries = tries if method == "GET" else 1
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, head, method=method), timeout=timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as e:
            err = HttpError(e.code, e.read().decode("utf-8", "replace"))
            if i + 1 == tries or not (e.code == 429 or e.code >= 500):
                raise err from None
        except (OSError, ValueError, http.client.HTTPException) as e:
            if i + 1 == tries:
                raise NetError(f"{type(e).__name__}：{e}") from None
        time.sleep(pause * 2 ** i)
