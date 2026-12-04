"""ORM model registry.

Importing this package registers every model on ``Base.metadata``, which is what
Alembic autogenerate and ``create_all`` use. Import it once from the application
or migration environment instead of importing individual modules.
"""

from app.models.audit import AuditLog, Notification, OrganizationSettings
from app.models.expense import Expense, ExpenseCategory, Receipt
from app.models.identity import Department, RefreshToken, Role, User, user_roles
from app.models.policy import ExpensePolicy, ExpensePolicyRule
from app.models.policy_version import PolicyVersion
from app.models.risk import ExpenseRiskFlag
from app.models.workflow import (
    AgentDecision,
    AgentRun,
    ApprovalAction,
    ApprovalRequest,
    ProcessedEvent,
)

__all__ = [
    "AgentDecision",
    "AgentRun",
    "ApprovalAction",
    "ApprovalRequest",
    "AuditLog",
    "Department",
    "Expense",
    "ExpenseCategory",
    "ExpensePolicy",
    "ExpensePolicyRule",
    "ExpenseRiskFlag",
    "Notification",
    "OrganizationSettings",
    "PolicyVersion",
    "ProcessedEvent",
    "Receipt",
    "RefreshToken",
    "Role",
    "User",
    "user_roles",
]
