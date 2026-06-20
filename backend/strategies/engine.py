import numpy as np
from backend.strategies.trend import TrendMomentumStrategy
from backend.strategies.mean_reversion import MeanReversionStrategy
from backend.strategies.stat_arb import StatisticalArbitrageStrategy
from backend.strategies.base import safe_float, compute_atr

class StrategyEngine:
    def __init__(self):
        self.tms = TrendMomentumStrategy()
        self.mrs = MeanReversionStrategy()
        self.sas = StatisticalArbitrageStrategy()

    def run_engine(self, symbol: str, details: dict, history: dict) -> dict:
        data = {
            "symbol": symbol,
            "details": details,
            "history": history
        }
        
        # 1. Run all strategies in parallel
        tms_res = self.tms.generate_signals(data)
        mrs_res = self.mrs.generate_signals(data)
        sas_res = self.sas.generate_signals(data)

        # Spec §8: expose a normalized strength in [0.0, 1.0] alongside the
        # 0-100 confidence each strategy already returns.
        for res in (tms_res, mrs_res, sas_res):
            if isinstance(res, dict) and "strength" not in res:
                res["strength"] = round(safe_float(res.get("confidence", 0.0)) / 100.0, 2)

        # 2. Extract numeric scores
        s_tms = self.tms.score(tms_res)
        s_mrs = self.mrs.score(mrs_res)
        s_sas = self.sas.score(sas_res)
        
        # 3. Check if SAS is valid
        # SAS is invalid if confidence is 0 or it contains "No cointegrated" in the reason
        is_sas_valid = sas_res.get("confidence", 0.0) > 0.0 and "No cointegrated" not in sas_res.get("reason", "")
        
        # 4. Compute consensus score with weight redistribution
        if is_sas_valid:
            consensus_score = (0.40 * s_tms) + (0.30 * s_mrs) + (0.30 * s_sas)
            scores_list = [s_tms, s_mrs, s_sas]
        else:
            consensus_score = (0.57 * s_tms) + (0.43 * s_mrs)
            scores_list = [s_tms, s_mrs]
            
        # 5. Compute agreement score: 1 - std(scores)
        agreement = 1.0 - float(np.std(scores_list))
        agreement = max(0.0, min(1.0, agreement))
        
        # 6. Check Volatility Regime: force NEUTRAL if volatility > 0.06
        closes = [safe_float(c) for c in history.get("c", [])]
        highs = [safe_float(h) for h in history.get("h", [])]
        lows = [safe_float(l) for l in history.get("l", [])]
        
        vol_regime_high = False
        vol_ratio = 0.0
        
        if len(closes) >= 15:
            atr14 = compute_atr(highs, lows, closes, 14)
            idx = -2 if len(closes) > 1 else -1
            price_t = closes[idx]
            atr_t = atr14[idx]
            if price_t > 0 and atr_t is not None:
                vol_ratio = atr_t / price_t
                if vol_ratio > 0.06:
                    vol_regime_high = True
                    
        # 7. Consensus Decision
        consensus = "NEUTRAL"
        reason = "Consensus signal falls in neutral bounds."
        
        if vol_regime_high:
            consensus = "NEUTRAL"
            reason = f"High volatility market regime detected (volatility: {vol_ratio:.3f} > 0.06). Strategy Engine suspended trading (NO EDGE)."
        elif agreement < 0.3:
            consensus = "NEUTRAL"
            reason = f"Divergence in quantitative signals (Agreement score {agreement:.2f} < 0.3). Locked in NEUTRAL (NO EDGE)."
        else:
            if consensus_score >= 0.35:
                consensus = "BUY"
                reason = "Consensus score supports buy entry."
            elif consensus_score <= -0.35:
                consensus = "SELL"
                reason = "Consensus score supports sell/exit."
                
        return {
            "symbol": symbol.upper(),
            "strategies": {
                "TMS": tms_res,
                "MRS": mrs_res,
                "SAS": sas_res
            },
            "consensus": consensus,
            "agreement_score": round(agreement, 2),
            "consensus_score": round(consensus_score, 2),
            "volatility_ratio": round(vol_ratio, 3),
            "reason": reason
        }

_engine_instance = None

def get_strategy_engine() -> StrategyEngine:
    global _engine_instance
    if _engine_instance is None:
        _engine_instance = StrategyEngine()
    return _engine_instance
