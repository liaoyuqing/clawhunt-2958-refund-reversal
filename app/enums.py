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

    TIMES_REVERSAL = "TIMES_REVERSAL"
    REFUND_CLAWBACK = "REFUND_CLAWBACK"
    MANUAL_CORRECTION = "MANUAL_CORRECTION"
    GOODWILL = "GOODWILL"
    OTHER = "OTHER"

    ALL = (TIMES_REVERSAL, REFUND_CLAWBACK, MANUAL_CORRECTION, GOODWILL, OTHER)

    # The upstream order text names the refund-clawback reason REFUND_CLAWBACK,
    # while the acceptance evidence uses TIMES_REVERSAL. Both spellings are
    # accepted on input and normalised to TIMES_REVERSAL so that a single
    # stored code can be filtered either way.
    ALIASES = {REFUND_CLAWBACK: TIMES_REVERSAL}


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
