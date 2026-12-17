"""抓任意網址的內容（讀網頁、RSS 用），只用標準函式庫。

安全限制（由程式檢查）：
- 只能用 http / https，只能 GET。
- 不能連本機和內網位址（127.0.0.1、192.168.x.x 等），轉址也每一步都檢查。
  這台電腦上有模型伺服器和控制頁，不讓代理人透過網址碰到它們。
- 最多讀 2 MB。
"""

import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

from ..shared.http import SSL_CONTEXT, USER_AGENT, FetchError

MAX_BYTES = 2 * 1024 * 1024


def _ascii(url: str) -> str:
    """網址裡的中文要先轉成 %XX（網域轉成 punycode），才能送出請求。"""
    parts = urllib.parse.urlsplit(url.strip())
    host = parts.hostname or ""
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    netloc = host + (f":{parts.port}" if parts.port else "")
    safe = "/:@!$&'()*+,;=%~-._"
    return urllib.parse.urlunsplit((parts.scheme, netloc, urllib.parse.quote(parts.path, safe=safe),
                                    urllib.parse.quote(parts.query, safe=safe + "?"), ""))


def check_url(url: str) -> str:
    url = _ascii(url)
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError(f"網址要以 http:// 或 https:// 開頭：{url}")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except socket.gaierror:
        raise FetchError(f"找不到這個網站：{parts.hostname}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise FetchError(f"不能讀本機或內網的網址：{parts.hostname}")
    return url


class _CheckRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_CheckRedirect(), urllib.request.HTTPSHandler(context=SSL_CONTEXT))


def fetch(url: str, timeout: int = 15) -> tuple[str, str, str]:
    """回傳 (最後的網址, Content-Type, 文字內容)。"""
    url = check_url(url)
    host = urllib.parse.urlparse(url).hostname
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.5"})
    try:
        with _opener.open(req, timeout=timeout) as resp:
            raw = resp.read(MAX_BYTES + 1)
            ctype = resp.headers.get("Content-Type", "")
            final = resp.geturl()
    except urllib.error.HTTPError as e:
        raise FetchError(f"{host} 回應 HTTP {e.code}" + ("（找不到這個網頁）" if e.code == 404 else ""))
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise FetchError(f"連不上 {host}（{getattr(e, 'reason', e)}）")
    raw = raw[:MAX_BYTES]
    return final, ctype, _decode(raw, ctype)


def _decode(raw: bytes, ctype: str) -> str:
    m = re.search(r"charset=([\w-]+)", ctype, re.I) or re.search(rb'charset=["\']?([\w-]+)', raw[:3000], re.I)
    names = [m.group(1).decode() if isinstance(m.group(1), bytes) else m.group(1)] if m else []
    for name in names + ["utf-8", "big5", "gb18030"]:
        try:
            return raw.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")
