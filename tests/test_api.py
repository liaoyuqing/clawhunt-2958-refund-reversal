"""HTTP-level tests: role guard, validation, and the full AC2 flow over the API."""

from __future__ import annotations

FINANCE = {"X-Actor-Id": "finance.demo", "X-Actor-Role": "finance"}
MANAGER = {"X-Actor-Id": "manager.demo", "X-Actor-Role": "channel_manager"}
OPERATOR = {"X-Actor-Id": "operator.demo", "X-Actor-Role": "operator"}


def _payment(client, payee="CH-MEMBER-0001", amount=1000, paid_at="2026-01-10T09:00:00"):
    resp = client.post(
        "/api/v1/ref/payments",
        headers=OPERATOR,
        json={"payee_id": payee, "amount_fen": amount, "paid_at": paid_at},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_payment_accrues_reward_over_api(client):
    body = _payment(client)
    assert body["is_first_payment"] is True
    assert body["reward"]["gross_fen"] == 1000
    assert body["reward"]["status"] == "ACCRUED"


def test_refund_over_api_returns_clawback_amount(client):
    body = _payment(client)
    resp = client.post(
        "/api/v1/ref/refunds",
        headers=OPERATOR,
        json={
            "payment_id": body["id"],
            "amount_fen": 500,
            "refunded_at": "2026-04-09T09:00:00",
        },
    )
    assert resp.status_code == 201, resp.text
    payload = resp.json()
    assert payload["days_after_payment"] == 89
    assert payload["in_clawback_window"] is True
    assert payload["reversal_fen"] == 500
    assert payload["reward_reversed_fen"] == 500


def test_refund_above_paid_amount_returns_409(client):
    body = _payment(client)
    resp = client.post(
        "/api/v1/ref/refunds",
        headers=OPERATOR,
        json={
            "payment_id": body["id"],
            "amount_fen": 5000,
            "refunded_at": "2026-02-01T09:00:00",
        },
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "REFUND_EXCEEDS_PAYMENT"


def test_adjustment_requires_finance_role(client):
    resp = client.post(
        "/api/admin/ref/adjustments",
        headers=OPERATOR,
        json={
            "payee_id": "CH-MEMBER-0001",
            "amount_fen": -100,
            "reason_text": "test",
            "evidence_ref": "attachment://mock/x.pdf",
        },
    )
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "ROLE_FORBIDDEN"


def test_adjustment_requires_evidence(client):
    resp = client.post(
        "/api/admin/ref/adjustments",
        headers=FINANCE,
        json={
            "payee_id": "CH-MEMBER-0001",
            "amount_fen": -100,
            "reason_text": "test",
            "evidence_ref": "",
        },
    )
    assert resp.status_code == 422


def test_approval_requires_channel_manager(client):
    created = client.post(
        "/api/admin/ref/adjustments",
        headers=FINANCE,
        json={
            "payee_id": "CH-MEMBER-0001",
            "amount_fen": -100,
            "reason_text": "duplicate claim",
            "evidence_ref": "attachment://mock/x.pdf",
        },
    )
    assert created.status_code == 201, created.text
    adjustment_id = created.json()["id"]
    assert created.json()["status"] == "PENDING"

    forbidden = client.post(
        "/api/admin/ref/adjustments/%s/approve" % adjustment_id, headers=FINANCE
    )
    assert forbidden.status_code == 403

    approved = client.post(
        "/api/admin/ref/adjustments/%s/approve" % adjustment_id, headers=MANAGER
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED"


def test_end_to_end_paid_reward_reversal_via_api(client):
    body = _payment(client)
    assert body["reward"]["gross_fen"] == 1000

    settlement = client.post(
        "/api/v1/ref/settlements",
        headers=OPERATOR,
        json={
            "period_no": "2026-01",
            "period_start": "2026-01-01T00:00:00",
            "period_end": "2026-02-01T00:00:00",
        },
    )
    assert settlement.status_code == 201, settlement.text
    assert settlement.json()["total_amount_fen"] == 1000

    paid = client.post(
        "/api/v1/ref/settlements/%s/pay" % settlement.json()["id"], headers=OPERATOR
    )
    assert paid.status_code == 200
    assert paid.json()["status"] == "PAID"

    refund = client.post(
        "/api/v1/ref/refunds",
        headers=OPERATOR,
        json={
            "payment_id": body["id"],
            "amount_fen": 500,
            "refunded_at": "2026-04-09T09:00:00",
        },
    )
    assert refund.status_code == 201, refund.text
    adjustment_id = refund.json()["adjustment_id"]
    assert adjustment_id is not None

    _payment(client, payee="CH-MEMBER-0002", amount=800, paid_at="2026-05-05T09:00:00")
    next_period = client.post(
        "/api/v1/ref/settlements",
        headers=OPERATOR,
        json={
            "period_no": "2026-05",
            "period_start": "2026-05-01T00:00:00",
            "period_end": "2026-06-01T00:00:00",
        },
    )
    assert next_period.status_code == 201, next_period.text
    payload = next_period.json()
    assert payload["total_amount_fen"] == 300
    adjustment_lines = [
        line for line in payload["lines"] if line["kind"] == "ADJUSTMENT"
    ]
    assert len(adjustment_lines) == 1
    assert adjustment_lines[0]["amount_fen"] == -500
    assert adjustment_lines[0]["ref_id"] == adjustment_id

    detail = client.get("/api/v1/ref/settlements/%s" % payload["id"])
    assert detail.status_code == 200
    assert detail.json()["total_amount_fen"] == 300
