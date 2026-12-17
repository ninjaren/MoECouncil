"""open.er-api.com 匯率（不用金鑰，每天更新一次）。"""

from ..shared.cache import ttl_cache
from ..shared.http import FetchError, get_json

URL = "https://open.er-api.com/v6/latest/{base}"


@ttl_cache(1800)
def rates(base: str) -> dict:
    data = get_json(URL.format(base=base))
    if data.get("result") != "success":
        raise FetchError(f"不支援的貨幣代碼：{base}（請用 USD、TWD、JPY 這類代碼）")
    return data
