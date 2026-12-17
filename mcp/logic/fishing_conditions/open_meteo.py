"""Open-Meteo（不用金鑰）：逐時海況＋天氣、日出日落。改寫自 real_live 的 services/marine.py（多抓了海溫）。"""

from ..shared.cache import ttl_cache
from ..shared.http import get_json

MARINE = "https://marine-api.open-meteo.com/v1/marine"
WEATHER = "https://api.open-meteo.com/v1/forecast"


def _at(arr, i):
    try:
        v = arr[i]
        return None if v is None or v != v else v          # v != v 是 NaN
    except (IndexError, TypeError):
        return None


@ttl_cache(1800)
def hourly(lat: float, lng: float, days: int = 2) -> list[dict]:
    """逐時資料：time、wave_height、wave_period、wave_direction、swell_height、sst、pressure、wind_ms、wind_dir、gust_ms、temp。"""
    base = {"latitude": lat, "longitude": lng, "timezone": "Asia/Taipei", "forecast_days": days}
    weather = get_json(WEATHER, {**base, "wind_speed_unit": "ms",
                                 "hourly": "surface_pressure,wind_speed_10m,wind_direction_10m,wind_gusts_10m,temperature_2m"})
    try:
        marine = get_json(MARINE, {**base, "hourly": "wave_height,wave_period,wave_direction,swell_wave_height,sea_surface_temperature"})
    except Exception:
        marine = {}                                          # 內陸點沒有海況，只用天氣
    w, m = weather.get("hourly", {}), marine.get("hourly", {})
    m_index = {t: i for i, t in enumerate(m.get("time", []))}
    rows = []
    for i, t in enumerate(w.get("time", [])):
        j = m_index.get(t)
        rows.append({
            "time": t,
            "wave_height": _at(m.get("wave_height"), j), "wave_period": _at(m.get("wave_period"), j),
            "wave_direction": _at(m.get("wave_direction"), j), "swell_height": _at(m.get("swell_wave_height"), j),
            "sst": _at(m.get("sea_surface_temperature"), j),
            "pressure": _at(w.get("surface_pressure"), i), "wind_ms": _at(w.get("wind_speed_10m"), i),
            "wind_dir": _at(w.get("wind_direction_10m"), i), "gust_ms": _at(w.get("wind_gusts_10m"), i),
            "temp": _at(w.get("temperature_2m"), i),
        })
    return rows


@ttl_cache(3600)
def sun(lat: float, lng: float, days: int = 3) -> dict:
    return get_json(WEATHER, {"latitude": lat, "longitude": lng, "timezone": "Asia/Taipei",
                              "forecast_days": days, "daily": "sunrise,sunset"}).get("daily", {})
