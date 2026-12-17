"""連網抓 JSON，只用標準函式庫。

憑證：優先用 certifi 的根憑證清單（有裝的話）。Windows 內建的憑證庫裡有過期的中繼憑證，
Python 3.13 會因此擋掉 CoinGecko、證交所等網站；改用 certifi 後驗證規則完全不變（照樣嚴格檢查）。
"""

import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


SSL_CONTEXT = _ssl_context()


class FetchError(Exception):
    """抓資料失敗。訊息是給人看的中文，工具會直接回給模型。"""


def get_json(url: str, params: dict | None = None, timeout: int = 15, retries: int = 1):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    host = urllib.parse.urlparse(url).netloc
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    reason = ""
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise FetchError(f"{host} 找不到這筆資料（HTTP 404），代碼可能打錯")
            reason = f"HTTP {e.code}"
            if e.code < 500 and e.code != 429:      # 4xx（除了太頻繁）重試也沒用
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            reason = str(getattr(e, "reason", e))
        except ValueError:
            reason = "回傳的不是 JSON"
            break
        if attempt < retries:
            time.sleep(1.5)
    raise FetchError(f"連不上 {host}（{reason}）")
