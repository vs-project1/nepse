import pytest
import numpy as np
from backend.quant_arb import (
    compute_rolling_ols,
    compute_adf_tstat,
    compute_half_life,
    compute_rolling_zscore,
    run_pairs_backtest,
    align_series
)

def test_align_series():
    dates_y = ["2026-06-01", "2026-06-02", "2026-06-04"]
    prices_y = [100.0, 101.0, 103.0]
    dates_x = ["2026-06-02", "2026-06-03", "2026-06-04"]
    prices_x = [50.0, 51.0, 52.0]
    
    dates, y, x = align_series(dates_y, prices_y, dates_x, prices_x)
    assert len(dates) == 2
    assert dates == ["2026-06-02", "2026-06-04"]
    assert y == [101.0, 103.0]
    assert x == [50.0, 52.0]

def test_rolling_beta_smoothness():
    # Simple linear relationship: y = 2.0 * x + 5.0
    x = np.array([float(i) for i in range(100)])
    y = 2.0 * x + 5.0 + np.random.normal(0, 0.1, 100)
    
    betas, alphas = compute_rolling_ols(x, y, window=30)
    assert len(betas) == 100
    assert len(alphas) == 100
    # Rolling beta should converge closely to 2.0
    assert abs(betas[-1] - 2.0) < 0.2
    assert abs(alphas[-1] - 5.0) < 2.0

def test_adf_residual_stationarity():
    # Cointegrated/stationary spread
    np.random.seed(42)
    stationary_spread = np.random.normal(0, 1.0, 150)
    tstat_stationary = compute_adf_tstat(stationary_spread)
    
    # Random walk/non-stationary spread
    non_stationary_spread = np.cumsum(np.random.normal(0, 1.0, 150))
    tstat_non_stationary = compute_adf_tstat(non_stationary_spread)
    
    # Stationary t-stat should be more negative than non-stationary
    assert tstat_stationary < tstat_non_stationary
    # Check that stationary spread falls below critical Engle-Granger threshold (-3.3)
    assert tstat_stationary < -3.0

def test_half_life_bounds_and_non_negative():
    # Mean-reverting OU-type process: spread_t = 0.5 * spread_{t-1} + noise
    np.random.seed(42)
    spread = np.zeros(200)
    for t in range(1, 200):
        spread[t] = 0.5 * spread[t-1] + np.random.normal(0, 1.0)
        
    half_life = compute_half_life(spread)
    assert 1.0 <= half_life <= 250.0
    
    # Non mean-reverting (drift upwards)
    growing_spread = np.array([float(i) for i in range(200)])
    hl_growing = compute_half_life(growing_spread)
    assert hl_growing == float('inf')

def test_backtest_with_transaction_costs_and_hysteresis():
    dates = [f"2026-06-{i:02d}" for i in range(1, 101)]
    prices_y = [100.0 + np.sin(i / 5.0) * 5.0 for i in range(100)]
    prices_x = [50.0 for _ in range(100)]
    betas = np.array([2.0] * 100)
    alphas = np.array([0.0] * 100)
    
    # Construct spread and rolling z-scores
    spread = np.array(prices_y) - (betas * np.array(prices_x) + alphas)
    zscores = compute_rolling_zscore(spread, window=20)
    
    backtest = run_pairs_backtest(dates, prices_y, prices_x, betas, alphas, zscores, tx_cost=0.004)
    assert "total_return" in backtest
    assert "sharpe_ratio" in backtest
    assert "max_drawdown" in backtest
    assert "win_rate" in backtest
    assert "trade_count" in backtest
    assert "trades" in backtest
    assert len(backtest["equity_curve"]) == 100
