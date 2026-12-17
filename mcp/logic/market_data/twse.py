"""台灣證交所 OpenAPI（不用金鑰）。只有上市股票；資料是前一個交易日收盤後的整理，比 Yahoo 晚一天。"""

from ..shared.cache import ttl_cache
from ..shared.http import FetchError, get_json

BASE = "https://openapi.twse.com.tw/v1/exchangeReport/"


def roc_to_ad(roc: str) -> str:
    """民國年日期轉西元：1151215 → 2026-12-15。"""
    try:
        return f"{int(roc[:3]) + 1911}-{roc[3:5]}-{roc[5:7]}"
    except (ValueError, TypeError):
        return roc or ""


@ttl_cache(600)
def day_all() -> dict:
    """全部上市股票（含 ETF）的日成交資料，以代碼為 key。"""
    return {row["Code"]: row for row in get_json(BASE + "STOCK_DAY_ALL", timeout=25)}


@ttl_cache(600)
def valuation_all() -> dict:
    """全部上市股票的本益比、殖利率、股價淨值比（ETF 沒有）。"""
    return {row["Code"]: row for row in get_json(BASE + "BWIBBU_ALL", timeout=25)}


@ttl_cache(600)
def index_rows() -> list:
    return get_json(BASE + "MI_INDEX", timeout=25)


def chinese_name(code: str) -> str:
    """查中文名稱；查不到或連不上就回空字串（只是讓報價好讀，不影響結果）。"""
    try:
        return day_all().get(code, {}).get("Name", "")
    except FetchError:
        return ""
