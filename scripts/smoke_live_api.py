import json
import sys

import httpx


def main() -> int:
    base_url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8099"
    result = run_smoke(base_url)
    print(json.dumps(result, indent=2))
    return 0


def run_smoke(base_url: str) -> dict:
    health = httpx.get(f"{base_url}/health", timeout=5).json()
    accepted = httpx.post(
        f"{base_url}/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice-good.txt",
            "text": "Invoice INV-1001\nSubtotal $20.00\nTax $1.65\nTotal Due $21.65",
        },
        timeout=5,
    ).json()
    queued = httpx.post(
        f"{base_url}/pipeline/text",
        json={
            "tenant_id": "tenant_a",
            "uploaded_by": "user_1",
            "filename": "invoice-review.txt",
            "text": "Invoice INV-1002\nSubtotal $20.00\nTax $1.65\nTotal Due $99.00",
        },
        timeout=5,
    ).json()
    run_status = httpx.get(
        f"{base_url}/pipeline/runs/{queued['extraction_run_id']}",
        timeout=5,
    ).json()
    correction = httpx.post(
        f"{base_url}/review/{queued['extraction_run_id']}/fields/invoice.total/edit",
        json={
            "tenant_id": "tenant_a",
            "reviewer_id": "reviewer_1",
            "corrected_value": {"amount": 21.65, "currency": "USD"},
            "reason_code": "wrong_field",
        },
        timeout=5,
    ).json()
    promotion = httpx.post(
        f"{base_url}/corrections/{correction['correction_event_id']}/promote",
        json={"promotion_status": "trusted_patch"},
        timeout=5,
    ).json()
    metrics = httpx.get(f"{base_url}/metrics/costs", timeout=5).json()
    return {
        "health": health,
        "accepted": accepted,
        "queued": queued,
        "run_status": run_status,
        "correction": correction,
        "promotion": promotion,
        "metrics": {
            "total_cost_usd": metrics["total_cost_usd"],
            "record_count": len(metrics["records"]),
        },
    }


if __name__ == "__main__":
    raise SystemExit(main())
