"""Kroger API adapter package.

Business-facing entry point for OAuth, locations, products, and cart operations.
Keeps transport details out of application workflow code.
"""

from meal_planning.kroger.client import KrogerClient
from meal_planning.kroger.errors import (
    KrogerAPIError,
    KrogerAuthError,
    KrogerConfigError,
    KrogerRateLimitError,
)
from meal_planning.kroger.service import KrogerService

__all__ = [
    "KrogerAPIError",
    "KrogerAuthError",
    "KrogerClient",
    "KrogerConfigError",
    "KrogerRateLimitError",
    "KrogerService",
]
