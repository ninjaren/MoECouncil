"""
scoring.py — 逐時釣魚條件評分引擎（複製自 real_live 的 services/scoring.py，2026-12-17）
純計算，無 I/O。分數是 real_live 的經驗規則（浪 50%、風 35%、氣壓 15%），不是官方預報，也不代表安全。

使用方式：
    from services.scoring import score_hours, score_day, GRADE_LABEL

    hours_data = marine.get_hourly(lat, lng)        # 取得原始資料
    scored     = score_hours(hours_data)             # 每小時評分
    daily      = score_day(scored[:24])              # 今日綜合評分
"""

from __future__ import annotations

import math
from typing import Optional

# ── 等級定義（與 AI 評分系統統一）────────────────────────────
GRADE_LABEL = {
    "S":  "環境極佳",
    "A+": "環境甚好",
    "A":  "環境良好",
    "B+": "尚可出釣",
    "B":  "普通",
    "C":  "條件不佳",
    "D":  "不建議出釣",
}

# ── 水色等級（替換競品術語）──────────────────────────────────
# (波浪能量上限 kW/m, 標籤, 說明)
_CLARITY_TABLE = [
    (1.5,  "清澈見底",  "水質透明，魚況絕佳"),
    (3.5,  "水色清綠",  "輕微波動，水質清澈"),
    (7.0,  "輕微混濁",  "近岸稍有懸浮物"),
    (13.0, "中度混濁",  "能見度下降，建議遠投"),
    (22.0, "泥水混濁",  "混濁嚴重，需長投穿越"),
    (999,  "翻砂滾泥",  "不建議出釣"),
]

# ── 風力對照（m/s → 蒲氏級數）────────────────────────────────
_BF_THRESHOLDS = [0.3, 1.6, 3.4, 5.5, 8.0, 10.8, 13.9, 17.2, 20.8, 24.5, 28.5, 32.7]

# ── 風向中文 ─────────────────────────────────────────────────
_DIR_LABELS = [
    "北風", "北北東", "東北偏北", "東北風",
    "東北偏東", "東風", "東南偏東", "東南風",
    "東南偏南", "南風", "西南偏南", "西南風",
    "西南偏西", "西風", "西北偏西", "西北風",
    "北風",
]


# 判斷是否有足夠資料可評分（三個主要欄位至少要有一個）
_CORE_FIELDS = ("wave_height", "wave_period", "wind_ms")


def _has_data(h: dict) -> bool:
    return any(h.get(f) is not None for f in _CORE_FIELDS)


# ── Public API ────────────────────────────────────────────────

def score_hours(hours: list[dict]) -> list[dict]:
    """
    接受 marine.get_hourly() 回傳的逐時資料，
    附加評分欄位後回傳（不修改原始 dict）。
    """
    pressures = [h.get("pressure") for h in hours]
    result = []
    calm_streak = 0

    for i, h in enumerate(hours):
        # 缺少所有核心欄位 → 無法評分，直接標記
        if not _has_data(h):
            result.append({**h,
                "score": None,
                "grade": "—",
                "grade_label": "資料不足，無法評估",
                "clarity": {"label": "—", "desc": "海況資料暫無", "energy_kw": 0, "effective_kw": 0},
                "energy_kw": None,
                "beaufort": None,
                "wind_dir_label": "—",
                "pressure_trend": {"label": "—", "delta": 0.0, "note": "氣壓資料暫無"},
                "tips": "海況資料暫時無法取得，請稍後再查詢",
            })
            continue

        energy = wave_energy(h.get("wave_height"), h.get("wave_period"))

        if i > 0 and energy < 3.0:
            calm_streak += 1
        else:
            calm_streak = 0

        # 氣壓趨勢：取前 6 小時窗口（傳整個 window 供顯示用）
        p_window = [p for p in pressures[max(0, i-6):i+1] if p is not None]
        p_delta = (p_window[-1] - p_window[0]) if len(p_window) >= 2 else 0.0

        scored = _score_one(h, energy, calm_streak, p_delta, p_window)
        result.append({**h, **scored})

    return result


def score_day(hourly_scored: list[dict]) -> dict:
    """
    將逐時評分聚合成單日評分。
    用前 20% 最高分時段平均，反映當日最佳窗口。
    """
    if not hourly_scored:
        return {"score": 0, "grade": "D", "grade_label": GRADE_LABEL["D"], "best_hours": []}

    scores = [h["score"] for h in hourly_scored]
    top_n  = max(1, len(scores) // 5)
    sorted_s = sorted(scores, reverse=True)
    day_score = round(sum(sorted_s[:top_n]) / top_n)

    best_hours = sorted([
        h["time"][11:16]                           # "HH:MM"
        for h in sorted(hourly_scored, key=lambda x: -x["score"])[:3]
    ])

    grade = _grade(day_score)
    return {
        "score":       day_score,
        "grade":       grade,
        "grade_label": GRADE_LABEL[grade],
        "best_hours":  best_hours,
    }


def wave_energy(height_m: Optional[float], period_s: Optional[float]) -> float:
    """波浪能量近似值 P ≈ 0.5 × H² × T (kW/m)"""
    if height_m is None or period_s is None:
        return 0.0
    return 0.5 * (height_m ** 2) * period_s


def clarity_label(energy_kw: float, calm_hours: int = 0) -> dict:
    """
    由波浪能量估算水色。
    calm_hours：連續低於 3 kW/m 的小時數（每 12 小時可回復一個等級）。
    """
    recovery = (calm_hours / 12.0) * 2.5   # kW/m 恢復量
    effective = max(0.0, energy_kw - recovery)

    for threshold, label, desc in _CLARITY_TABLE:
        if effective < threshold:
            return {
                "label":        label,
                "desc":         desc,
                "energy_kw":    round(energy_kw, 1),
                "effective_kw": round(effective, 1),
            }
    return {"label": "翻砂滾泥", "desc": "不建議出釣",
            "energy_kw": round(energy_kw, 1), "effective_kw": round(energy_kw, 1)}


def ms_to_beaufort(ms: Optional[float]) -> int:
    if ms is None:
        return 0
    for bf, t in enumerate(_BF_THRESHOLDS):
        if ms < t:
            return bf
    return 12


def deg_to_dir(deg: Optional[float]) -> str:
    if deg is None:
        return "—"
    idx = round(deg / 22.5) % 16
    return _DIR_LABELS[idx]


def pressure_trend(p_window: list[float]) -> dict:
    """前 6 小時氣壓清單 → 趨勢標籤"""
    if len(p_window) < 2:
        return {"label": "穩定", "delta": 0.0, "note": "魚口正常"}
    delta = p_window[-1] - p_window[0]
    if delta > 2.0:
        return {"label": "快速上升", "delta": round(delta, 1), "note": "魚口趨活躍"}
    if delta > 0.8:
        return {"label": "緩慢上升", "delta": round(delta, 1), "note": "魚口偏活躍"}
    if delta < -2.0:
        return {"label": "快速下降", "delta": round(delta, 1), "note": "魚口趨遲鈍"}
    if delta < -0.8:
        return {"label": "緩慢下降", "delta": round(delta, 1), "note": "魚口略差"}
    return {"label": "穩定", "delta": round(delta, 1), "note": "魚口正常"}


# ── Internal ──────────────────────────────────────────────────

def _score_one(h: dict, energy: float, calm_streak: int,
               p_delta: float, p_window: list) -> dict:
    bf      = ms_to_beaufort(h.get("wind_ms"))
    clarity = clarity_label(energy, calm_streak)

    s_wave     = _wave_score(energy)
    s_wind     = _wind_score(bf)
    s_pressure = _pressure_score(p_delta)

    total = round(s_wave * 0.50 + s_wind * 0.35 + s_pressure * 0.15)
    total = max(0, min(100, total))
    grade = _grade(total)

    return {
        "score":       total,
        "grade":       grade,
        "grade_label": GRADE_LABEL[grade],
        "clarity":     clarity,
        "energy_kw":   round(energy, 1),
        "beaufort":    bf,
        "wind_dir_label": deg_to_dir(h.get("wind_dir")),
        "pressure_trend": pressure_trend(p_window),  # 使用完整 6 小時窗口
        "tips": _tips(energy, bf, p_delta, h.get("sst")),
    }


def _wave_score(kw: float) -> int:
    if kw < 0.8:  return 100
    if kw < 1.5:  return 90
    if kw < 3.5:  return 75
    if kw < 7:    return 55
    if kw < 13:   return 32
    if kw < 22:   return 12
    return 5


def _wind_score(bf: int) -> int:
    table = {0: 88, 1: 100, 2: 100, 3: 92, 4: 72, 5: 45, 6: 18, 7: 5}
    return table.get(bf, 0)


def _pressure_score(delta: float) -> int:
    if delta >  2.0: return 95
    if delta >  0.8: return 85
    if delta > -0.8: return 75
    if delta > -2.0: return 55
    return 35


def _grade(score: int) -> str:
    if score >= 92: return "S"
    if score >= 86: return "A+"
    if score >= 80: return "A"
    if score >= 74: return "B+"
    if score >= 68: return "B"
    if score >= 58: return "C"
    return "D"


def _tips(energy: float, bf: int, p_delta: float, sst: Optional[float]) -> str:
    parts = []

    if energy > 13:
        parts.append("浪況偏大，建議遠投穿越混濁帶")
    elif energy > 7:
        parts.append("近岸略有翻沙，可試遠投")
    elif energy < 1.5:
        parts.append("浪況極平，輕投近岸即可")

    if bf >= 6:
        parts.append(f"強風 {bf} 級，注意安全")
    elif bf >= 4:
        parts.append(f"風力 {bf} 級，飛鉤需適度調整")

    if p_delta < -2:
        parts.append("氣壓急降，魚口較遲鈍")
    elif p_delta > 2:
        parts.append("氣壓回升，魚口趨活躍")

    if sst is not None:
        if sst < 18:
            parts.append(f"海溫 {sst:.1f}°C 偏低，魚口保守")
        elif sst > 29:
            parts.append(f"海溫 {sst:.1f}°C 偏高，魚群可能移深")

    return "；".join(parts) if parts else "海況良好，正常出釣"
