from ops_agent import rules
from ops_agent.models import PodSnapshot, Severity


def snap(**kw):
    base = dict(namespace="shop", name="api-7d9f-abc", phase="Running",
                owner_kind="Deployment", owner_name="api")
    base.update(kw)
    return PodSnapshot(**base)


def test_oom_killed():
    d = rules.diagnose(
        snap(last_terminated_reason="OOMKilled", last_exit_code=137, restart_count=4)
    )
    assert d is not None
    assert "OOMKilled" in d.issue
    assert d.severity is Severity.HIGH
    assert d.suggested_action is None  # restarting will not fix a memory limit


def test_image_pull_auth_error():
    d = rules.diagnose(snap(
        phase="Pending",
        waiting_reason="ImagePullBackOff",
        events=["Warning Failed: Failed to pull image: 401 Unauthorized"],
    ))
    assert d is not None
    assert "imagePullSecret" in d.likely_cause


def test_image_pull_missing_tag():
    d = rules.diagnose(snap(
        phase="Pending",
        waiting_reason="ErrImagePull",
        events=["Warning Failed: manifest for api:v9 not found"],
    ))
    assert "does not exist" in d.likely_cause


def test_missing_secret():
    d = rules.diagnose(snap(
        phase="Pending",
        waiting_reason="CreateContainerConfigError",
        events=['Warning Failed: secret "db-creds" not found'],
    ))
    assert "Secret" in d.likely_cause


def test_unschedulable_insufficient_cpu():
    d = rules.diagnose(snap(
        phase="Pending",
        events=["Warning FailedScheduling: 0/3 nodes are available: 3 Insufficient cpu."],
    ))
    assert d.severity is Severity.MEDIUM
    assert "CPU" in d.likely_cause


def test_crash_loop_dependency_suggests_restart():
    d = rules.diagnose(snap(
        waiting_reason="CrashLoopBackOff",
        restart_count=6,
        log_tail="starting\npsycopg2.OperationalError: connection refused\n",
    ))
    assert "dependency" in d.likely_cause
    assert d.suggested_action is not None
    assert d.suggested_action.kind == "rollout_restart"
    assert d.suggested_action.target == "api"


def test_crash_loop_without_signal_is_left_to_llm():
    d = rules.diagnose(snap(waiting_reason="CrashLoopBackOff", log_tail="exit status 1"))
    assert d is None
