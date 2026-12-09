"""Request/response schemas (pydantic v2)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class PaymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payee_id: str = Field(..., min_length=1, max_length=128)
    amount_fen: int = Field(..., gt=0, description="paid amount in fen (integer)")
    paid_at: datetime
    channel_code: str = Field(default="direct", max_length=64)
    external_ref: Optional[str] = Field(default=None, max_length=128)
    clawback_days: Optional[int] = Field(default=None, gt=0)
    accrual_rate_bps: Optional[int] = Field(default=None, ge=0)


class RewardOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    payee_id: str
    gross_fen: int
    reversed_fen: int
    net_fen: int
    status: str
    source_paid_fen: int
    source_paid_at: datetime
    accrual_window_start: datetime
    accrual_window_end: datetime
    settlement_id: Optional[str] = None
    calc_trace: Optional[dict[str, Any]] = None


class PaymentOut(BaseModel):
    id: str
    payee_id: str
    amount_fen: int
    paid_at: datetime
    is_first_payment: bool
    reward: Optional[RewardOut] = None
    calc_trace: Optional[dict[str, Any]] = None


class RefundCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payment_id: str
    amount_fen: int = Field(..., gt=0, description="refunded amount in fen (integer)")
    refunded_at: datetime
    reason_text: Optional[str] = Field(default=None, max_length=512)


class RefundOut(BaseModel):
    id: str
    payment_id: str
    reward_id: Optional[str] = None
    amount_fen: int
    refunded_at: datetime
    days_after_payment: Optional[int] = None
    in_clawback_window: bool
    reversal_fen: int
    adjustment_id: Optional[str] = None
    reward_reversed_fen: Optional[int] = None
    calc_trace: Optional[dict[str, Any]] = None


class AdjustmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payee_id: str = Field(..., min_length=1, max_length=128)
    amount_fen: int = Field(..., description="signed fen; negative means clawback")
    reason_code: Optional[str] = Field(default=None, max_length=64)
    reason_text: str = Field(..., min_length=1, max_length=2000)
    evidence_ref: str = Field(..., min_length=1, max_length=512)


class AdjustmentReject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Optional[str] = Field(default=None, max_length=512)


class AdjustmentOut(BaseModel):
    id: str
    payee_id: str
    amount_fen: int
    reason_code: str
    reason_text: str
    evidence_ref: Optional[str] = None
    status: str
    kind: str
    settlement_id: Optional[str] = None
    approved_by: Optional[str] = None
    calc_trace: Optional[dict[str, Any]] = None


class SettlementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period_no: str = Field(..., min_length=1, max_length=32)
    period_start: datetime
    period_end: datetime
    currency: str = Field(default="CNY", max_length=8)
