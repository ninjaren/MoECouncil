"""簡單的記憶體快取：同樣的參數在 seconds 秒內只抓一次。"""

import functools
import threading
import time


def ttl_cache(seconds: int):
    def decorate(fn):
        store, lock = {}, threading.Lock()

        @functools.wraps(fn)
        def wrapper(*args):
            now = time.time()
            with lock:
                hit = store.get(args)
                if hit and now - hit[0] < seconds:
                    return hit[1]
            value = fn(*args)
            with lock:
                store[args] = (now, value)
            return value

        wrapper.cache_clear = store.clear
        return wrapper
    return decorate
