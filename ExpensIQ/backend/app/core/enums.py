"""Domain enumerations.

Values are the wire contract (docs/API.md §2) and are stored as PostgreSQL enums
in the ``expensiq`` schema, so they must be treated as additive-only.
"""

from __future__ import annotations

from enum import StrEnum


class RoleCode(StrEnum):
    EMPLOYEE = "employee"
    MANAGER = "manager"
    FINANCE_ADMIN = "finance_admin"


class ExpenseStatus(StrEnum):
    SUBMITTED = "submitted"
    PROCESSING = "processing"
    AUTO_APPROVED = "auto_approved"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_EXPENSE_STATUSES = frozenset(
    {
        ExpenseStatus.AUTO_APPROVED,
        ExpenseStatus.APPROVED,
        ExpenseStatus.REJECTED,
        ExpenseStatus.CANCELLED,
    }
)

#: Statuses in which an owner may still edit the expense.
EDITABLE_EXPENSE_STATUSES = frozenset({ExpenseStatus.SUBMITTED, ExpenseStatus.FAILED})

#: Statuses from which an owner may cancel.
CANCELLABLE_EXPENSE_STATUSES = frozenset(
    {ExpenseStatus.SUBMITTED, ExpenseStatus.FAILED, ExpenseStatus.PENDING_APPROVAL}
)


class ExpenseSource(StrEnum):
    WEB = "web"
    PUBSUB = "pubsub"


class DecisionSource(StrEnum):
    SYSTEM_AUTO = "system_auto"
    HUMAN = "human"


class PaymentMethod(StrEnum):
    CARD = "card"
    CORPORATE_CARD = "corporate_card"
    CASH = "cash"
    BANK_TRANSFER = "bank_transfer"
    OTHER = "other"


class ApprovalRequestStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class ApprovalActionType(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    COMMENT = "comment"
    ESCALATE = "escalate"


class AgentRunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    INTERRUPTED = "interrupted"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentAdapter(StrEnum):
    TIER_A = "tier_a"
    TIER_B = "tier_b"


class PolicyScope(StrEnum):
    GLOBAL = "global"
    DEPARTMENT = "department"
    CATEGORY = "category"


class PolicyRuleType(StrEnum):
    AUTO_APPROVE_MAX_AMOUNT = "auto_approve_max_amount"
    REQUIRE_HUMAN_ABOVE_AMOUNT = "require_human_above_amount"
    RISK_SCORE_THRESHOLD = "risk_score_threshold"
    BLOCKED_CATEGORY = "blocked_category"
    REQUIRE_RECEIPT_ABOVE = "require_receipt_above"
    DAILY_SUBMITTER_LIMIT = "daily_submitter_limit"
    MONTHLY_DEPARTMENT_LIMIT = "monthly_department_limit"
    CURRENCY_ALLOWLIST = "currency_allowlist"


class RoutingReason(StrEnum):
    POLICY_AUTO_APPROVE = "policy_auto_approve"
    ABOVE_THRESHOLD = "above_threshold"
    AI_RISK = "ai_risk"
    INJECTION_BLOCK = "injection_block"
    POLICY_BLOCKED = "policy_blocked"
    MANUAL_ESCALATION = "manual_escalation"
    AGENT_FAILURE = "agent_failure"


class EventChannel(StrEnum):
    WEB = "web"
    PUBSUB = "pubsub"


class ProcessedEventStatus(StrEnum):
    RECEIVED = "received"
    PROCESSED = "processed"
    DUPLICATE = "duplicate"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"


class DecisionKind(StrEnum):
    AUTO_APPROVE = "auto_approve"
    RISK_REVIEW = "risk_review"
    INJECTION_BLOCK = "injection_block"


class NotificationType(StrEnum):
    EXPENSE_SUBMITTED = "expense_submitted"
    EXPENSE_APPROVED = "expense_approved"
    EXPENSE_REJECTED = "expense_rejected"
    APPROVAL_ASSIGNED = "approval_assigned"
    POLICY_VIOLATION = "policy_violation"
    AGENT_ALERT = "agent_alert"


class RiskFlagType(StrEnum):
    DUPLICATE_RECEIPT = "duplicate_receipt"
    POTENTIAL_SPLIT = "potential_split"
    REPEATED_MERCHANT_AMOUNT = "repeated_merchant_amount"
    MISSING_RECEIPT_INFO = "missing_receipt_info"
    UNUSUAL_AMOUNT = "unusual_amount"
    MULTIPLE_FAILED_SUBMISSIONS = "multiple_failed_submissions"


class RiskFlagSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
