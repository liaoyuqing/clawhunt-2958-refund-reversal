"""Locked rule versions.

A rule version is immutable once created: a payment/reward always references
the version that was locked when the reward accrued, so a later configuration
change can never retroactively move a clawback window.
"""

from __future__ import annotations

import os
import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import load_settings
from ..db import utcnow
from ..models import RewardRuleVersion


def default_clawback_days() -> int:
    raw = os.environ.get("REF_DEFAULT_CLAWBACK_DAYS")
    if raw is None or raw.strip() == "":
        return load_settings().default_clawback_days
    return int(raw)


def default_accrual_rate_bps() -> int:
    raw = os.environ.get("REF_ACCRUAL_RATE_BPS")
    if raw is None or raw.strip() == "":
        return load_settings().default_accrual_rate_bps
    return int(raw)


def resolve_rule_version(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    clawback_days: Optional[int] = None,
    accrual_rate_bps: Optional[int] = None,
    actor: str = "system",
) -> RewardRuleVersion:
    """Return the locked rule version matching the requested policy.

    The version is created on first use and never mutated afterwards; changing
    either number produces a new version instead of editing this one.
    """

    cd = default_clawback_days() if clawback_days is None else int(clawback_days)
    bps = (
        default_accrual_rate_bps()
        if accrual_rate_bps is None
        else int(accrual_rate_bps)
    )
    if cd <= 0:
        raise ValueError("clawback_days must be positive")
    if bps < 0:
        raise ValueError("accrual_rate_bps must be >= 0")

    label = "clawback-%dd-rate-%dbps" % (cd, bps)
    existing = session.scalar(
        select(RewardRuleVersion).where(
            RewardRuleVersion.org_id == org_id,
            RewardRuleVersion.site_id == site_id,
            RewardRuleVersion.version_label == label,
            RewardRuleVersion.deleted_at.is_(None),
        )
    )
    if existing is not None:
        return existing

    row = RewardRuleVersion(
        org_id=org_id,
        site_id=site_id,
        version_label=label,
        clawback_days=cd,
        accrual_rate_bps=bps,
        locked_at=utcnow(),
        locked_by=actor,
        created_by=actor,
    )
    session.add(row)
    session.flush()
    return row


def clawback_days_for(session: Session, reward) -> int:
    version = session.get(RewardRuleVersion, reward.rule_version_id)
    if version is None:
        return default_clawback_days()
    return int(version.clawback_days)
