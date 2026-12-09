"""String enums shared by the service layer and the DB rows.

Plain VARCHAR columns are used on purpose (no native PostgreSQL ENUM): the
schema stays identical on PostgreSQL 16 and SQLite so the same migration and
the same test-suite run on both.
"""

from __future__ import annotations


class RewardStatus:
    ACCRUED = "ACCRUED"
    PARTIALLY_REVERSED = "PARTIALLY_REVERSED"
    REVERSED = "REVERSED"
    SETTLED = "SETTLED"
    PAID = "PAID"

    ALL = (ACCRUED, PARTIALLY_REVERSED, REVERSED, SETTLED, PAID)


class SettlementStatus:
    OPEN = "OPEN"
    LOCKED = "LOCKED"
    PAID = "PAID"

    ALL = (OPEN, LOCKED, PAID)


class AdjustmentStatus:
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"

    ALL = (PENDING, APPROVED, REJECTED)


class ReasonCode:
    """Reason codes for reward adjustments (amount_fen is signed)."""

    # Canonical code for an automatic clawback caused by a refund (the order
    # text spells it REFUND_CLAWBACK). TIMES_REVERSAL is kept as an accepted
    # input alias only, so stored rows and evidence always read REFUND_CLAWBACK.
    REFUND_CLAWBACK = "REFUND_CLAWBACK"
    TIMES_REVERSAL = "TIMES_REVERSAL"
    MANUAL_CORRECTION = "MANUAL_CORRECTION"
    GOODWILL = "GOODWILL"
    OTHER = "OTHER"

    ALL = (REFUND_CLAWBACK, TIMES_REVERSAL, MANUAL_CORRECTION, GOODWILL, OTHER)

    # Backwards compatible input spelling: TIMES_REVERSAL normalises to the
    # canonical REFUND_CLAWBACK (never the other way round).
    ALIASES = {TIMES_REVERSAL: REFUND_CLAWBACK}


class AdjustmentKind:
    AUTO_CLAWBACK = "AUTO_CLAWBACK"
    MANUAL = "MANUAL"


class LineKind:
    ACCRUAL = "ACCRUAL"
    ADJUSTMENT = "ADJUSTMENT"


class ReversalKind:
    # Reward not yet inside a settlement: the reward row itself is reduced.
    DIRECT = "DIRECT"
    # Reward already inside a settlement: a negative adjustment is emitted.
    ADJUSTMENT = "ADJUSTMENT"


def normalize_reason_code(raw: str | None) -> str:
    if raw is None or str(raw).strip() == "":
        return ReasonCode.MANUAL_CORRECTION
    code = str(raw).strip().upper()
    code = ReasonCode.ALIASES.get(code, code)
    if code not in ReasonCode.ALL:
        raise ValueError(
            "unknown reason_code %r, allowed: %s" % (raw, ", ".join(ReasonCode.ALL))
        )
    return code
