"""Budget and token guardrail exceptions."""


class BudgetExceededError(Exception):
    """Raised when a Cursor CLI call would exceed --max-tokens or --budget-usd."""