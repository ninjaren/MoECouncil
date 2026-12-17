"""IP 查詢（1 個工具）：查 IP 或網域在哪個國家、城市、哪家電信。改寫自 byte_town 的 misc_tools.py。

資料來自 ip-api.com（免費、不用金鑰、每分鐘最多 45 次）。免費版只有 http，沒有 https。
地名用英文：它的中文只有簡體，會讓回答混進簡體字。
不填就是查這台電腦對外的 IP。位置只是大概（通常到城市），不是精確地址。
"""

import re

from ..shared.http import get_json

URL = "http://ip-api.com/json/{target}"
FIELDS = "status,message,query,country,regionName,city,isp,org,as,timezone,lat,lon,mobile,proxy,hosting"


def get_ip_info(target: str = "") -> str:
    target = (target or "").strip()
    if target and not re.fullmatch(r"[A-Za-z0-9.:\-]+", target):
        raise ValueError("只能填 IP（例如 8.8.8.8）或網域（例如 github.com），不要加 http:// 或路徑")
    data = get_json(URL.format(target=target), {"fields": FIELDS}, timeout=10)
    if data.get("status") != "success":
        reason = {"private range": "這是內網位址（家裡或公司內部的 IP），查不到位置",
                  "reserved range": "這是保留位址，查不到位置",
                  "invalid query": "IP 或網域打錯了"}.get(data.get("message", ""), data.get("message", "未知原因"))
        return f"查不到「{target or '本機'}」：{reason}"
    kind = "、".join(x for x, flag in (("行動網路", data.get("mobile")), ("代理或 VPN", data.get("proxy")),
                                        ("機房主機", data.get("hosting"))) if flag)
    lines = [f"{'這台電腦對外的 IP' if not target else target}：{data.get('query')}",
             f"位置（大概）：{data.get('country', '')} {data.get('regionName', '')} {data.get('city', '')}".rstrip(),
             f"網路業者：{data.get('isp', '')}" + (f"（{data['org']}）" if data.get("org") and data["org"] != data.get("isp") else ""),
             f"時區：{data.get('timezone', '')}"]
    if kind:
        lines.append(f"類型：{kind}")
    lines.append("來源：ip-api.com（位置是依 IP 推估，通常只準到城市）")
    return "\n".join(lines)


TOOLS = [
    {"name": "get_ip_info", "run": get_ip_info,
     "description": "查 IP 位址或網域在哪個國家、城市、是哪家網路業者。不填就是查這台電腦對外的 IP。",
     "parameters": {"type": "object", "properties": {
         "target": {"type": "string", "description": "IP（例如 8.8.8.8）或網域（例如 github.com）；留空查本機對外 IP"}}}},
]
