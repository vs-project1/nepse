from decimal import Decimal
import re
from typing import Optional

class ValidationError(Exception):
    pass

def validate_symbol(symbol: str) -> str:
    """Validates NEPSE stock ticker symbol format."""
    if not symbol or not isinstance(symbol, str):
        raise ValidationError("Symbol must be a non-empty string.")
    
    symbol_clean = symbol.strip().upper()
    # NEPSE symbols are alphanumeric, usually 2 to 10 characters (e.g., NABIL, NICA, 10YBDF)
    if not re.match(r"^[A-Z0-9\-]{2,15}$", symbol_clean):
        raise ValidationError(f"Invalid symbol format: {symbol}")
        
    return symbol_clean

def validate_ohlcv(
    open_val: Decimal,
    high_val: Decimal,
    low_val: Decimal,
    close_val: Decimal,
    volume: int,
    turnover: Decimal
) -> None:
    """Performs price and volume validation for daily stock bars."""
    # 1. Non-negativity check
    for name, val in [("open", open_val), ("high", high_val), ("low", low_val), ("close", close_val)]:
        if val <= 0:
            raise ValidationError(f"Price field '{name}' must be positive. Value: {val}")
    
    if volume < 0:
        raise ValidationError(f"Volume must be non-negative. Value: {volume}")
        
    if turnover < 0:
        raise ValidationError(f"Turnover must be non-negative. Value: {turnover}")

    # 2. OHLC Consistency check
    if high_val < open_val:
        raise ValidationError(f"High ({high_val}) cannot be less than Open ({open_val}).")
    if high_val < close_val:
        raise ValidationError(f"High ({high_val}) cannot be less than Close ({close_val}).")
    if high_val < low_val:
        raise ValidationError(f"High ({high_val}) cannot be less than Low ({low_val}).")
        
    if low_val > open_val:
        raise ValidationError(f"Low ({low_val}) cannot be greater than Open ({open_val}).")
    if low_val > close_val:
        raise ValidationError(f"Low ({low_val}) cannot be greater than Close ({close_val}).")

def validate_snapshot(
    symbol: str,
    ltp: Decimal,
    change: Decimal,
    volume: int
) -> None:
    """Performs validation for real-time market snapshots."""
    validate_symbol(symbol)
    
    if ltp <= 0:
        raise ValidationError(f"LTP (Last Traded Price) must be positive. Value: {ltp}")
        
    if volume < 0:
        raise ValidationError(f"Volume must be non-negative. Value: {volume}")
