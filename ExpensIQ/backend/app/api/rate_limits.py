"""Named rate-limit dependencies.

Grouped in one module so every route uses the same scope names and the limits
stay auditable in a single place. Each dependency reads its per-minute value
from ``Settings`` so operators can tune limits without a code change.
"""

from __future__ import annotations

from app.core.rate_limit import rate_limit

login_rate_limit = rate_limit("auth.login", setting="rate_limit_login_per_minute")
refresh_rate_limit = rate_limit("auth.refresh", setting="rate_limit_refresh_per_minute")
expense_rate_limit = rate_limit("expense.write", setting="rate_limit_expense_per_minute")
upload_rate_limit = rate_limit("receipt.upload", setting="rate_limit_upload_per_minute")
admin_rate_limit = rate_limit("admin", setting="rate_limit_admin_per_minute")
pubsub_rate_limit = rate_limit("pubsub.push", setting="rate_limit_pubsub_per_minute")

__all__ = [
    "admin_rate_limit",
    "expense_rate_limit",
    "login_rate_limit",
    "pubsub_rate_limit",
    "refresh_rate_limit",
    "upload_rate_limit",
]
