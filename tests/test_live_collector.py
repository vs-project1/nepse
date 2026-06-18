import asyncio
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
import pytest
from src.collectors.nepse_engine import NepsePlaywrightEngine
from src.collectors.live_collector import NepseLiveCollector
from src.services.validators import ValidationError

@pytest.fixture
def mock_playwright(monkeypatch):
    """Mocks Playwright components inside the background event loop."""
    playwright_mock = MagicMock()
    browser_mock = AsyncMock()
    context_mock = AsyncMock()
    page_mock = AsyncMock()

    # Hierarchy
    playwright_mock.chromium.launch = AsyncMock(return_value=browser_mock)
    browser_mock.new_context = AsyncMock(return_value=context_mock)
    browser_mock.is_connected.return_value = True
    context_mock.new_page = AsyncMock(return_value=page_mock)
    
    page_mock.content.return_value = "<html><body><table><tbody></tbody></table></body></html>"
    page_mock.query_selector_all.return_value = []

    # Mock async_playwright context manager
    async_context_mock = AsyncMock()
    async_context_mock.__aenter__.return_value = playwright_mock
    async_context_mock.start = AsyncMock(return_value=playwright_mock)
    
    monkeypatch.setattr("src.collectors.nepse_engine.async_playwright", lambda: async_context_mock)
    return {
        "playwright": playwright_mock,
        "browser": browser_mock,
        "context": context_mock,
        "page": page_mock
    }


@pytest.mark.asyncio
async def test_engine_no_internet_raises_exception(mock_playwright):
    """Simulates a connection loss where page.goto fails."""
    page = mock_playwright["page"]
    page.goto.side_effect = Exception("Navigation timeout or DNS lookup failure")
    
    engine = NepsePlaywrightEngine()
    # Mock loop so initialization can happen in-process
    engine.loop = asyncio.get_running_loop()
    await engine._startup_browser()
    
    with pytest.raises(Exception, match="Navigation timeout"):
        await engine._fetch_market_snapshot_task()


@pytest.mark.asyncio
async def test_engine_anti_block_detection(mock_playwright):
    """Simulates hitting a block page."""
    page = mock_playwright["page"]
    page.content.return_value = "<html><body>Access Denied: Please verify you are a human.</body></html>"
    
    engine = NepsePlaywrightEngine()
    engine.loop = asyncio.get_running_loop()
    await engine._startup_browser()
    
    with pytest.raises(Exception, match="Access Denied"):
        await engine._fetch_market_snapshot_task()
    
    assert engine.consecutive_blocks == 1
    assert engine.backoff_delay == 5.0


@pytest.mark.asyncio
async def test_engine_html_fallback_and_data_drift(mock_playwright):
    """Simulates DOM table fallback and fields drift."""
    page = mock_playwright["page"]
    
    # Row 1: Valid row
    col1 = AsyncMock(); col1.inner_text.return_value = "NABIL"
    col2 = AsyncMock(); col2.inner_text.return_value = "450.50"
    col3 = AsyncMock(); col3.inner_text.return_value = "2.50"
    col4 = AsyncMock(); col4.inner_text.return_value = "448.00"
    col5 = AsyncMock(); col5.inner_text.return_value = "455.00"
    col6 = AsyncMock(); col6.inner_text.return_value = "446.00"
    col7 = AsyncMock(); col7.inner_text.return_value = "10,000"
    row1 = AsyncMock()
    row1.query_selector_all.return_value = [col1, col2, col3, col4, col5, col6, col7]
    
    # Row 2: Drifted / short row
    col2_1 = AsyncMock(); col2_1.inner_text.return_value = "NICA"
    col2_2 = AsyncMock(); col2_2.inner_text.return_value = "610.00"
    row2 = AsyncMock()
    row2.query_selector_all.return_value = [col2_1, col2_2]
    
    page.query_selector_all.return_value = [row1, row2]
    
    engine = NepsePlaywrightEngine()
    engine.loop = asyncio.get_running_loop()
    await engine._startup_browser()
    
    results = await engine._fetch_market_snapshot_task()
    
    assert len(results) == 1
    assert results[0]["symbol"] == "NABIL"
    assert results[0]["ltp"] == 450.50


def test_live_collector_schema_hardening(mock_db, mock_redis):
    """Verifies LiveCollector validation hardening drops malformed items."""
    collector = NepseLiveCollector()
    
    raw_payloads = [
        {"symbol": "NABIL", "ltp": 450.50, "change": 2.50, "volume": 12000},
        {"symbol": "A", "ltp": 100.00, "change": 1.00, "volume": 500},
        {"symbol": "NICA", "ltp": -50.00, "change": 0.00, "volume": 100}
    ]
    
    validated = collector.validate(raw_payloads)
    
    assert len(validated) == 1
    assert validated[0]["symbol"] == "NABIL"
    assert validated[0]["ltp"] == Decimal("450.50")
