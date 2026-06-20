import sys
import time
import json
from unittest.mock import patch

import backend.db
backend.db.DB_FILE = 'test_cache.db'
backend.db.init_db()

from backend.providers.chain import get_provider_chain
from backend.db import get_cached_stock, save_cached_stock, get_conn

MOCK_DETAILS = {
    'props': {
        'symbol': 'NIFRA',
        'isMarketOpen': False,
        'latestPrice': {'percent_change': 0.5}
    }
}
MOCK_HISTORY = {
    's': 'ok',
    't': [1700000000],
    'o': [100.0],
    'h': [101.0],
    'l': [99.0],
    'c': [100.0],
    'v': [10000.0]
}

def seed_custom_cache(symbol, details, history, last_updated):
    symbol = symbol.upper().strip()
    details_str = json.dumps(details) if details else None
    history_str = json.dumps(history) if history else None
    with get_conn() as conn:
        conn.execute('''
            INSERT OR REPLACE INTO stock_cache (symbol, details_json, history_json, is_market_open, last_updated)
            VALUES (?, ?, ?, ?, ?)
        ''', (symbol, details_str, history_str, 0, last_updated))
        conn.commit()

symbol = 'NIFRA'
old_time = int(time.time()) - 100000
seed_custom_cache(symbol, MOCK_DETAILS, MOCK_HISTORY, old_time)

cached_initial = get_cached_stock(symbol)
print('cached_initial:', cached_initial)

updated_history = dict(MOCK_HISTORY)
updated_history['v'] = [20000.0]

with patch('backend.providers.nepsealpha.NepseAlphaProvider.fetch_details', side_effect=Exception('Live Details Error')), \
     patch('backend.providers.tradingview.TradingViewProvider.fetch_history', return_value=updated_history):
    try:
        details, history, meta = get_provider_chain().fetch(symbol)
        print('SUCCESS:', meta)
    except Exception as e:
        print('ERROR:', e)
