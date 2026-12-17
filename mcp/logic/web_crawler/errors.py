"""共用的例外類別。
（複製自 F:\\python_project\\web crawler，2026-12-17；改成給代理人用，拿掉視窗、插件註冊表、打包成 exe 的部分）
"""

from __future__ import annotations


class FetchError(Exception):
    """抓取網頁失敗，訊息會直接顯示給使用者。

    fatal=True 代表「環境問題」（例如沒安裝 Playwright、瀏覽器無法啟動），
    這種錯誤重試也不會好，呼叫端可據此停用該抓取器。
    """

    def __init__(self, message: str, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal
