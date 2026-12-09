"""Generate the machine-readable evidence for AC1..AC4.

For each acceptance criterion this script replays the scenario on a throw-away
in-memory SQLite database, asserts the expected value and writes one JSON object
per case into reports/acN-*.log. reports/summary.json aggregates the cases plus
the pytest result.

Run from the repository root:  python scripts/run_evidence.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import traceback
import uuid
from datetime import datetime
from typing import Any, Callable

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from sqlalchemy.orm import Session  # noqa: E402

from app.db import build_session_factory, make_engine  # noqa: E402
from app.enums import AdjustmentStatus, LineKind, ReasonCode, RewardStatus  # noqa: E402
from app.models import Base  # noqa: E402
from app.services.accrual import register_payment  # noqa: E402
from app.services.adjustments import (  # noqa: E402
    approve_adjustment,
    create_manual_adjustment,
    reject_adjustment,
)
from app.services.errors import DomainError  # noqa: E402
from app.services.reversal import register_refund  # noqa: E402
from app.services.settlements import (  # noqa: E402
    generate_settlement,
    mark_settlement_paid,
    serialize_settlement,
)

ORG_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")
PAYEE_A = "CH-MEMBER-0001"
PAYEE_B = "CH-MEMBER-0002"

PAID_AT = datetime(2026, 1, 10, 9, 0, 0)
DAY_89 = datetime(2026, 4, 9, 9, 0, 0)
DAY_90 = datetime(2026, 4, 10, 9, 0, 0)
DAY_91 = datetime(2026, 4, 11, 9, 0, 0)

REPORTS_DIR = os.path.join(REPO_ROOT, "reports")


# --------------------------------------------------------------------------- #
# plumbing
# --------------------------------------------------------------------------- #
def new_session() -> Session:
    engine = make_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    return build_session_factory(engine)()


def case(case_id: str, ac: str, title: str, expected: Any, actual: Any, **detail: Any) -> dict[str, Any]:
    passed = expected == actual
    row: dict[str, Any] = {
        "case": case_id,
        "ac": ac,
        "title": title,
        "expected": expected,
        "actual": actual,
        "pass": passed,
    }
    if detail:
        row["detail"] = detail
    return row


def guard(fn: Callable[[], list[dict[str, Any]]]) -> Callable[[], list[dict[str, Any]]]:
    """Turn an unexpected exception into one failing case instead of a crash."""

    def wrapper() -> list[dict[str, Any]]:
        try:
            return fn()
        except Exception:  # noqa: BLE001 - evidence must never abort silently
            return [
                {
                    "case": fn.__name__ + ".exception",
                    "ac": "",
                    "title": "scenario crashed",
                    "expected": "no exception",
                    "actual": traceback.format_exc(limit=3),
                    "pass": False,
                }
            ]

    return wrapper


def pay(session: Session, payee: str, amount_fen: int, paid_at: datetime, **kwargs: Any):
    return register_payment(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        payee_id=payee,
        amount_fen=amount_fen,
        paid_at=paid_at,
        actor="evidence",
        **kwargs,
    )


# --------------------------------------------------------------------------- #
# AC1 - 90 day clawback window
# --------------------------------------------------------------------------- #
@guard
def ac1() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    session = new_session()
    paid = pay(session, PAYEE_A, 1000, PAID_AT)
    reward = paid.reward
    rows.append(
        case(
            "ac1.1.accrual",
            "AC1",
            "first payment 2026-01-10 accrues a 1000 fen reward with a 90 day window",
            {"gross_fen": 1000, "window_days": 90, "status": "ACCRUED"},
            {
                "gross_fen": reward.gross_fen,
                "window_days": (reward.accrual_window_end - reward.accrual_window_start).days,
                "status": reward.status,
            },
            reward_id=str(reward.id),
        )
    )

    day_89 = register_refund(
        session, payment_id=paid.payment.id, amount_fen=500, refunded_at=DAY_89, actor="evidence"
    )
    session.refresh(reward)
    rows.append(
        case(
            "ac1.2.day89_half_refund",
            "AC1",
            "day 89 half refund (2026-04-09) reverses exactly 500 fen",
            {"days_after_payment": 89, "in_window": True, "applied_fen": 500,
             "reversed_fen": 500, "reward_status": "PARTIALLY_REVERSED"},
            {"days_after_payment": day_89.days_elapsed, "in_window": day_89.in_window,
             "applied_fen": day_89.applied_fen, "reversed_fen": reward.reversed_fen,
             "reward_status": reward.status},
            refund_id=str(day_89.refund.id),
            calc_trace=day_89.calc_trace,
        )
    )

    paid_b = pay(session, PAYEE_B, 1000, PAID_AT)
    day_90 = register_refund(
        session, payment_id=paid_b.payment.id, amount_fen=500, refunded_at=DAY_90, actor="evidence"
    )
    rows.append(
        case(
            "ac1.3.day90_boundary",
            "AC1",
            "day 90 (2026-04-10) is still inside the inclusive window",
            {"days_after_payment": 90, "in_window": True, "applied_fen": 500},
            {"days_after_payment": day_90.days_elapsed, "in_window": day_90.in_window,
             "applied_fen": day_90.applied_fen},
        )
    )

    paid_c = pay(session, "CH-MEMBER-0003", 1000, PAID_AT)
    day_91 = register_refund(
        session, payment_id=paid_c.payment.id, amount_fen=500, refunded_at=DAY_91, actor="evidence"
    )
    session.refresh(paid_c.reward)
    rows.append(
        case(
            "ac1.4.day91_half_refund",
            "AC1",
            "day 91 half refund (2026-04-11) reverses nothing",
            {"days_after_payment": 91, "in_window": False, "requested_fen": 0,
             "applied_fen": 0, "reversed_fen": 0, "reward_status": "ACCRUED"},
            {"days_after_payment": day_91.days_elapsed, "in_window": day_91.in_window,
             "requested_fen": day_91.requested_fen, "applied_fen": day_91.applied_fen,
             "reversed_fen": paid_c.reward.reversed_fen,
             "reward_status": paid_c.reward.status},
            refund_id=str(day_91.refund.id),
        )
    )

    padded = pay(session, "CH-MEMBER-0004", 1000, PAID_AT)
    floor = register_refund(
        session, payment_id=padded.payment.id, amount_fen=333, refunded_at=DAY_89, actor="evidence"
    )
    rows.append(
        case(
            "ac1.5.floor_math",
            "AC1",
            "proportional clawback floors: 1000 * 333 // 1000 = 333",
            {"applied_fen": 333,
             "formula": "requested_fen = gross_fen * refund_fen // paid_fen"},
            {"applied_fen": floor.applied_fen, "formula": floor.calc_trace.get("formula")},
        )
    )
    session.close()
    return rows


# --------------------------------------------------------------------------- #
# AC2 - paid reward reversal becomes a next period adjustment
# --------------------------------------------------------------------------- #
@guard
def ac2() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    session = new_session()

    paid = pay(session, PAYEE_A, 1000, PAID_AT)
    reward = paid.reward
    period_1 = generate_settlement(
        session, org_id=ORG_ID, site_id=SITE_ID, period_no="2026-01",
        period_start=datetime(2026, 1, 1), period_end=datetime(2026, 2, 1), actor="evidence",
    )
    mark_settlement_paid(session, settlement_id=period_1.id, actor="evidence")
    session.refresh(reward)
    rows.append(
        case(
            "ac2.1.settlement_paid",
            "AC2",
            "period 2026-01 pays the 1000 fen accrual and the reward becomes PAID",
            {"total_amount_fen": 1000, "settlement_status": "PAID", "reward_status": "PAID"},
            {"total_amount_fen": period_1.total_amount_fen,
             "settlement_status": period_1.status, "reward_status": reward.status},
            settlement_id=str(period_1.id),
        )
    )

    refund = register_refund(
        session, payment_id=paid.payment.id, amount_fen=500, refunded_at=DAY_89, actor="evidence"
    )
    adjustment = refund.adjustment
    rows.append(
        case(
            "ac2.2.negative_adjustment",
            "AC2",
            "reversing a PAID reward emits adjustment amount_fen=-500, REFUND_CLAWBACK, APPROVED",
            {"amount_fen": -500, "reason_code": ReasonCode.REFUND_CLAWBACK,
             "status": AdjustmentStatus.APPROVED, "settlement_id": None},
            {"amount_fen": adjustment.amount_fen, "reason_code": adjustment.reason_code,
             "status": adjustment.status,
             "settlement_id": str(adjustment.settlement_id) if adjustment.settlement_id else None},
            adjustment_id=str(adjustment.id),
            source_reward_id=str(adjustment.source_reward_id),
            calc_trace=adjustment.calc_trace,
        )
    )
    session.refresh(reward)
    rows.append(
        case(
            "ac2.3.paid_reward_untouched",
            "AC2",
            "the already paid reward row is not edited in place",
            {"gross_fen": 1000, "reversed_fen": 0, "status": "PAID"},
            {"gross_fen": reward.gross_fen, "reversed_fen": reward.reversed_fen,
             "status": reward.status},
        )
    )

    pay(session, PAYEE_B, 800, datetime(2026, 5, 5, 9, 0, 0))
    period_2 = generate_settlement(
        session, org_id=ORG_ID, site_id=SITE_ID, period_no="2026-05",
        period_start=datetime(2026, 5, 1), period_end=datetime(2026, 6, 1), actor="evidence",
    )
    detail = serialize_settlement(period_2)
    adjustment_lines = [line for line in detail["lines"] if line["kind"] == LineKind.ADJUSTMENT]
    rows.append(
        case(
            "ac2.4.next_period_total",
            "AC2",
            "next settlement total = 800 accrual - 500 clawback = 300 fen, adjustment line present",
            {"total_amount_fen": 300, "line_count": 2,
             "adjustment_line_amount_fen": -500, "accrual_line_amount_fen": 800},
            {"total_amount_fen": detail["total_amount_fen"], "line_count": detail["line_count"],
             "adjustment_line_amount_fen": adjustment_lines[0]["amount_fen"] if adjustment_lines else None,
             "accrual_line_amount_fen": next(
                 (line["amount_fen"] for line in detail["lines"] if line["kind"] == LineKind.ACCRUAL),
                 None,
             )},
            settlement_id=detail["id"],
            lines=detail["lines"],
        )
    )
    session.close()
    return rows


# --------------------------------------------------------------------------- #
# AC3 - unapproved adjustments never enter a settlement
# --------------------------------------------------------------------------- #
@guard
def ac3() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    session = new_session()

    pay(session, PAYEE_A, 1200, datetime(2026, 2, 2, 9, 0, 0))
    pending = create_manual_adjustment(
        session, org_id=ORG_ID, site_id=SITE_ID, payee_id=PAYEE_A, amount_fen=-200,
        reason_code="MANUAL_CORRECTION", reason_text="duplicate channel claim removed",
        evidence_ref="attachment://mock/evidence-pending-001.pdf", actor="finance.demo",
    )
    rejected = create_manual_adjustment(
        session, org_id=ORG_ID, site_id=SITE_ID, payee_id=PAYEE_A, amount_fen=-300,
        reason_code="MANUAL_CORRECTION", reason_text="claim rejected by channel manager",
        evidence_ref="attachment://mock/evidence-rejected-001.pdf", actor="finance.demo",
    )
    reject_adjustment(session, adjustment_id=rejected.id, actor="manager.demo", reason="no evidence")

    period_1 = generate_settlement(
        session, org_id=ORG_ID, site_id=SITE_ID, period_no="2026-02",
        period_start=datetime(2026, 2, 1), period_end=datetime(2026, 3, 1), actor="evidence",
    )
    detail_1 = serialize_settlement(period_1)
    rows.append(
        case(
            "ac3.1.pending_rejected_excluded",
            "AC3",
            "a PENDING and a REJECTED adjustment are absent from the settlement",
            {"total_amount_fen": 1200, "line_count": 1, "adjustment_lines": 0,
             "pending_status": "PENDING", "rejected_status": "REJECTED"},
            {"total_amount_fen": detail_1["total_amount_fen"], "line_count": detail_1["line_count"],
             "adjustment_lines": len([l for l in detail_1["lines"] if l["kind"] == LineKind.ADJUSTMENT]),
             "pending_status": pending.status, "rejected_status": rejected.status},
            settlement_id=detail_1["id"],
            lines=detail_1["lines"],
        )
    )

    approve_adjustment(session, adjustment_id=pending.id, actor="manager.demo")
    period_2 = generate_settlement(
        session, org_id=ORG_ID, site_id=SITE_ID, period_no="2026-03",
        period_start=datetime(2026, 3, 1), period_end=datetime(2026, 4, 1), actor="evidence",
    )
    detail_2 = serialize_settlement(period_2)
    adjustment_lines = [line for line in detail_2["lines"] if line["kind"] == LineKind.ADJUSTMENT]
    session.refresh(rejected)
    rows.append(
        case(
            "ac3.2.approved_appears_next_period",
            "AC3",
            "after approval the -200 fen adjustment lands in the next period, the rejected one never does",
            {"total_amount_fen": -200, "line_count": 1, "adjustment_amount_fen": -200,
             "adjustment_ref_is_pending": True, "rejected_settlement_id": None},
            {"total_amount_fen": detail_2["total_amount_fen"], "line_count": detail_2["line_count"],
             "adjustment_amount_fen": adjustment_lines[0]["amount_fen"] if adjustment_lines else None,
             "adjustment_ref_is_pending": bool(adjustment_lines) and adjustment_lines[0]["ref_id"] == str(pending.id),
             "rejected_settlement_id": str(rejected.settlement_id) if rejected.settlement_id else None},
            settlement_id=detail_2["id"],
            adjustment_id=str(pending.id),
            lines=detail_2["lines"],
        )
    )
    session.close()
    return rows


# --------------------------------------------------------------------------- #
# AC4 - refund edges
# --------------------------------------------------------------------------- #
@guard
def ac4() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    session = new_session()

    paid = pay(session, PAYEE_A, 1000, PAID_AT)
    applied = []
    for amount in (333, 333, 334):
        result = register_refund(
            session, payment_id=paid.payment.id, amount_fen=amount,
            refunded_at=datetime(2026, 2, 1, 9, 0, 0), actor="evidence",
        )
        applied.append(result.applied_fen)
    session.refresh(paid.reward)
    error_code = None
    try:
        register_refund(
            session, payment_id=paid.payment.id, amount_fen=1,
            refunded_at=datetime(2026, 2, 2, 9, 0, 0), actor="evidence",
        )
    except DomainError as exc:
        error_code = exc.code
    rows.append(
        case(
            "ac4.1.cumulative_refund_cap",
            "AC4",
            "three partial refunds sum to the paid amount; a fourth 1 fen refund is rejected",
            {"applied": [333, 333, 334], "reversed_fen": 1000,
             "reward_status": "REVERSED", "error_code": "REFUND_EXCEEDS_PAYMENT"},
            {"applied": applied, "reversed_fen": paid.reward.reversed_fen,
             "reward_status": paid.reward.status, "error_code": error_code},
        )
    )

    over = new_session()
    paid_b = pay(over, PAYEE_B, 1000, PAID_AT)
    over_code = None
    over_message = None
    try:
        register_refund(
            over, payment_id=paid_b.payment.id, amount_fen=1200,
            refunded_at=datetime(2026, 2, 1, 9, 0, 0), actor="evidence",
        )
    except DomainError as exc:
        over_code = exc.code
        over_message = exc.message
    over.refresh(paid_b.reward)
    rows.append(
        case(
            "ac4.2.refund_above_paid_rejected",
            "AC4",
            "a single 1200 fen refund on a 1000 fen payment is rejected and reverses nothing",
            {"error_code": "REFUND_EXCEEDS_PAYMENT", "reversed_fen": 0},
            {"error_code": over_code, "reversed_fen": paid_b.reward.reversed_fen},
            message=over_message,
        )
    )

    capped = new_session()
    paid_c = pay(capped, "CH-MEMBER-0005", 1000, PAID_AT, accrual_rate_bps=5000)
    first = register_refund(
        capped, payment_id=paid_c.payment.id, amount_fen=600,
        refunded_at=datetime(2026, 2, 1, 9, 0, 0), actor="evidence",
    )
    second = register_refund(
        capped, payment_id=paid_c.payment.id, amount_fen=400,
        refunded_at=datetime(2026, 2, 2, 9, 0, 0), actor="evidence",
    )
    capped.refresh(paid_c.reward)
    rows.append(
        case(
            "ac4.3.reversal_capped_by_reward",
            "AC4",
            "a 500 fen reward on a 1000 fen payment cannot be reversed beyond 500 fen",
            {"gross_fen": 500, "applied": [300, 200], "reversed_fen": 500},
            {"gross_fen": paid_c.reward.gross_fen, "applied": [first.applied_fen, second.applied_fen],
             "reversed_fen": paid_c.reward.reversed_fen},
        )
    )

    early = new_session()
    paid_d = pay(early, "CH-MEMBER-0006", 1000, PAID_AT)
    early_code = None
    try:
        register_refund(
            early, payment_id=paid_d.payment.id, amount_fen=100,
            refunded_at=datetime(2026, 1, 9, 9, 0, 0), actor="evidence",
        )
    except DomainError as exc:
        early_code = exc.code
    rows.append(
        case(
            "ac4.4.refund_before_payment_rejected",
            "AC4",
            "a refund dated before the payment is rejected",
            {"error_code": "REFUND_BEFORE_PAYMENT"},
            {"error_code": early_code},
        )
    )
    session.close()
    over.close()
    capped.close()
    early.close()
    return rows


# --------------------------------------------------------------------------- #
# runner
# --------------------------------------------------------------------------- #
SCENARIOS = [
    ("ac1", "ac1-clawback-window.log", ac1),
    ("ac2", "ac2-paid-reversal-adjustment.log", ac2),
    ("ac3", "ac3-adjustment-approval.log", ac3),
    ("ac4", "ac4-refund-edges.log", ac4),
]


def run_pytest() -> dict[str, Any]:
    cmd = [sys.executable, "-m", "pytest", "-q", "--tb=short", "-o", "addopts="]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True)
    output = (proc.stdout or b"").decode("utf-8", "replace") + (proc.stderr or b"").decode(
        "utf-8", "replace"
    )
    lines = [line for line in output.strip().splitlines() if line.strip()]
    summary_line = ""
    for line in reversed(lines):
        if "passed" in line or "failed" in line or "error" in line:
            summary_line = line.strip()
            break
    return {
        "command": "python -m pytest -q --tb=short",
        "returncode": proc.returncode,
        "passed": proc.returncode == 0,
        "summary_line": summary_line,
        "tail": lines[-6:],
    }


def main() -> int:
    os.makedirs(REPORTS_DIR, exist_ok=True)
    summary: dict[str, Any] = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "database": "sqlite in-memory (the same code runs on PostgreSQL 16)",
        "python": sys.version.split()[0],
        "cases": [],
        "ac": {},
        "totals": {"cases": 0, "passed": 0, "failed": 0},
    }

    exit_code = 0
    for ac_key, filename, fn in SCENARIOS:
        rows = fn()
        path = os.path.join(REPORTS_DIR, filename)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=False) + "\n")
        passed = sum(1 for row in rows if row["pass"])
        summary["ac"][ac_key.upper()] = {
            "log": "reports/" + filename,
            "cases": len(rows),
            "passed": passed,
            "failed": len(rows) - passed,
        }
        summary["cases"].extend(rows)
        if passed != len(rows):
            exit_code = 1
        print("[%s] %s -> %d/%d cases passed" % (ac_key.upper(), filename, passed, len(rows)))
        for row in rows:
            marker = "PASS" if row["pass"] else "FAIL"
            print("  %s %s | expected=%s actual=%s" % (
                marker, row["case"], json.dumps(row["expected"], ensure_ascii=False),
                json.dumps(row["actual"], ensure_ascii=False)))

    pytest_result = run_pytest()
    summary["pytest"] = pytest_result
    if not pytest_result["passed"]:
        exit_code = 1

    total = len(summary["cases"])
    passed = sum(1 for row in summary["cases"] if row["pass"])
    summary["totals"] = {"cases": total, "passed": passed, "failed": total - passed}

    with open(os.path.join(REPORTS_DIR, "summary.json"), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print("")
    print("pytest: %s (exit %d)" % (pytest_result["summary_line"], pytest_result["returncode"]))
    print("evidence cases: %d/%d passed" % (passed, total))
    print("summary: reports/summary.json")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
