"""Yahoo Finance 圖表 API（非官方、不用金鑰）。台股、美股、指數都能查；盤中報價可能延遲。"""

import urllib.parse
from datetime import date, datetime, timedelta, timezone

from ..shared.cache import ttl_cache
from ..shared.http import FetchError, get_json

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"


@ttl_cache(300)
def chart(symbol: str, range_: str = "5d", interval: str = "1d"):
    """回傳 (meta, rows)。rows = [(date, open, high, low, close, volume), ...]，已去掉沒有收盤價的日子。"""
    data = get_json(URL.format(symbol=urllib.parse.quote(symbol)), {"range": range_, "interval": interval})
    result = (data.get("chart") or {}).get("result")
    if not result:
        raise FetchError(f"Yahoo 找不到 {symbol}")
    r = result[0]
    meta = r.get("meta", {})
    tz = timezone(timedelta(seconds=meta.get("gmtoffset", 0)))
    quote = (r.get("indicators", {}).get("quote") or [{}])[0]
    cols = {k: quote.get(k) or [] for k in ("open", "high", "low", "close", "volume")}
    at = lambda k, i: cols[k][i] if i < len(cols[k]) else None
    rows = []
    for i, ts in enumerate(r.get("timestamp") or []):
        if at("close", i) is None:
            continue
        rows.append((datetime.fromtimestamp(ts, tz).date(), at("open", i), at("high", i), at("low", i),
                     at("close", i), at("volume", i)))
    return meta, rows


def market_time(meta: dict) -> datetime | None:
    ts = meta.get("regularMarketTime")
    if not ts:
        return None
    return datetime.fromtimestamp(ts, timezone(timedelta(seconds=meta.get("gmtoffset", 0))))


def previous_close(meta: dict, rows: list) -> tuple[float | None, date | None]:
    """前一個交易日的收盤價。chartPreviousClose 是整段區間之前的價格，不能直接用。"""
    when = market_time(meta)
    earlier = [r for r in rows if when is None or r[0] < when.date()]
    if earlier:
        return earlier[-1][4], earlier[-1][0]
    return None, None
