"""Deterministic diagnosis for the most common Kubernetes failure patterns.

Rules run first and need no network access. The LLM is only asked about pods the rules
cannot explain, which keeps the agent predictable and cheap.
"""

from __future__ import annotations

import re

from .models import Action, Diagnosis, PodSnapshot, Severity


def _events_matching(snap: PodSnapshot, pattern: str) -> list[str]:
    rx = re.compile(pattern, re.IGNORECASE)
    return [e for e in snap.events if rx.search(e)]


def _restart_action(snap: PodSnapshot) -> Action | None:
    if snap.owner_kind == "Deployment" and snap.owner_name:
        return Action("rollout_restart", snap.namespace, snap.owner_name)
    return None


def oom_killed(snap: PodSnapshot) -> Diagnosis | None:
    if snap.last_terminated_reason != "OOMKilled" and snap.last_exit_code != 137:
        return None
    return Diagnosis(
        pod=snap.ref,
        issue="Container killed for exceeding its memory limit (OOMKilled)",
        likely_cause="Memory limit too low for the workload, or a memory leak.",
        severity=Severity.HIGH,
        evidence=[f"last terminated: {snap.last_terminated_reason} (exit {snap.last_exit_code})"],
        manual_steps=[
            "Compare actual usage with the limit: kubectl top pod",
            "Raise resources.limits.memory in the manifest, or profile the app for a leak",
        ],
    )


def image_pull(snap: PodSnapshot) -> Diagnosis | None:
    if snap.waiting_reason not in ("ImagePullBackOff", "ErrImagePull", "InvalidImageName"):
        return None
    ev = _events_matching(snap, r"pull|image|manifest|unauthorized|not found")
    cause = "Image tag or repository does not exist."
    if any(re.search(r"unauthorized|denied|authentication", e, re.I) for e in ev):
        cause = "Registry rejected the pull: missing or wrong imagePullSecret."
    return Diagnosis(
        pod=snap.ref,
        issue=f"Image cannot be pulled ({snap.waiting_reason})",
        likely_cause=cause,
        severity=Severity.HIGH,
        evidence=ev[-3:],
        manual_steps=[
            "Check the image name and tag in the pod spec",
            "Verify the imagePullSecret and that the node can reach the registry",
        ],
    )


def config_error(snap: PodSnapshot) -> Diagnosis | None:
    if snap.waiting_reason != "CreateContainerConfigError":
        return None
    ev = _events_matching(snap, r"secret|configmap|not found")
    return Diagnosis(
        pod=snap.ref,
        issue="Container config could not be created",
        likely_cause="A referenced Secret or ConfigMap (or a key in it) is missing.",
        severity=Severity.HIGH,
        evidence=ev[-3:],
        manual_steps=["Create the missing Secret/ConfigMap or fix the key reference"],
    )


def unschedulable(snap: PodSnapshot) -> Diagnosis | None:
    if snap.phase != "Pending":
        return None
    ev = _events_matching(snap, r"FailedScheduling|Insufficient|didn't match|taint|unbound")
    if not ev:
        return None
    joined = " ".join(ev)
    if re.search(r"Insufficient (cpu|memory)", joined, re.I):
        cause = "No node has enough free CPU/memory for the pod's requests."
    elif re.search(r"taint", joined, re.I):
        cause = "Pod does not tolerate the taints on available nodes."
    elif re.search(r"unbound|PersistentVolumeClaim", joined, re.I):
        cause = "PersistentVolumeClaim is not bound."
    else:
        cause = "Node selector or affinity rules match no node."
    return Diagnosis(
        pod=snap.ref,
        issue="Pod cannot be scheduled",
        likely_cause=cause,
        severity=Severity.MEDIUM,
        evidence=ev[-3:],
        manual_steps=["Lower requests, add capacity, or fix selectors/tolerations"],
    )


def crash_loop(snap: PodSnapshot) -> Diagnosis | None:
    if snap.waiting_reason != "CrashLoopBackOff":
        return None
    hints = []
    tail = snap.log_tail or ""
    if re.search(r"connection refused|could not connect|timeout|no such host", tail, re.I):
        hints.append("App cannot reach a dependency (database, API or DNS).")
    if re.search(r"KeyError|not set|missing.*env|environment variable", tail, re.I):
        hints.append("A required environment variable or config value is missing.")
    if re.search(r"permission denied|read-only file system", tail, re.I):
        hints.append("Container lacks permissions for a path it writes to.")
    if not hints:
        return None  # not enough signal: let the LLM look at the logs
    return Diagnosis(
        pod=snap.ref,
        issue=f"Container crash-looping ({snap.restart_count} restarts)",
        likely_cause=" ".join(hints),
        severity=Severity.HIGH,
        evidence=[line for line in tail.splitlines()[-3:] if line.strip()],
        suggested_action=_restart_action(snap) if "dependency" in hints[0] else None,
        manual_steps=["Check the previous container logs: kubectl logs --previous"],
    )


RULES = [oom_killed, image_pull, config_error, unschedulable, crash_loop]


def diagnose(snap: PodSnapshot) -> Diagnosis | None:
    for rule in RULES:
        result = rule(snap)
        if result:
            return result
    return None
