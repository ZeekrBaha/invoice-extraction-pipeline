from evidence_extraction_pipeline.demo_flow import run_demo_flow, run_messy_path


def test_demo_flow_exercises_pipeline_review_promotion_and_metrics() -> None:
    result = run_demo_flow()

    assert result["accepted"]["status"] == "accepted"
    assert result["queued"]["status"] == "queued_for_review"
    assert result["run_status"]["fields"][0]["route_status"] == "needs_review"
    assert result["correction"]["promotion_status"] == "quarantined"
    assert result["promotion"]["promotion_status"] == "trusted_patch"
    assert result["metrics"]["total_cost_usd"] == 0.0
    assert len(result["metrics"]["records"]) == 2


def test_messy_path_validation_failure_and_correction() -> None:
    result = run_messy_path()

    assert result["bad_invoice"]["status"] == "queued_for_review"
    assert result["correction"]["promotion_status"] == "quarantined"
    assert result["promotion"]["promotion_status"] == "trusted_patch"
    assert result["operations"]["total_runs"] >= 1
