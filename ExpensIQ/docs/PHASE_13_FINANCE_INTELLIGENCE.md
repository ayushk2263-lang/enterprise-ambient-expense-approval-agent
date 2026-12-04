# Phase 13 — Finance Intelligence

## Duplicate receipt detection

Exact duplicate receipt content hashes (SHA-256) are detected reliably across
expenses. A match produces a `duplicate_receipt` flag (high severity) linked to
the related expense.

## Split-expense detection

Same submitter + same merchant + multiple expenses within a short window produces
a `potential_split` flag (medium severity) for review. No automatic rejection.

## Risk indicators

Flags: `duplicate_receipt`, `potential_split`, `repeated_merchant_amount`,
`missing_receipt_info`, `multiple_failed_submissions`. Each carries a reason and
severity. Risk is kept separate from approval status.

## Access control

Employees cannot inspect other employees' private expense data; risk flags follow
the same visibility rules as expenses.
PY