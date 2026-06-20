import pytest
import time
from backend.strategies.engine import StrategyEngine

def test_consensus_engine_rules():
    # Construct mock details & history
    closes = [100.0 + i * 0.2 for i in range(210)]
    highs = [c + 1.0 for c in closes]
    lows = [c - 1.0 for c in closes]
    opens = closes
    timestamps = [int(time.time()) - (210 - i) * 86400 for i in range(210)]
    
    details = {
        "props": {
            "stock_info": {"sector": "Investment"}
        }
    }
    history = {
        "t": timestamps,
        "o": opens,
        "h": highs,
        "l": lows,
        "c": closes,
        "v": [10000.0] * 210
    }
    
    engine = StrategyEngine()
    res = engine.run_engine("NIFRA", details, history)
    
    # Assert keys are parsed
    assert "consensus" in res
    assert "agreement_score" in res
    assert "strategies" in res
    
    # Since SAS is invalid (no cointegrating partner seeded in cache inside test context),
    # SAS should be invalid and weight should redistribute. Consensus score should be valid.
    assert "TMS" in res["strategies"]
    assert "MRS" in res["strategies"]
    assert "SAS" in res["strategies"]
    
    assert 0.0 <= res["agreement_score"] <= 1.0
