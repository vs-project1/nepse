from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)

# ---------------------------------------------------------------------------
# Shared mock payloads
# ---------------------------------------------------------------------------

MOCK_DETAILS_OPEN = {
    "props": {
        "isMarketOpen": True,
        "latestPrice": {"today_price": "1200.00", "percent_change": "1.5"},
    }
}
MOCK_DETAILS_CLOSED = {
    "props": {
        "isMarketOpen": False,
        "latestPrice": {"today_price": "1200.00", "percent_change": "1.5"},
    }
}
MOCK_HISTORY = {"c": [1100.0, 1150.0, 1180.0, 1200.0]}
META_LIVE = {
    "source": "live",
    "timestamp": 0,
    "confidence": 1.0,
    "warnings": [],
    "degraded": False,
}
META_STALE = {
    "source": "stale",
    "timestamp": 0,
    "confidence": 0.5,
    "warnings": [],
    "degraded": True,
}

_PATCH_TARGET = "backend.providers.chain.ProviderChain.fetch"


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_simulate_returns_live_when_market_open_and_fresh():
    """Market open + fresh data -> simulated=False, live price returned."""
    with patch(_PATCH_TARGET, return_value=(MOCK_DETAILS_OPEN, MOCK_HISTORY, META_LIVE)):
        response = client.get("/api/stock/NIFRA/simulate")

    assert response.status_code == 200
    data = response.json()
    assert data["simulated"] is False
    assert data["poll_interval_seconds"] == 7
    assert "price" in data


def test_simulate_returns_simulated_when_market_closed():
    """Market closed -> simulated=True, random-walk tick returned."""
    with patch(_PATCH_TARGET, return_value=(MOCK_DETAILS_CLOSED, MOCK_HISTORY, META_LIVE)):
        response = client.get("/api/stock/NIFRA/simulate")

    assert response.status_code == 200
    data = response.json()
    assert data["simulated"] is True
    assert "poll_interval_seconds" in data
    assert data["poll_interval_seconds"] == 7
    assert "reason" in data


def test_simulate_returns_simulated_when_data_stale():
    """Market open but stale data -> simulated=True (data_is_stale overrides open market)."""
    with patch(_PATCH_TARGET, return_value=(MOCK_DETAILS_OPEN, MOCK_HISTORY, META_STALE)):
        response = client.get("/api/stock/NIFRA/simulate")

    assert response.status_code == 200
    data = response.json()
    assert data["simulated"] is True


def test_simulate_alias_route():
    """GET /api/simulate/{symbol} is an alias for the primary route."""
    with patch(_PATCH_TARGET, return_value=(MOCK_DETAILS_CLOSED, MOCK_HISTORY, META_LIVE)):
        response = client.get("/api/simulate/NIFRA")

    assert response.status_code == 200
    assert "simulated" in response.json()


def test_simulate_404_when_fetch_raises():
    """Provider fetch failure -> 404 Not Found."""
    with patch(_PATCH_TARGET, side_effect=RuntimeError("no data")):
        response = client.get("/api/stock/UNKNOWN/simulate")

    assert response.status_code == 404
