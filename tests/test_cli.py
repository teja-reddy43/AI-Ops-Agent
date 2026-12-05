from ops_agent.cli import run
from ops_agent.models import PodSnapshot


def test_run_falls_back_when_nothing_matches():
    snaps = [PodSnapshot(namespace="shop", name="x", phase="Unknown")]
    diags = run(snaps, use_llm=False)
    assert diags[0].source == "none"
