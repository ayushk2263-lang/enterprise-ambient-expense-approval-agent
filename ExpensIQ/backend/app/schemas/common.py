"""Shared schema primitives.

Money is serialized as an exact decimal **string**, never a JSON number, so no
client ever round-trips it through a float (docs/ERD.md §6).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, PlainSerializer


def _money_to_str(value: Decimal) -> str:
    return f"{value:.2f}"


#: Output type: Decimal in Python, "1250.00" in JSON.
MoneyStr = Annotated[
    Decimal,
    PlainSerializer(_money_to_str, return_type=str, when_used="json"),
]

#: Input type: accepts "1250.00" or 1250.00 from a JSON string/number.
MoneyIn = Annotated[Decimal, PlainSerializer(_money_to_str, return_type=str, when_used="json")]


class ORMModel(BaseModel):
    """Base for response models read from ORM objects."""

    model_config = ConfigDict(from_attributes=True)


class UserRef(ORMModel):
    id: object
    full_name: str
    email: str


class DepartmentRef(ORMModel):
    id: object
    code: str
    name: str


class CategoryRef(ORMModel):
    id: object
    code: str
    name: str


class MessageResponse(BaseModel):
    status: str = "ok"
    message: str | None = None
