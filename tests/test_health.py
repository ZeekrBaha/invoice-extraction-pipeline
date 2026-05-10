from fastapi.testclient import TestClient

from evidence_extraction_pipeline.app import create_app


def test_health_endpoint_reports_service_status() -> None:
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "service": "evidence-extraction-pipeline",
        "status": "ok",
        "version": "0.1.0",
    }
