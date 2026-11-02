from __future__ import annotations

from src.core.exceptions import AppException


class PortfolioCaseNotFound(AppException):
    # Also raised for another user's case so its existence is not leaked.
    def __init__(self) -> None:
        super().__init__("PORTFOLIO_CASE_NOT_FOUND", "Portfolio case not found", 404)


class PortfolioNotFound(AppException):
    def __init__(self) -> None:
        super().__init__("PORTFOLIO_NOT_FOUND", "Portfolio not found", 404)
