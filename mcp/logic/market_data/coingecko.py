"""CoinGecko（不用金鑰）。免費版有頻率限制，所以結果快取 2 分鐘。"""

from ..shared.cache import ttl_cache
from ..shared.http import get_json

PRICE = "https://api.coingecko.com/api/v3/simple/price"
SEARCH = "https://api.coingecko.com/api/v3/search"

COIN_IDS = {
    "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana", "BNB": "binancecoin", "XRP": "ripple",
    "ADA": "cardano", "DOGE": "dogecoin", "AVAX": "avalanche-2", "DOT": "polkadot", "LINK": "chainlink",
    "UNI": "uniswap", "ATOM": "cosmos", "LTC": "litecoin", "BCH": "bitcoin-cash", "TRX": "tron",
    "SHIB": "shiba-inu", "TON": "the-open-network", "NEAR": "near", "SUI": "sui", "APT": "aptos",
    "OP": "optimism", "ARB": "arbitrum", "PEPE": "pepe", "USDT": "tether", "USDC": "usd-coin",
}


@ttl_cache(86400)
def coin_id(symbol: str) -> str | None:
    s = symbol.upper()
    if s in COIN_IDS:
        return COIN_IDS[s]
    for coin in get_json(SEARCH, {"query": s}).get("coins", []):
        if coin.get("symbol", "").upper() == s:
            return coin["id"]
    return None


@ttl_cache(120)
def prices(ids: tuple[str, ...]) -> dict:
    return get_json(PRICE, {"ids": ",".join(ids), "vs_currencies": "usd,twd",
                            "include_24hr_change": "true", "include_market_cap": "true"})
