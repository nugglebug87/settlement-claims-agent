from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_onboarding_is_loaded_and_can_be_reopened():
    page = (ROOT / "app" / "static" / "index.html").read_text()
    script = (ROOT / "app" / "static" / "onboarding.js").read_text()
    app = (ROOT / "app" / "static" / "app.js").read_text()

    assert "/static/onboarding.js" in page
    assert "window.startSettlementOnboarding?.();" in app
    assert 'data-onboarding-open' in page
    assert "openSettlementOnboarding" in script


def test_onboarding_explains_the_real_claim_workflow():
    script = (ROOT / "app" / "static" / "onboarding.js").read_text()

    for phrase in (
        "Build your eligibility profile",
        "Choose discovery sources",
        "Find and review claims",
        "Prepare and review a claim",
        "complete final submission yourself",
        "No claim is submitted automatically",
    ):
        assert phrase in script


def test_onboarding_is_first_run_only_but_reopenable():
    script = (ROOT / "app" / "static" / "onboarding.js").read_text()

    assert "localStorage" in script
    assert "settlement-onboarding-seen-v1" in script
    assert "startSettlementOnboarding" in script
    assert "openSettlementOnboarding" in script
