"""CPU-only regression checks for the four-slot campaign orchestration."""

from pathlib import Path


ROOT = Path(__file__).parent


def test_phase_order_keeps_warm_gate_before_restart():
    """The warm decode must not depend on restart restoration."""
    wrapper = (ROOT / "run_corrected_four_history_campaign_v2.sh").read_text()
    phases = [line.strip() for line in wrapper.splitlines()
              if line.strip().startswith("run_phase ")]
    assert phases == [
        "run_phase setup",
        "run_phase continuation",
        "run_phase sustained",
        "run_phase resume",
    ]
    assert wrapper.index("run_phase sustained") < wrapper.index(
        "sleep 3\nstart_engine\nrun_phase resume")
    assert wrapper.index("run_phase resume") > wrapper.index(
        "sleep 3\nstart_engine\nrun_phase resume")


def test_validator_has_no_unconditional_success():
    """Semantic and overlap results must be derived from measurements."""
    source = (ROOT / "four_history_240k_campaign.py").read_text()
    assert '"semantic_validated": True' not in source
    assert '"overlap_validated": False' in source
    assert "cached_tokens >= min_cached" in source
