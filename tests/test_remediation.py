import pytest

from ops_agent import remediation
from ops_agent.models import Action


class FakeApps:
    def __init__(self):
        self.calls = []

    def patch_namespaced_deployment(self, name, ns, body):
        self.calls.append(("restart", ns, name, body))

    def patch_namespaced_deployment_scale(self, name, ns, body):
        self.calls.append(("scale", ns, name, body))


def test_dry_run_changes_nothing():
    apps = FakeApps()
    out = remediation.execute(Action("rollout_restart", "shop", "api"), apps=apps)
    assert out.startswith("[dry-run]")
    assert apps.calls == []


def test_apply_restart_patches_annotation():
    apps = FakeApps()
    remediation.execute(Action("rollout_restart", "shop", "api"), apps=apps, apply=True)
    kind, ns, name, body = apps.calls[0]
    assert (kind, ns, name) == ("restart", "shop", "api")
    annotations = body["spec"]["template"]["metadata"]["annotations"]
    assert "kubectl.kubernetes.io/restartedAt" in annotations


def test_unknown_action_rejected():
    with pytest.raises(remediation.ActionRejected):
        remediation.execute(Action("delete", "shop", "api"), apply=True)


def test_protected_namespace_rejected():
    with pytest.raises(remediation.ActionRejected):
        remediation.execute(Action("rollout_restart", "kube-system", "coredns"), apply=True)


@pytest.mark.parametrize("replicas", [0, 11, "3", None])
def test_scale_bounds(replicas):
    with pytest.raises(remediation.ActionRejected):
        remediation.validate(Action("scale", "shop", "api", {"replicas": replicas}))


def test_scale_within_bounds():
    apps = FakeApps()
    remediation.execute(Action("scale", "shop", "api", {"replicas": 3}), apps=apps, apply=True)
    assert apps.calls[0][3] == {"spec": {"replicas": 3}}
