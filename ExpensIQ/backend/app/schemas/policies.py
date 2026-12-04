"""Policy schemas (docs/API.md §8)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.core.enums import PolicyRuleType, PolicyScope
from app.schemas.common import CategoryRef, DepartmentRef, MoneyIn, MoneyStr, ORMModel


class PolicyRuleRead(ORMModel):
    id: uuid.UUID
    rule_type: PolicyRuleType
    threshold_amount: MoneyStr | None = None
    threshold_currency: str
    params: dict = Field(default_factory=dict)
    sequence: int
    is_active: bool


class PolicyRuleInput(BaseModel):
    rule_type: PolicyRuleType
    threshold_amount: Decimal | None = None
    threshold_currency: str = Field(default="USD", min_length=3, max_length=3)
    params: dict = Field(default_factory=dict)
    sequence: int = Field(default=0, ge=0, le=1000)
    is_active: bool = True


class PolicyRuleCreate(PolicyRuleInput):
    pass


class PolicyRead(ORMModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None = None
    scope: PolicyScope
    department: DepartmentRef | None = None
    category: CategoryRef | None = None
    priority: int
    is_active: bool
    effective_from: date | None = None
    effective_to: date | None = None
    min_amount: MoneyStr | None = None
    max_amount: MoneyStr | None = None
    currency_restrictions: list[str] = Field(default_factory=list)
    requires_receipt: bool
    allows_automated_approval: bool
    auto_approve_max_amount: MoneyStr | None = None
    rules: list[PolicyRuleRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class PolicyCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    scope: PolicyScope = PolicyScope.GLOBAL
    department_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    priority: int = Field(default=100, ge=0, le=10000)
    is_active: bool = True
    effective_from: date | None = None
    effective_to: date | None = None
    min_amount: MoneyIn | None = None
    max_amount: MoneyIn | None = None
    currency_restrictions: list[str] = Field(default_factory=list)
    requires_receipt: bool = False
    allows_automated_approval: bool = False
    auto_approve_max_amount: MoneyIn | None = None
    rules: list[PolicyRuleInput] = Field(default_factory=list)

    @field_validator("code")
    @classmethod
    def _slug(cls, value: str) -> str:
        return value.strip().lower().replace(" ", "-")

    @field_validator("currency_restrictions")
    @classmethod
    def _upper_codes(cls, values: list[str]) -> list[str]:
        return [v.strip().upper() for v in values]


class PolicyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    priority: int | None = Field(default=None, ge=0, le=10000)
    is_active: bool | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    min_amount: MoneyIn | None = None
    max_amount: MoneyIn | None = None
    currency_restrictions: list[str] | None = None
    requires_receipt: bool | None = None
    allows_automated_approval: bool | None = None
    auto_approve_max_amount: MoneyIn | None = None
    #: When present, the policy's rule set is replaced atomically. Omitted means
    #: "leave the rules unchanged", so a metadata-only edit never drops rules.
    rules: list[PolicyRuleInput] | None = None


class PolicyEvaluationRequest(BaseModel):
    amount: Decimal = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    category_id: uuid.UUID
    department_id: uuid.UUID
    has_receipt: bool = False
    risk_score: int | None = Field(default=None, ge=1, le=10)


class MatchedRule(BaseModel):
    policy_code: str
    rule_type: str
    reason: str


class EvaluationResult(BaseModel):
    decision: Literal["auto_approve", "human_review", "blocked"]
    matched_rules: list[MatchedRule] = Field(default_factory=list)
    automated_approval_allowed: bool = False
    required_approver_role: str = "manager"


class SimulationScenario(BaseModel):
    amount: Decimal = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    category_id: uuid.UUID
    department_id: uuid.UUID
    has_receipt: bool = False
    risk_score: int | None = Field(default=None, ge=1, le=10)
    label: str | None = None


class SimulationOutcome(BaseModel):
    label: str | None = None
    decision: Literal["auto_approve", "human_review", "blocked"]
    matched_rules: list[MatchedRule] = Field(default_factory=list)
    automated_approval_allowed: bool = False


class PolicySimulationRequest(BaseModel):
    policy_id: uuid.UUID | None = None
    scenarios: list[SimulationScenario] = Field(min_length=1, max_length=200)


class PolicySimulationResponse(BaseModel):
    policy_id: uuid.UUID | None = None
    total: int
    auto_approved: int
    human_review: int
    blocked: int
    outcomes: list[SimulationOutcome]
