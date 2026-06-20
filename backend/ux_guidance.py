"""
UX Guidance System

Non-blocking guidance layer that prevents invalid workflows while always allowing execution.

Features:
- Empty state detection
- Input validation modals
- Data quality warnings
- Post-backtest performance feedback
- Step-by-step workflow tracker

Rules:
- No blocking alerts
- All warnings are dismissible
- System always allows execution (with warnings)
"""

from typing import Dict, List, Optional
from enum import Enum

from backend.data_quality import is_valid_strategy, VALID_STRATEGIES


def safe_float(val, default=0.0) -> float:
    """Safely convert to float."""
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


class GuidanceLevel(Enum):
    """Severity levels for guidance messages."""
    INFO = "info"           # Informational
    WARNING = "warning"     # Warning but executable
    CRITICAL = "critical"  # Critical but still executable


class GuidanceType(Enum):
    """Types of guidance messages."""
    EMPTY_STATE = "empty_state"
    INPUT_VALIDATION = "input_validation"
    DATA_QUALITY = "data_quality"
    WORKFLOW = "workflow"
    PERFORMANCE_FEEDBACK = "performance_feedback"


class GuidanceMessage:
    """Single guidance message."""
    
    def __init__(
        self,
        message_type: GuidanceType,
        level: GuidanceLevel,
        title: str,
        description: str,
        action_text: str = "Got it",
        action_url: Optional[str] = None,
        dismissible: bool = True,
    ):
        self.type = message_type
        self.level = level
        self.title = title
        self.description = description
        self.action_text = action_text
        self.action_url = action_url
        self.dismissible = dismissible
    
    def to_dict(self) -> Dict:
        """Convert to JSON-serializable dict."""
        return {
            "type": self.type.value,
            "level": self.level.value,
            "title": self.title,
            "description": self.description,
            "action_text": self.action_text,
            "action_url": self.action_url,
            "dismissible": self.dismissible,
        }


class GuidanceEngine:
    """Generates non-blocking guidance for UI."""
    
    @staticmethod
    def check_empty_state(symbol: Optional[str], history: Optional[List]) -> Optional[GuidanceMessage]:
        """
        Detect if user is trying to backtest without loading data.
        
        Returns:
            GuidanceMessage or None
        """
        if not symbol or symbol.strip() == "":
            return GuidanceMessage(
                message_type=GuidanceType.EMPTY_STATE,
                level=GuidanceLevel.INFO,
                title="Load a Stock First",
                description="Enter a stock symbol in the search box and click Search to load data.",
                action_text="Learn more",
                action_url="/docs/quick-start",
            )
        
        if not history or len(history) == 0:
            return GuidanceMessage(
                message_type=GuidanceType.EMPTY_STATE,
                level=GuidanceLevel.INFO,
                title="No Historical Data",
                description=f"No price history found for {symbol}. Try another stock.",
                action_text="Try another stock",
            )
        
        return None
    
    @staticmethod
    def check_input_validation(
        symbol: str,
        strategy: str,
        start_date: Optional[str],
        end_date: Optional[str],
    ) -> List[GuidanceMessage]:
        """
        Validate backtest inputs and generate guidance.
        
        Returns:
            List of guidance messages
        """
        messages = []
        
        # Symbol validation
        if not symbol or len(symbol.strip()) < 1:
            messages.append(GuidanceMessage(
                message_type=GuidanceType.INPUT_VALIDATION,
                level=GuidanceLevel.WARNING,
                title="Invalid Symbol",
                description="Symbol must not be empty.",
                action_text="Fix it",
            ))
        
        # Strategy validation (accepts short codes TMS/MRS/SAS and long-form aliases)
        if not is_valid_strategy(strategy):
            messages.append(GuidanceMessage(
                message_type=GuidanceType.INPUT_VALIDATION,
                level=GuidanceLevel.WARNING,
                title="Invalid Strategy",
                description=f"Select from: {', '.join(sorted(VALID_STRATEGIES))}",
                action_text="Learn strategies",
                action_url="/docs/strategies",
            ))
        
        # Date validation
        if start_date and end_date:
            if start_date >= end_date:
                messages.append(GuidanceMessage(
                    message_type=GuidanceType.INPUT_VALIDATION,
                    level=GuidanceLevel.WARNING,
                    title="Invalid Date Range",
                    description="Start date must be before end date.",
                    action_text="Fix it",
                ))
        
        return messages
    
    @staticmethod
    def check_data_quality(quality_report: Dict) -> Optional[GuidanceMessage]:
        """
        Generate guidance based on data quality report.
        
        Args:
            quality_report: Result from data_quality.validate_history() or validate_quote()
        
        Returns:
            GuidanceMessage or None
        """
        status = quality_report.get("status", "unknown")
        warnings = quality_report.get("warnings", [])
        score = quality_report.get("score", 0.0)
        
        if status == "invalid":
            return GuidanceMessage(
                message_type=GuidanceType.DATA_QUALITY,
                level=GuidanceLevel.CRITICAL,
                title="Data Quality Issue",
                description=f"Data quality score is low ({score:.0%}). Issues: {'; '.join(warnings[:2])}",
                action_text="View details",
                dismissible=True,  # Can still proceed
            )
        
        elif status == "degraded" and warnings:
            return GuidanceMessage(
                message_type=GuidanceType.DATA_QUALITY,
                level=GuidanceLevel.WARNING,
                title="Data Quality Warning",
                description=f"Data quality is degraded: {warnings[0]}",
                action_text="Continue anyway",
                dismissible=True,
            )
        
        return None
    
    @staticmethod
    def check_workflow(
        has_symbol: bool,
        has_history: bool,
        has_strategy_selected: bool,
        backtest_run_count: int = 0,
    ) -> List[GuidanceMessage]:
        """
        Suggest next steps in workflow.
        
        Returns:
            List of workflow guidance messages
        """
        messages = []
        
        if not has_symbol:
            messages.append(GuidanceMessage(
                message_type=GuidanceType.WORKFLOW,
                level=GuidanceLevel.INFO,
                title="Step 1: Load Stock",
                description="Search for a stock symbol to get started.",
                action_text="Suggested stocks: NABIL, CIT, NEPSE",
            ))
        
        elif has_symbol and not has_history:
            messages.append(GuidanceMessage(
                message_type=GuidanceType.WORKFLOW,
                level=GuidanceLevel.INFO,
                title="Step 2: Loading...",
                description="Fetching historical data...",
                action_text="Please wait",
            ))
        
        elif has_symbol and has_history and not has_strategy_selected:
            messages.append(GuidanceMessage(
                message_type=GuidanceType.WORKFLOW,
                level=GuidanceLevel.INFO,
                title="Step 3: Select Strategy",
                description="Choose a strategy to analyze this stock.",
                action_text="Learn strategies",
                action_url="/docs/strategies",
            ))
        
        return messages
    
    @staticmethod
    def generate_performance_feedback(backtest_result: Dict) -> GuidanceMessage:
        """
        Generate post-backtest feedback based on performance.
        
        Args:
            backtest_result: Result from strategy backtest
        
        Returns:
            Feedback message
        """
        # Support two metric conventions:
        #  - backtest engine output: keys return/sharpe/max_drawdown already in PERCENT
        #  - legacy/fraction contract: keys total_return/sharpe_ratio as FRACTIONS
        if "return" in backtest_result or "sharpe" in backtest_result:
            total_return_pct = safe_float(backtest_result.get("return"))
            sharpe = safe_float(backtest_result.get("sharpe"))
            max_dd_pct = safe_float(backtest_result.get("max_drawdown"))
        else:
            total_return_pct = safe_float(backtest_result.get("total_return")) * 100.0
            sharpe = safe_float(backtest_result.get("sharpe_ratio"))
            max_dd_pct = safe_float(backtest_result.get("max_drawdown")) * 100.0
        trade_count = backtest_result.get("trade_count", 0)

        # Generate feedback based on metrics
        if trade_count == 0:
            return GuidanceMessage(
                message_type=GuidanceType.PERFORMANCE_FEEDBACK,
                level=GuidanceLevel.INFO,
                title="No Trades Generated",
                description="The strategy didn't trigger any trades in this period. Try a different date range or adjust parameters.",
                action_text="Try different dates",
            )

        if total_return_pct > 20.0:  # >20% return
            return GuidanceMessage(
                message_type=GuidanceType.PERFORMANCE_FEEDBACK,
                level=GuidanceLevel.INFO,
                title="Strong Performance 📈",
                description=f"Total return: {total_return_pct:.1f}%. Sharpe: {sharpe:.2f}. Remember: past performance ≠ future results.",
                action_text="View full report",
            )

        elif total_return_pct < -20.0:  # <-20% return
            return GuidanceMessage(
                message_type=GuidanceType.PERFORMANCE_FEEDBACK,
                level=GuidanceLevel.WARNING,
                title="Significant Loss",
                description=f"Total return: {total_return_pct:.1f}%. Consider refining strategy parameters.",
                action_text="Review details",
            )

        else:
            return GuidanceMessage(
                message_type=GuidanceType.PERFORMANCE_FEEDBACK,
                level=GuidanceLevel.INFO,
                title="Backtest Complete",
                description=f"Return: {total_return_pct:.1f}% | Sharpe: {sharpe:.2f} | Max Drawdown: {max_dd_pct:.1f}%",
                action_text="View report",
            )
    
    @staticmethod
    def generate_data_quality_banner(quality_report: Dict) -> Optional[Dict]:
        """
        Generate banner data for UI display.
        
        Returns:
            Banner data or None
        """
        status = quality_report.get("status", "unknown")
        score = quality_report.get("score", 0.0)
        warnings = quality_report.get("warnings", [])
        
        if status == "ok":
            return None
        
        return {
            "visible": True,
            "type": "warning" if status == "degraded" else "error",
            "title": f"Data Quality: {status.upper()}",
            "message": f"Quality score: {score*100:.0f}%. {warnings[0] if warnings else 'Check details.'}",
            "dismissible": True,
        }


# Global guidance engine instance
_guidance_engine: Optional[GuidanceEngine] = None


def get_guidance_engine() -> GuidanceEngine:
    """Get or initialize global guidance engine."""
    global _guidance_engine
    if _guidance_engine is None:
        _guidance_engine = GuidanceEngine()
    return _guidance_engine
