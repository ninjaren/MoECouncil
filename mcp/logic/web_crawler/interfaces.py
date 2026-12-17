"""抓取器（Fetcher）與擷取器（Extractor）的介面，以及爬蟲交給抓取器的規則包（FetchPolicy）。
（複製自 F:\\python_project\\web crawler，2026-12-17；改成給代理人用，拿掉視窗、插件註冊表、打包成 exe 的部分）
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol, runtime_checkable

from .models import FetchResult, PageContent


@dataclass
class FetchPolicy:
    """爬蟲交給抓取器的「規則包」。

    抓取器只負責把網頁拿回來，所有安全與禮貌規則（SSRF 檢查、同網站限制、
    robots.txt、請求間隔）都由爬蟲服務透過這些回呼統一執行，
    這樣每個抓取器實作都不必（也不能）自己決定要不要遵守。
    """

    # 每次要導覽到某網址前呼叫（含重新導向的每一跳）；不允許時丟出 FetchError
    check_navigation: Callable[[str], None]
    # 實際送出請求前呼叫，會依設定等待請求間隔；使用者按停止時丟出 FetchError
    wait_turn: Callable[[str], None]
    # 子資源（腳本、XHR 等）是否可請求；用於瀏覽器類抓取器攔截內網請求
    is_safe: Callable[[str], bool]
    timeout: float  # 逾時秒數
    max_bytes: int  # 單頁大小上限
    user_agent: str  # 對外表明身分的 User-Agent，讓網站管理者知道是誰在爬


@runtime_checkable
class Fetcher(Protocol):
    """抓取器：給網址，回傳網頁原始碼。失敗時丟出 FetchError。"""

    def fetch(self, url: str, policy: FetchPolicy) -> FetchResult: ...

    def close(self) -> None:
        """釋放資源（連線、瀏覽器等）。爬取結束時會呼叫。"""
        ...


@runtime_checkable
class Extractor(Protocol):
    """擷取器：把網頁原始碼轉成標題、純文字與連結。"""

    def extract(self, content: bytes | str, url: str) -> PageContent: ...
