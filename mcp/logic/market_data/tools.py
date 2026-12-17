"""市場資料工具（6 個，全部唯讀）。代理人團隊直接 import，之後的 MCP server 也包這一份。

每個工具回傳一段給模型讀的中文文字，裡面一定寫資料日期和來源。
"""

import math
from datetime import date
import re

from ..shared.http import FetchError
from . import coingecko, exchange_rate, twse, yahoo

YAHOO_NOTE = "來源：Yahoo Finance（非官方；盤中報價可能延遲約 20 分鐘）"


def _symbols(text: str, limit: int = 10) -> list[str]:
    items = [s.strip().upper() for s in re.split(r"[,，、\s]+", text or "") if s.strip()]
    if not items:
        raise ValueError("請給至少一個代碼")
    if len(items) > limit:
        raise ValueError(f"一次最多 {limit} 個")
    return items


def _is_tw(code: str) -> bool:
    """台股代碼：4～6 位數字，後面可以接一個英文字母（槓桿、反向 ETF，例如 00631L、00632R）。
    2026-12-17 開會實測發現：原本只認純數字，00631L 被當成美股代碼去查，查不到。"""
    return re.fullmatch(r"\d{4,6}[A-Z]?", code) is not None


def _tw_chart(code: str, range_: str, interval: str = "1d"):
    """台股代碼（例如 2330、0050、00878、00631L）：先當上市（.TW）查，查不到再當上櫃（.TWO）。"""
    if not _is_tw(code):
        return yahoo.chart(code, range_, interval)
    try:
        return yahoo.chart(f"{code}.TW", range_, interval)
    except FetchError:
        return yahoo.chart(f"{code}.TWO", range_, interval)


def _arrow(x: float) -> str:
    return "▲" if x > 0 else "▼" if x < 0 else "－"


def _previous_close(code: str, meta: dict, rows: list):
    """前一個交易日的收盤價：先用 Yahoo；台股再跟證交所比對，證交所比較新就用證交所。
    Yahoo 的日線偶爾會漏一天（2026-12-17 發現 0050 缺了 12/16，漲跌就變成跟 12/15 比）。"""
    prev, prev_day = yahoo.previous_close(meta, rows)
    when = yahoo.market_time(meta)
    if not _is_tw(code) or when is None:
        return prev, prev_day
    try:
        row = twse.day_all().get(code)
        day = date.fromisoformat(twse.roc_to_ad(row["Date"])) if row else None
        close = float(row["ClosingPrice"].replace(",", "")) if row else None
    except (FetchError, KeyError, ValueError):
        return prev, prev_day
    if day and close and day < when.date() and (prev_day is None or day > prev_day):
        return close, day
    return prev, prev_day


# ── 核對：同一個數字找第二個來源對一次（2026-12-18 加）───────
# 工具自己對，不靠 Nora 記得去對；對不上就在回覆裡標「⚠」，讓她一定看得到
def _compare(label: str, mine: float, other: float, other_text: str, tol: float, prefer: str = "") -> str:
    gap = abs(mine - other) / other if other else 0
    if gap <= tol:
        return f"核對：{label} {other_text}，一致"
    return f"⚠ 核對對不上：{label} {other_text}，相差 {gap:.2%}" + (f"，{prefer}" if prefer else "")


def _stock_check(code: str, meta: dict, rows: list) -> str:
    """台灣上市股票拿證交所的收盤價對 Yahoo。證交所只有收盤後的資料，所以對的是同一天的收盤價。"""
    if not _is_tw(code):
        return "核對：美股只有 Yahoo 一個來源"
    try:
        row = twse.day_all().get(code)
        if not row:
            return "核對：上櫃股票只有 Yahoo 一個來源"
        day = date.fromisoformat(twse.roc_to_ad(row["Date"]))
        close = float(row["ClosingPrice"].replace(",", ""))
    except FetchError:
        return "核對：證交所連不上，這次沒核對"
    except (KeyError, ValueError):
        return "核對：證交所這支沒有收盤價，這次沒核對"
    when = yahoo.market_time(meta)
    y_prev, y_prev_day = yahoo.previous_close(meta, rows)     # Yahoo 自己的，不是和證交所合併過的
    if when and day == when.date():
        mine = meta.get("regularMarketPrice")
    elif day == y_prev_day:
        mine = y_prev
    elif when and y_prev_day and y_prev_day < day < when.date():
        return f"核對：Yahoo 缺 {day:%m/%d} 的資料，前一日收盤改用證交所的 {close:,.2f}"
    else:
        return f"核對：證交所最新資料是 {day:%m/%d}，和這次報價對不到同一天"
    if mine is None:
        return "核對：Yahoo 沒有報價，這次沒核對"
    return _compare(f"證交所 {day:%m/%d} 收盤", mine, close, f"{close:,.2f}", 0.0005, "以證交所為準")


def _yahoo_check(symbol: str, label: str, mine: float, tol: float) -> str:
    """加密貨幣、匯率：拿 Yahoo 的同一個價格對一次。兩邊更新時間不同，所以允許一點差距。"""
    try:
        other = yahoo.chart(symbol, "5d")[0].get("regularMarketPrice")
    except FetchError:
        return "核對：Yahoo 查不到，這次沒核對"
    if not other:
        return "核對：Yahoo 沒有報價，這次沒核對"
    return _compare(label, mine, other, f"{other:,.6g}", tol)


# ── 1. 股票報價 ─────────────────────────────────────
def get_stock_quote(symbols: str) -> str:
    lines = []
    for code in _symbols(symbols):
        try:
            meta, rows = _tw_chart(code, "5d")
        except FetchError as e:
            lines.append(f"{code}：查不到（{e}）")
            continue
        price = meta.get("regularMarketPrice")
        prev, prev_day = _previous_close(code, meta, rows)
        when = yahoo.market_time(meta)
        name = twse.chinese_name(code) or meta.get("longName") or meta.get("shortName") or code
        kind = {"ETF": "ETF", "EQUITY": "股票", "INDEX": "指數"}.get(meta.get("instrumentType", ""), "")
        head = f"{name}（{meta.get('symbol', code)}{'，' + kind if kind else ''}）"
        if price is None:
            lines.append(f"{head}：沒有報價資料")
            continue
        text = f"{head}：{price:,.2f} {meta.get('currency', '')}"
        if prev:
            change = price - prev
            text += f"，{_arrow(change)}{abs(change):,.2f}（{change / prev * 100:+.2f}%，比 {prev_day:%m/%d} 收盤 {prev:,.2f}）"
        if when:
            text += f"｜報價時間 {when:%Y-%m-%d %H:%M}（當地時間）"
        hi, lo = meta.get("regularMarketDayHigh"), meta.get("regularMarketDayLow")
        if hi and lo:
            text += f"｜當日高 {hi:,.2f} 低 {lo:,.2f}"
        vol = meta.get("regularMarketVolume")
        if vol:
            text += f"｜成交量 {vol // 1000:,} 張" if meta.get("currency") == "TWD" else f"｜成交量 {vol:,}"
        text += _valuation_suffix(code)
        text += "｜" + _stock_check(code, meta, rows)
        lines.append(text)
    return "\n".join(lines) + f"\n{YAHOO_NOTE}"


def _valuation_suffix(code: str) -> str:
    """上市股票順便附上本益比、殖利率（證交所前一個交易日的資料）；其他的回空字串。"""
    if not _is_tw(code):
        return ""
    try:
        row = twse.valuation_all().get(code)
    except FetchError:
        return ""
    if not row:
        return ""
    return (f"｜本益比 {row.get('PEratio') or '—'}、殖利率 {row.get('DividendYield') or '—'}%、"
            f"股價淨值比 {row.get('PBratio') or '—'}（證交所 {twse.roc_to_ad(row.get('Date', ''))}）")


# ── 2. 歷史價格 ─────────────────────────────────────
PERIODS = {"1mo": "1 個月", "3mo": "3 個月", "6mo": "6 個月", "1y": "1 年", "2y": "2 年", "3y": "3 年",
           "5y": "5 年", "10y": "10 年"}   # 3y、10y 是 2026-12-18 加的：Nora 要查 3 年，原本被悄悄換成 6 個月


def history_stats(rows: list, per_year: int = 252) -> dict:
    """從 (date, o, h, l, close, v) 算出區間統計。獨立出來方便測試。"""
    closes = [r[4] for r in rows]
    hi_i = max(range(len(closes)), key=closes.__getitem__)
    lo_i = min(range(len(closes)), key=closes.__getitem__)
    returns = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a and b]
    vol = (sum((x - sum(returns) / len(returns)) ** 2 for x in returns) / (len(returns) - 1)) ** 0.5 \
        * math.sqrt(per_year) if len(returns) > 2 else None
    peak, drawdown = closes[0], 0.0
    for c in closes:
        peak = max(peak, c)
        drawdown = min(drawdown, c / peak - 1)
    ma = lambda n: sum(closes[-n:]) / n if len(closes) >= n else None
    return {"start": rows[0], "end": rows[-1], "change": closes[-1] / closes[0] - 1,
            "high": rows[hi_i], "low": rows[lo_i], "from_high": closes[-1] / closes[hi_i] - 1,
            "volatility": vol, "max_drawdown": drawdown, "ma20": ma(20), "ma60": ma(60),
            # 2026-12-18 加：這兩個數字 Nora、Vera 自己列算式時都算錯過（年化、回本），改由工具算好
            "recover": 1 / (1 + drawdown) - 1 if drawdown > -1 else None,
            "cagr": (closes[-1] / closes[0]) ** (365.25 / days) - 1
                    if (days := (rows[-1][0] - rows[0][0]).days) >= 700 and closes[0] else None}   # 1 年的年化就等於區間漲跌，不重複寫


def get_price_history(symbol: str, period: str = "6mo") -> str:
    note = "" if period in PERIODS else f"（不支援「{period}」，改查 6 個月；可用：{'、'.join(PERIODS)}）"
    period = period if period in PERIODS else "6mo"
    interval = "1wk" if period in ("5y", "10y") else "1d"
    code = symbol.strip().upper()
    meta, rows = _tw_chart(code, period, interval)
    when, price = yahoo.market_time(meta), meta.get("regularMarketPrice")
    if interval == "1d" and rows and when and price and when.date() > rows[-1][0]:
        rows.append((when.date(), None, None, None, price, None))   # 今天的 K 棒還沒收，補上最新價
    if len(rows) < 2:
        return f"{code}：這段期間的資料不夠"
    s = history_stats(rows, 52 if interval == "1wk" else 252)
    name = twse.chinese_name(code) or meta.get("longName") or code
    f2 = lambda r: f"{r[4]:,.2f}（{r[0]:%Y-%m-%d}）"
    lines = [
        f"{name}（{meta.get('symbol', code)}）近 {PERIODS[period]}{note}，{'週線' if interval == '1wk' else '日線'}，共 {len(rows)} 筆",
        f"起點 {f2(s['start'])} → 最新 {f2(s['end'])}，區間漲跌 {s['change']:+.1%}"
        + (f"，換算年化 {s['cagr']:+.1%}" if s["cagr"] is not None else ""),
        f"區間最高 {f2(s['high'])}，最低 {f2(s['low'])}；最新價距最高 {s['from_high']:+.1%}",
        f"最大回撤 {s['max_drawdown']:.1%}" + (f"（跌這麼深，要再漲 {s['recover']:.1%} 才回本）" if s["recover"] else "")
        + (f"；年化波動率 {s['volatility']:.1%}" if s["volatility"] else ""),
    ]
    mas = [f"{n} 日均線 {v:,.2f}" for n, v in (("20", s["ma20"]), ("60", s["ma60"])) if v and interval == "1d"]
    if mas:
        lines.append("、".join(mas))
    step = max(1, len(rows) // 10)
    sample = rows[::step][-10:]
    if sample[-1] is not rows[-1]:
        sample.append(rows[-1])
    lines.append("走勢（抽樣收盤）：" + "、".join(f"{r[0]:%m/%d} {r[4]:,.2f}" for r in sample))
    lines.append("來源：Yahoo Finance（非官方）。過去走勢不代表未來。")
    return "\n".join(lines)


# ── 3. 估值 ─────────────────────────────────────────
def get_valuation(codes: str) -> str:
    table = twse.valuation_all()
    lines, date = [], ""
    for code in _symbols(codes):
        row = table.get(code)
        if not row:
            lines.append(f"{code}：沒有資料（只有上市股票有；ETF 和上櫃股票沒有這項資料）")
            continue
        date = date or twse.roc_to_ad(row.get("Date", ""))
        lines.append(f"{row.get('Name', code)}（{code}）：本益比 {row.get('PEratio') or '—'}、"
                     f"殖利率 {row.get('DividendYield') or '—'}%、股價淨值比 {row.get('PBratio') or '—'}")
    return "\n".join(lines) + f"\n來源：台灣證交所（{date or '日期不明'} 收盤後資料）"


# ── 4. 大盤指數 ─────────────────────────────────────
INDEXES = ["發行量加權股價指數", "臺灣50指數", "未含金融保險股指數", "未含電子股指數"]


def get_market_index() -> str:
    lines = []
    try:
        meta, rows = yahoo.chart("^TWII", "5d")
        price, (prev, prev_day) = meta.get("regularMarketPrice"), yahoo.previous_close(meta, rows)
        when = yahoo.market_time(meta)
        if price and prev:
            lines.append(f"加權指數最新：{price:,.2f}，{_arrow(price - prev)}{abs(price - prev):,.2f}"
                         f"（{(price - prev) / prev:+.2%}）｜{when:%Y-%m-%d %H:%M}｜來源 Yahoo")
    except FetchError:
        pass
    rows = {r.get("指數"): r for r in twse.index_rows()}
    date = ""
    for name in INDEXES:
        r = rows.get(name)
        if not r:
            continue
        date = date or twse.roc_to_ad(r.get("日期", ""))
        sign = {"+": "▲", "-": "▼"}.get(r.get("漲跌"), "－")
        lines.append(f"{name}：{r.get('收盤指數', '')}，{sign}{r.get('漲跌點數', '')}（{r.get('漲跌百分比', '')}%）")
    if date:
        lines.append(f"以上四個指數來源：台灣證交所（{date} 收盤）")
    return "\n".join(lines) or "查不到大盤指數"


# ── 5. 加密貨幣 ─────────────────────────────────────
def get_crypto_quote(symbols: str) -> str:
    found, lines = {}, []
    for sym in _symbols(symbols):
        cid = coingecko.coin_id(sym)
        if cid:
            found[sym] = cid
        else:
            lines.append(f"{sym}：找不到這個幣（請用 BTC、ETH 這類代號）")
    data = coingecko.prices(tuple(sorted(set(found.values())))) if found else {}
    for sym, cid in found.items():
        d = data.get(cid) or {}
        usd = d.get("usd")
        if usd is None:
            lines.append(f"{sym}：沒有報價")
            continue
        text = f"{sym}（{cid}）：${usd:,.6g} USD" + (f"／NT${d['twd']:,.2f}" if d.get("twd") else "")
        if d.get("usd_24h_change") is not None:
            text += f"，24 小時 {d['usd_24h_change']:+.2f}%"
        if d.get("usd_market_cap"):
            text += f"，市值 ${d['usd_market_cap'] / 1e9:,.1f}B"
        text += "｜" + _yahoo_check(f"{sym}-USD", f"Yahoo {sym}-USD", usd, 0.01)
        lines.append(text)
    return "\n".join(lines) + "\n來源：CoinGecko（即時）"


# ── 6. 匯率 ─────────────────────────────────────────
def get_exchange_rate(from_currency: str, to_currency: str = "TWD", amount: float = 1) -> str:
    base, target = from_currency.strip().upper(), to_currency.strip().upper()
    data = exchange_rate.rates(base)
    rate = data.get("rates", {}).get(target)
    if rate is None:
        return f"找不到 {target} 的匯率"
    amount = float(amount)
    check = _yahoo_check(f"{base}{target}=X", f"Yahoo {base}/{target}", rate, 0.01) if base != target else ""
    return (f"1 {base} = {rate:,.4f} {target}；{amount:,.2f} {base} = {amount * rate:,.2f} {target}"
            + (f"｜{check}" if check else "") + "\n"
            f"來源：open.er-api.com（每天更新，更新時間 {data.get('time_last_update_utc', '不明')}）。"
            "這是市場中間價，銀行實際買賣價會不同。")


def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required}


# 給代理人用的組合：估值已併進報價，所以不放 get_valuation
AGENT_TOOLS = ["get_stock_quote", "get_price_history", "get_market_index", "get_crypto_quote", "get_exchange_rate"]

TOOLS = [
    {"name": "get_stock_quote", "run": get_stock_quote,
     "description": "查股票或 ETF 的最新報價、漲跌、成交量；台灣上市股票會附上本益比、殖利率。台股填數字代碼（2330、0050、00878），上市上櫃都可以；美股填英文代碼（AAPL）。可一次查多支。",
     "parameters": _schema({"symbols": {"type": "string", "description": "代碼，多支用逗號分隔，最多 10 支，例如：0050,2330,AAPL"}}, ["symbols"])},
    {"name": "get_price_history", "run": get_price_history,
     "description": "查一支股票、ETF 或加密貨幣過去一段時間的走勢：區間漲跌、最高最低、最大回撤、波動率、均線。判斷是否追高、風險多大時用。",
     "parameters": _schema({"symbol": {"type": "string", "description": "代碼，例如 0050、2330、AAPL；加密貨幣寫 BTC-USD、ETH-USD"},
                            "period": {"type": "string", "enum": list(PERIODS), "description": "期間，預設 6mo"}}, ["symbol"])},
    {"name": "get_valuation", "run": get_valuation,
     "description": "查台灣上市股票的本益比、殖利率、股價淨值比（證交所前一個交易日的資料）。ETF 沒有這項資料。",
     "parameters": _schema({"codes": {"type": "string", "description": "台股代碼，多支用逗號分隔，例如：2330,2317"}}, ["codes"])},
    {"name": "get_market_index", "run": get_market_index,
     "description": "查台股大盤：加權指數、台灣 50 指數等的最新點數和漲跌。",
     "parameters": _schema({}, [])},
    {"name": "get_crypto_quote", "run": get_crypto_quote,
     "description": "查加密貨幣的即時價格（美元、台幣）、24 小時漲跌、市值。",
     "parameters": _schema({"symbols": {"type": "string", "description": "代號，多個用逗號分隔，例如：BTC,ETH"}}, ["symbols"])},
    {"name": "get_exchange_rate", "run": get_exchange_rate,
     "description": "查匯率並換算金額，例如美元換台幣。",
     "parameters": _schema({"from_currency": {"type": "string", "description": "原本的貨幣，例如 USD"},
                            "to_currency": {"type": "string", "description": "要換成的貨幣，預設 TWD"},
                            "amount": {"type": "number", "description": "金額，預設 1"}}, ["from_currency"])},
]
