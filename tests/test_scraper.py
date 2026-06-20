import pytest
from unittest.mock import patch
from backend.scraper import fetch_stock_data
from backend.db import get_cached_stock

def test_fetch_stock_data():
    mock_details = {
        "props": {
            "symbol": "NIFRA",
            "isMarketOpen": False,
            "latestPrice": {"percent_change": 0.5}
        }
    }
    mock_history = {
        "s": "ok",
        "t": [1700000000],
        "o": [100.0],
        "h": [101.0],
        "l": [99.0],
        "c": [100.0],
        "v": [10000.0]
    }
    
    with patch("backend.providers.nepsealpha.NepseAlphaProvider.fetch_details", return_value=mock_details) as mock_details_fetch, \
         patch("backend.providers.tradingview.TradingViewProvider.fetch_history", return_value=mock_history) as mock_history_fetch:
         
        # Attempt fetching NIFRA
        data = fetch_stock_data("NIFRA")
        assert data is not None
        assert "props" in data
        assert data["props"].get("symbol") == "NIFRA"
        
        # Verify cache record exists in SQLite
        cached = get_cached_stock("NIFRA")
        assert cached is not None
        assert cached["details"] == data
        
        # Verify mocks were called
        mock_details_fetch.assert_called_once_with("NIFRA")
        mock_history_fetch.assert_called_once_with("NIFRA")
