import urllib.request
import json
import re
import html as html_lib
from backend.providers.base import IDataProvider
from backend.providers.http_util import throttled_urlopen

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/110.0.0.0 Safari/537.36'

class NepseAlphaProvider(IDataProvider):
    def get_version_hash(self, symbol: str) -> str:
        url = f"https://nepsealpha.com/stocks/{symbol}/info"
        req = urllib.request.Request(
            url,
            headers={'User-Agent': UA}
        )
        try:
            with throttled_urlopen(req, timeout=8) as response:
                html_content = response.read().decode('utf-8', errors='ignore')
            match = re.search(r'data-page="([^"]+)"', html_content)
            if match:
                data = json.loads(html_lib.unescape(match.group(1)))
                return data.get("version")
        except Exception as e:
            print(f"Error fetching version hash for {symbol}: {e}")
            return None
        return None

    def fetch_details(self, symbol: str) -> dict:
        symbol = symbol.upper().strip()
        version_hash = self.get_version_hash(symbol)
        if not version_hash:
            raise RuntimeError("Failed to resolve asset version hash from NepseAlpha details page.")
            
        url = f"https://nepsealpha.com/stocks/{symbol}/info"
        req = urllib.request.Request(
            url,
            headers={
                'User-Agent': UA,
                'X-Inertia': 'true',
                'X-Inertia-Version': version_hash,
                'X-Requested-With': 'XMLHttpRequest',
                'Accept': 'application/json'
            }
        )
        with throttled_urlopen(req, timeout=8) as response:
            res_content = response.read().decode('utf-8', errors='ignore')
            return json.loads(res_content)

    def fetch_history(self, symbol: str) -> dict:
        return None
