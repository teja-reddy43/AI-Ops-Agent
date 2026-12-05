from ops_agent.llm import parse_response
from ops_agent.models import PodSnapshot, Severity

SNAP = PodSnapshot(namespace="shop", name="api-1", phase="Running",
                   owner_kind="Deployment", owner_name="api")


def test_parses_json_wrapped_in_text():
    text = 'Here you go:\n{"issue": "x", "likely_cause": "y", "severity": "high", ' \
           '"evidence": ["e"], "suggested_action": {"kind": "rollout_restart", "params": {}}, ' \
           '"manual_steps": ["s"]}'
    d = parse_response(text, SNAP)
    assert d.severity is Severity.HIGH
    assert d.source == "llm"
    # the action always targets the pod's real owner, not whatever the model names
    assert d.suggested_action.target == "api"


def test_invalid_severity_falls_back_to_medium():
    d = parse_response('{"issue": "x", "severity": "critical"}', SNAP)
    assert d.severity is Severity.MEDIUM


def test_no_action_without_deployment_owner():
    bare = PodSnapshot(namespace="shop", name="job-1", phase="Failed")
    d = parse_response('{"issue": "x", "suggested_action": {"kind": "scale"}}', bare)
    assert d.suggested_action is None
