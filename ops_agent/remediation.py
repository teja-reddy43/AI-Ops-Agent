"""Guarded remediation.

Safety model:
  * Only actions in ALLOWED_ACTIONS can run, whatever the rules or the LLM propose.
  * Dry run is the default. Nothing changes unless --apply is passed.
  * Protected namespaces are never touched.
  * Scaling is bounded by MAX_REPLICAS.
"""

from __future__ import annotations

import datetime as dt
import logging

from .models import Action

log = logging.getLogger(__name__)

ALLOWED_ACTIONS = {"rollout_restart", "scale"}
PROTECTED_NAMESPACES = {"kube-system", "kube-public", "kube-node-lease"}
MAX_REPLICAS = 10


class ActionRejected(Exception):
    pass


def validate(action: Action) -> None:
    if action.kind not in ALLOWED_ACTIONS:
        raise ActionRejected(f"action '{action.kind}' is not on the allowlist")
    if action.namespace in PROTECTED_NAMESPACES:
        raise ActionRejected(f"namespace '{action.namespace}' is protected")
    if action.kind == "scale":
        replicas = action.params.get("replicas")
        if not isinstance(replicas, int) or not 1 <= replicas <= MAX_REPLICAS:
            raise ActionRejected(f"replicas must be an integer between 1 and {MAX_REPLICAS}")


def execute(action: Action, apps=None, apply: bool = False) -> str:
    """Validate and (optionally) run an action. Returns a human-readable result line."""
    validate(action)
    if not apply:
        return f"[dry-run] would {action.describe()}"

    if apps is None:
        from .collector import load_client

        _, apps = load_client()

    if action.kind == "rollout_restart":
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        body = {
            "spec": {
                "template": {
                    "metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": now}}
                }
            }
        }
        apps.patch_namespaced_deployment(action.target, action.namespace, body)
    elif action.kind == "scale":
        body = {"spec": {"replicas": action.params["replicas"]}}
        apps.patch_namespaced_deployment_scale(action.target, action.namespace, body)

    log.info("applied %s", action.describe())
    return f"[applied] {action.describe()}"
