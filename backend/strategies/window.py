"""
Date-range -> candle-index resolution for backtest windowing.

Pure, dependency-free helper. Maps an inclusive [start_date, end_date] range
onto integer indices into a chronological list of candle date strings.
"""

from datetime import datetime
from typing import List, Optional, Tuple


def _parse(date_str: Optional[str]) -> Optional[datetime]:
    if not date_str:
        return None
    try:
        return datetime.fromisoformat(str(date_str)[:10])
    except (ValueError, TypeError):
        return None


def resolve_window(
    date_strings: List[str],
    start_date: Optional[str],
    end_date: Optional[str],
) -> Tuple[int, int, List[str]]:
    """
    Resolve an inclusive [start_date, end_date] range onto candle indices.

    Args:
        date_strings: chronological 'YYYY-MM-DD' strings (oldest first).
        start_date: ISO date string or None.
        end_date: ISO date string or None.

    Returns:
        (start_idx, end_idx, notes). start_idx is the first candle >= start_date
        (0 if None/before-first/unparseable); end_idx is the last candle
        <= end_date (last index if None/after-last/unparseable). May return
        start_idx > end_idx for an empty window.
    """
    notes: List[str] = []
    n = len(date_strings)
    if n == 0:
        return 0, -1, ["no candles available"]

    parsed = [_parse(d) for d in date_strings]
    first_valid = next((d for d in parsed if d is not None), None)
    last_valid = next((d for d in reversed(parsed) if d is not None), None)

    # --- start boundary ---
    start_idx = 0
    raw_start = _parse(start_date)
    if start_date and raw_start is None:
        notes.append(f"could not parse start_date '{start_date}'; using first candle")
    elif raw_start is not None:
        if first_valid is not None and raw_start < first_valid:
            notes.append("start_date before first available candle; clamped to start")
            start_idx = 0
        else:
            idx = next((i for i, d in enumerate(parsed) if d is not None and d >= raw_start), None)
            if idx is None:
                # start after every candle -> empty window
                start_idx = n
            else:
                start_idx = idx

    # --- end boundary ---
    end_idx = n - 1
    raw_end = _parse(end_date)
    if end_date and raw_end is None:
        notes.append(f"could not parse end_date '{end_date}'; using last candle")
    elif raw_end is not None:
        if last_valid is not None and raw_end > last_valid:
            notes.append("end_date after last available candle; clamped to end")
            end_idx = n - 1
        else:
            idx = next((i for i in range(n - 1, -1, -1)
                        if parsed[i] is not None and parsed[i] <= raw_end), None)
            if idx is None:
                end_idx = -1  # end before every candle -> empty window
            else:
                end_idx = idx

    return start_idx, end_idx, notes
