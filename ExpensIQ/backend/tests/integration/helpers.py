"""Shared constants and payload builders for the integration suite."""

from __future__ import annotations

PASSWORD = "CorrectHorseBattery9!"

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 96
PDF_BYTES = b"%PDF-1.7\n" + b"\x00" * 96


def make_expense_payload(world, **overrides) -> dict:
    payload = {
        "category_id": str(world.category_id),
        "title": "Client dinner",
        "description": "Dinner with the client account team",
        "business_purpose": "Close Q4 renewal",
        "merchant": "The Brasserie",
        "payment_method": "corporate_card",
        "amount": "120.50",
        "currency": "USD",
        "incurred_on": "2026-11-20",
    }
    payload.update(overrides)
    return payload
