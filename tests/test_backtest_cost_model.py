import pytest
import time
from backend.strategies.trend import TrendMomentumStrategy
from backend.strategies.backtest import run_strategy_backtest

def test_backtest_cost_model():
    closes = [100.0 + i * 0.1 for i in range(210)]
    # Make a strong upward breakout at the end to trigger a buy
    for i in range(190, 210):
        closes[i] = closes[189] + (i - 189) * 4.0
        
    highs = [c + 1.0 for c in closes]
    lows = [c - 1.0 for c in closes]
    opens = closes
    timestamps = [int(time.time()) - (210 - i) * 86400 for i in range(210)]
    
    data = {
        "symbol": "TEST",
        "history": {
            "t": timestamps,
            "o": opens,
            "h": highs,
            "l": lows,
            "c": closes,
            "v": [10000.0] * 210
        }
    }
    
    tms = TrendMomentumStrategy()
    bt_res = run_strategy_backtest(tms, data)
    
    # Assert return metrics and shapes are parsed
    assert "return" in bt_res
    assert "sharpe" in bt_res
    assert "max_drawdown" in bt_res
    assert "win_rate" in bt_res
    assert "trade_count" in bt_res
    assert "equity_curve" in bt_res
    assert len(bt_res["equity_curve"]) > 0
