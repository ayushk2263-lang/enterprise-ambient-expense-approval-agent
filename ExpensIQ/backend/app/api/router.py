"""API router composition.

Routers are registered here and nowhere else; ``main.py`` stays a thin
composition root. Every module owns its own prefix and tags.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import (
    analytics,
    approvals,
    audit,
    auth,
    categories,
    departments,
    expenses,
    health,
    notifications,
    policies,
    pubsub,
    receipts,
    settings,
    users,
)


def build_api_router() -> APIRouter:
    """Assemble the versioned API surface."""
    router = APIRouter()
    router.include_router(health.router)
    router.include_router(auth.router)
    router.include_router(users.router)
    router.include_router(departments.router)
    router.include_router(categories.router)
    router.include_router(expenses.router)
    router.include_router(receipts.router)
    router.include_router(policies.router)
    router.include_router(pubsub.router)
    router.include_router(approvals.router)
    router.include_router(audit.router)
    router.include_router(analytics.router)
    router.include_router(notifications.router)
    router.include_router(settings.router)
    return router
