import urllib.request
import json
import time
from backend.providers.base import IDataProvider
from backend.providers.http_util import throttled_urlopen

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/110.0.0.0 Safari/537.36'

class TradingViewProvider(IDataProvider):
    def fetch_details(self, symbol: str) -> dict:
        return None

    def fetch_history(self, symbol: str) -> dict:
        symbol = symbol.upper().strip()
        to_time = int(time.time())
        from_time = to_time - (730 * 24 * 3600)  # 2 years of daily data
        url = f"https://nepsealpha.com/trading/1/history?symbol={symbol}&resolution=1D&from={from_time}&to={to_time}"
        
        req = urllib.request.Request(
            url,
            headers={'User-Agent': UA}
        )
        with throttled_urlopen(req, timeout=8) as response:
            res_content = response.read().decode('utf-8', errors='ignore')
            data = json.loads(res_content)
            if data.get("s") != "ok":
                raise ValueError(f"TradingView history endpoint returned status: {data.get('s')}")
            return data
