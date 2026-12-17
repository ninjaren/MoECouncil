"""把地名換成座標：先查 real_live 的 1,110 個釣點（data\\spots.csv），找不到再問 Open-Meteo 的地名查詢。

Open-Meteo 的中文地名不齊（「基隆」「澎湖」都查不到），所以釣點表是主要來源。
"""

import csv
from functools import lru_cache
from pathlib import Path

from ..shared.http import get_json

SPOTS_CSV = Path(__file__).resolve().parent / "data" / "spots.csv"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
ENV = {"sea": "海邊", "estuary": "河口", "freshwater": "淡水"}
KIND = {"harbor": "漁港", "river": "河流", "pond": "池塘", "lake": "湖泊", "reservoir": "水庫"}


def _norm(text: str) -> str:
    return (text or "").strip().replace("臺", "台").replace(" ", "")


@lru_cache(maxsize=1)
def spots() -> list[dict]:
    # 釣點資料不放上 GitHub（2026-12-18 決定），別人下載後沒有這個檔：當作沒有釣點，改用 Open-Meteo 地名查詢
    if not SPOTS_CSV.is_file():
        return []
    with open(SPOTS_CSV, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["lat"], r["lng"] = float(r["lat"]), float(r["lng"])
        r["key"] = _norm(r["name"])
        r["town"] = _norm(r["township"])
    return rows


def describe(p: dict) -> str:
    kind = "、".join(x for x in (ENV.get(p.get("spot_env")), KIND.get(p.get("spot_type"))) if x)
    where = p.get("township") or ""
    return f"{p['name']}（{where}{'，' + kind if kind else ''}）"


def find(name: str) -> tuple[dict | None, list[dict]]:
    """回傳 (最符合的地點, 其他候選)。地點是 dict：name、township、lat、lng、spot_env、spot_type、source。"""
    q = _norm(name)
    if not q:
        return None, []
    rows = spots()
    exact = [r for r in rows if r["key"] == q]
    # 名稱部分相符或鄉鎮相符的一起排：海邊、河口優先（問釣況時說「基隆」通常是指海邊，不是基隆河），
    # 再來名稱相符優先於鄉鎮相符，最後名字長度越接近越前面
    loose = [r for r in rows if r not in exact and
             (q in r["key"] or (len(r["key"]) >= 2 and r["key"] in q) or q in r["town"])]
    loose.sort(key=lambda r: (r["spot_env"] not in ("sea", "estuary"),
                              not (q in r["key"] or r["key"] in q), abs(len(r["key"]) - len(q))))
    hits = exact + loose
    if hits:
        return {**hits[0], "source": "釣點資料"}, hits[1:4]
    try:
        found = get_json(GEOCODE, {"name": name, "count": 1, "language": "zh", "countryCode": "TW"}).get("results") or []
    except Exception:
        found = []
    if found:
        g = found[0]
        return {"name": g.get("name", name), "township": g.get("admin2", ""), "lat": g["latitude"],
                "lng": g["longitude"], "spot_env": "", "spot_type": "", "source": "Open-Meteo 地名查詢"}, []
    return None, []
