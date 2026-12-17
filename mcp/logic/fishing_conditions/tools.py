"""釣魚條件工具（3 個，都不用金鑰）：海況評分、日出日落、查釣魚知識。

潮汐、天氣預報、氣象警報要中央氣象署的金鑰，之後再加（見 mcp\\README.md）。
"""

from collections import OrderedDict
from datetime import datetime

from . import knowledge, open_meteo, places, vectors
from .scoring import GRADE_LABEL, deg_to_dir, ms_to_beaufort, score_day, score_hours

SAFETY = "評分是 real_live 的經驗規則，不代表安全，也不保證有魚；出發前請看中央氣象署的警報和現場狀況。"


def _locate(place: str):
    p, others = places.find(place)
    if p is None:
        raise ValueError(f"找不到「{place}」這個地點。可以換成附近的漁港、海灘或鄉鎮名稱，例如「富基漁港」「野柳」。")
    note = f"地點：{places.describe(p)}，座標 {p['lat']:.3f}, {p['lng']:.3f}（{p['source']}）"
    if others:
        note += "\n其他相近地點：" + "、".join(places.describe(o) for o in others)
    return p, note


def _range(values, fmt="{:.1f}"):
    vals = [v for v in values if v is not None]
    if not vals:
        return "—"
    lo, hi = min(vals), max(vals)
    return fmt.format(lo) if abs(hi - lo) < 1e-9 else f"{fmt.format(lo)}～{fmt.format(hi)}"


# ── 1. 海況評分 ─────────────────────────────────────
def get_sea_conditions(place: str, days: int = 2) -> str:
    days = min(max(int(days), 1), 3)
    p, note = _locate(place)
    now = datetime.now().strftime("%Y-%m-%dT%H:00")
    hours = [h for h in open_meteo.hourly(round(p["lat"], 3), round(p["lng"], 3), days) if h["time"] >= now]
    if not hours:
        return note + "\n沒有預報資料。"
    has_waves = any(h["wave_height"] is not None for h in hours)
    lines = [note]

    if p.get("spot_env") == "freshwater" or not has_waves:
        lines.append("這裡沒有海浪預報（淡水釣點或內陸），只列風和氣溫：")
        by_day = OrderedDict()
        for h in hours:
            by_day.setdefault(h["time"][:10], []).append(h)
        for day, hs in by_day.items():
            bfs = [ms_to_beaufort(h["wind_ms"]) for h in hs if h["wind_ms"] is not None]
            lines.append(f"{day}：風 {_range(bfs, '{:.0f}')} 級，陣風最大 {_range([max((h['gust_ms'] or 0) for h in hs)])} m/s，"
                         f"氣溫 {_range([h['temp'] for h in hs])}°C")
        lines.append("來源：Open-Meteo 天氣預報（模型推估）。")
        return "\n".join(lines)

    scored = score_hours(hours)
    first = next((h for h in scored if h["score"] is not None), None)
    if first:
        lines.append(
            f"現在（{first['time'][5:16].replace('T', ' ')}）：{first['grade']} {first['grade_label']}（{first['score']} 分）｜"
            f"浪高 {first['wave_height'] or '—'} m、週期 {first['wave_period'] or '—'} 秒｜"
            f"風 {first['beaufort']} 級{first['wind_dir_label']}，陣風 {first['gust_ms'] or '—'} m/s｜"
            f"氣壓{first['pressure_trend']['label']}｜海溫 {first['sst'] if first['sst'] is not None else '—'}°C｜"
            f"水色估計：{first['clarity']['label']}｜{first['tips']}")
    by_day = OrderedDict()
    for h in scored:
        if h["score"] is not None:
            by_day.setdefault(h["time"][:10], []).append(h)
    for day, hs in by_day.items():
        d = score_day(hs)
        lines.append(
            f"{day}（{len(hs)} 小時）：{d['grade']} {d['grade_label']}，最好的時段 {'、'.join(d['best_hours'])}｜"
            f"浪高 {_range([h['wave_height'] for h in hs])} m｜風 {_range([h['beaufort'] for h in hs], '{:.0f}')} 級｜"
            f"海溫 {_range([h['sst'] for h in hs])}°C")
    lines.append("等級：" + "、".join(f"{g} {label}" for g, label in GRADE_LABEL.items()))
    lines.append("來源：Open-Meteo 海況與天氣預報（模型推估，近岸地形會讓實際浪況不同）。" + SAFETY)
    return "\n".join(lines)


# ── 2. 日出日落 ─────────────────────────────────────
def get_sun_times(place: str, days: int = 3) -> str:
    days = min(max(int(days), 1), 7)
    p, note = _locate(place)
    d = open_meteo.sun(round(p["lat"], 3), round(p["lng"], 3), days)
    rows = [f"{day}：日出 {rise[11:16]}、日落 {set_[11:16]}"
            for day, rise, set_ in zip(d.get("time", []), d.get("sunrise", []), d.get("sunset", []))]
    return note + "\n" + ("\n".join(rows) or "沒有資料") + "\n來源：Open-Meteo（台灣時間）"


# ── 3. 查釣魚知識 ───────────────────────────────────
def search_fishing_knowledge(query: str) -> str:
    """先用向量模型找（懂意思）；向量伺服器沒開，就改用兩字一組的關鍵字比對。"""
    if not knowledge.sections():   # 知識檔不放上 GitHub（2026-12-18 決定），別人下載後是空的
        return ("這台電腦沒有釣魚知識資料（data\\knowledge\\ 裡沒有文字檔），所以查不到。"
                "有網路搜尋工具的話，可以改用 web_search 上網查；網路上的釣魚資料很多是個人經驗，引用時寫出網站和日期。")
    hits = vectors.search(query)
    how = "依意思比對"
    if hits is None:
        hits = knowledge.search(query)
        how = "向量伺服器沒開，改用關鍵字比對，用詞不同時可能找不到"
    if not hits:
        return (f"釣魚知識庫裡找不到和「{query}」相關的內容。"
                "有網路搜尋工具的話，可以改用 web_search 上網查；網路上的釣魚資料很多是個人經驗，引用時寫出網站和日期。")
    parts = [f"【{h['title']}{' > ' + h['heading'] if h['heading'] else ''}】（{h['file']}）\n{h['text']}" for h in hits]
    return ("\n\n".join(parts) + f"\n\n來源：real_live 的釣魚知識庫（31 份整理文件，部分來自 PTT 等網路經驗，不是官方資料；{how}）"
            "\n這幾段沒回答到的部分，有網路搜尋工具的話可以用 web_search 上網查，引用時寫出網站和日期。")


TOOLS = [
    {"name": "get_sea_conditions", "run": get_sea_conditions,
     "description": "查某個釣點或海邊地點接下來幾天的海況：浪高、週期、風力、海溫、氣壓趨勢，以及適不適合出釣的評分和最好的時段。淡水釣點只給風和氣溫。",
     "parameters": {"type": "object", "properties": {
         "place": {"type": "string", "description": "地點名稱，例如：富基漁港、野柳、白沙灣、基隆"},
         "days": {"type": "integer", "description": "看幾天，1～3，預設 2"}}, "required": ["place"]}},
    {"name": "get_sun_times", "run": get_sun_times,
     "description": "查某地接下來幾天的日出、日落時間。",
     "parameters": {"type": "object", "properties": {
         "place": {"type": "string", "description": "地點名稱"},
         "days": {"type": "integer", "description": "看幾天，1～7，預設 3"}}, "required": ["place"]}},
    {"name": "search_fishing_knowledge", "run": search_fishing_knowledge,
     "description": "查釣魚知識庫：釣法、餌料、魚種、釣具、浮標訊號、釣不到魚的原因診斷等。回傳最相關的幾段原文。",
     "parameters": {"type": "object", "properties": {
         "query": {"type": "string", "description": "想查的內容，例如：黑鯛 冬天 餌料、浮標一直沉、岸拋路亞入門"}}, "required": ["query"]}},
]
