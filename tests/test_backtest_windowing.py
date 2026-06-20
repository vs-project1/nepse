import pytest
from backend.strategies.window import resolve_window

DATES = [f"2024-01-{d:02d}" for d in range(1, 11)]  # 2024-01-01 .. 2024-01-10


def test_normal_range_inclusive():
    start_idx, end_idx, notes = resolve_window(DATES, "2024-01-03", "2024-01-07")
    assert (start_idx, end_idx) == (2, 6)
    assert notes == []


def test_none_dates_full_range():
    start_idx, end_idx, notes = resolve_window(DATES, None, None)
    assert (start_idx, end_idx) == (0, 9)
    assert notes == []


def test_start_before_data_clamps_low():
    start_idx, end_idx, notes = resolve_window(DATES, "2023-01-01", "2024-01-05")
    assert start_idx == 0
    assert end_idx == 4
    assert any("start" in n.lower() for n in notes)


def test_end_after_data_clamps_high():
    start_idx, end_idx, notes = resolve_window(DATES, "2024-01-05", "2030-01-01")
    assert start_idx == 4
    assert end_idx == 9
    assert any("end" in n.lower() for n in notes)


def test_unparseable_bound_ignored_with_note():
    start_idx, end_idx, notes = resolve_window(DATES, "not-a-date", "2024-01-05")
    assert start_idx == 0
    assert end_idx == 4
    assert any("parse" in n.lower() or "invalid" in n.lower() for n in notes)


def test_empty_window_when_start_after_end():
    # start date later than end date -> start_idx > end_idx
    start_idx, end_idx, _ = resolve_window(DATES, "2024-01-08", "2024-01-03")
    assert start_idx > end_idx


def test_start_between_candles_picks_next():
    # No exact match; first candle >= start
    dates = ["2024-01-01", "2024-01-05", "2024-01-10"]
    start_idx, end_idx, _ = resolve_window(dates, "2024-01-03", "2024-01-09")
    assert start_idx == 1  # 2024-01-05
    assert end_idx == 1    # last <= 2024-01-09 is 2024-01-05


import datetime as _dt
from backend.strategies.trend import TrendMomentumStrategy


def _synth_history(n=400, start_epoch=1_600_000_000, step=86_400):
    """Ascending-ish price series with epoch timestamps (daily)."""
    t = [start_epoch + i * step for i in range(n)]
    closes = [100.0 + i * 0.5 for i in range(n)]      # steady uptrend
    highs = [c + 2.0 for c in closes]
    lows = [c - 2.0 for c in closes]
    opens = [c - 0.25 for c in closes]
    vols = [10_000 + i for i in range(n)]
    return {"t": t, "o": opens, "h": highs, "l": lows, "c": closes, "v": vols}


def _epoch_to_date(ep):
    return _dt.datetime.utcfromtimestamp(ep).strftime("%Y-%m-%d")


def test_single_asset_window_block_and_equity_length():
    hist = _synth_history(n=400)
    # Window starts AFTER the 200-candle warm-up so start_idx == trade_start.
    start = _epoch_to_date(hist["t"][250])
    end = _epoch_to_date(hist["t"][349])
    data = {"symbol": "TEST", "history": hist,
            "window": {"start_date": start, "end_date": end}}

    res = TrendMomentumStrategy().backtest(data)

    assert "window" in res
    w = res["window"]
    assert w["effective"]["start"] == start
    assert w["effective"]["end"] == end
    assert w["candles_total"] == 400
    assert w["candles_in_window"] == 100          # indices 250..349 inclusive
    assert w["warmup_candles"] == 250
    # equity curve has one initial point + one per trading day
    assert len(res["equity_curve"]) == w["candles_in_window"] + 1


def test_single_asset_no_window_runs_full_history():
    hist = _synth_history(n=400)
    data = {"symbol": "TEST", "history": hist}  # no window key
    res = TrendMomentumStrategy().backtest(data)
    assert "window" in res
    assert res["window"]["warmup_candles"] == 200          # default warm-up
    assert res["window"]["candles_in_window"] == 400 - 200  # 200..399


def test_single_asset_empty_window_raises():
    hist = _synth_history(n=400)
    # Window entirely inside warm-up region -> no tradable candles.
    start = _epoch_to_date(hist["t"][10])
    end = _epoch_to_date(hist["t"][50])
    data = {"symbol": "TEST", "history": hist,
            "window": {"start_date": start, "end_date": end}}
    with pytest.raises(ValueError):
        TrendMomentumStrategy().backtest(data)


from backend.strategies.backtest import run_sas_backtest
from backend.strategies.stat_arb import StatisticalArbitrageStrategy


def test_sas_no_partner_returns_window_block(monkeypatch):
    strat = StatisticalArbitrageStrategy()
    # Force "no partner found" without touching the DB / network.
    monkeypatch.setattr(strat, "find_best_partner", lambda *a, **k: None)
    data = {"symbol": "TEST", "details": {}, "history": {"t": [], "c": []},
            "window": {"start_date": None, "end_date": None}}
    res = run_sas_backtest(strat, "TEST", data)
    assert res["trade_count"] == 0
    assert "window" in res


from fastapi.testclient import TestClient


def test_api_backtest_passes_window(monkeypatch):
    import backend.main as main

    captured = {}

    class FakeStrat:
        def backtest(self, data):
            captured["window"] = data.get("window")
            return {"return": 1.0, "sharpe": 0.1, "max_drawdown": -1.0,
                    "win_rate": 50.0, "trade_count": 1, "equity_curve": [100.0, 101.0],
                    "window": {"requested": {"start": data.get("window", {}).get("start_date"),
                                              "end": data.get("window", {}).get("end_date")}}}

    # Avoid network: stub the provider fetch and force the TMS strategy object.
    monkeypatch.setattr(main, "get_provider_chain",
                        lambda: type("C", (), {"fetch": lambda self, s: ({}, {}, {})})())
    monkeypatch.setattr(main, "TrendMomentumStrategy", lambda: FakeStrat())
    # Bypass cache so the call always reaches the strategy.
    main.get_cache_manager().clear_all()

    client = TestClient(main.app)
    r = client.get("/api/strategies/backtest",
                   params={"symbol": "TEST", "strategy": "TMS",
                           "start_date": "2024-01-01", "end_date": "2024-06-01"})
    assert r.status_code == 200
    assert captured["window"] == {"start_date": "2024-01-01", "end_date": "2024-06-01"}


def test_api_empty_window_returns_400(monkeypatch):
    import backend.main as main

    class RaisingStrat:
        def backtest(self, data):
            raise ValueError("date window has no tradable candles after warm-up")

    monkeypatch.setattr(main, "get_provider_chain",
                        lambda: type("C", (), {"fetch": lambda self, s: ({}, {}, {})})())
    monkeypatch.setattr(main, "TrendMomentumStrategy", lambda: RaisingStrat())
    main.get_cache_manager().clear_all()

    client = TestClient(main.app)
    r = client.get("/api/strategies/backtest",
                   params={"symbol": "TEST", "strategy": "TMS",
                           "start_date": "2024-01-01", "end_date": "2024-01-02"})
    assert r.status_code == 400
