"""Collects unhealthy pods, their recent events and a short log tail from the cluster.

The collector is read-only. It needs get/list on pods, pods/log, events and replicasets
(see deploy/rbac.yaml).
"""

from __future__ import annotations

import logging

from .models import PodSnapshot

log = logging.getLogger(__name__)

UNHEALTHY_WAITING = {
    "CrashLoopBackOff",
    "ImagePullBackOff",
    "ErrImagePull",
    "CreateContainerConfigError",
    "CreateContainerError",
    "InvalidImageName",
}


def load_client():
    """Return a CoreV1Api and AppsV1Api, using in-cluster config if available, else kubeconfig."""
    from kubernetes import client, config

    try:
        config.load_incluster_config()
    except config.ConfigException:
        config.load_kube_config()
    return client.CoreV1Api(), client.AppsV1Api()


def is_unhealthy(pod) -> bool:
    if pod.status.phase in ("Failed", "Unknown"):
        return True
    if pod.status.phase == "Pending":
        return True
    for cs in pod.status.container_statuses or []:
        waiting = cs.state.waiting if cs.state else None
        if waiting and waiting.reason in UNHEALTHY_WAITING:
            return True
        if cs.restart_count and cs.restart_count >= 3 and not cs.ready:
            return True
    return False


def _resolve_owner(apps, pod) -> tuple[str | None, str | None]:
    """Walk Pod -> ReplicaSet -> Deployment so actions target the controller, not the pod."""
    refs = pod.metadata.owner_references or []
    if not refs:
        return None, None
    ref = refs[0]
    if ref.kind == "ReplicaSet":
        try:
            rs = apps.read_namespaced_replica_set(ref.name, pod.metadata.namespace)
            for parent in rs.metadata.owner_references or []:
                if parent.kind == "Deployment":
                    return "Deployment", parent.name
        except Exception as exc:  # noqa: BLE001 - best effort, RBAC may forbid it
            log.debug("could not resolve owner of %s: %s", ref.name, exc)
    return ref.kind, ref.name


def snapshot(core, apps, pod, log_lines: int = 40) -> PodSnapshot:
    ns, name = pod.metadata.namespace, pod.metadata.name
    owner_kind, owner_name = _resolve_owner(apps, pod)

    restart_count = 0
    waiting_reason = last_reason = None
    last_exit = None
    for cs in pod.status.container_statuses or []:
        restart_count = max(restart_count, cs.restart_count or 0)
        if cs.state and cs.state.waiting and not waiting_reason:
            waiting_reason = cs.state.waiting.reason
        term = cs.last_state.terminated if cs.last_state else None
        if term and not last_reason:
            last_reason, last_exit = term.reason, term.exit_code

    events = []
    try:
        ev = core.list_namespaced_event(ns, field_selector=f"involvedObject.name={name}")
        for e in sorted(ev.items, key=lambda e: e.last_timestamp or e.event_time or 0)[-10:]:
            events.append(f"{e.type} {e.reason}: {e.message}")
    except Exception as exc:  # noqa: BLE001
        log.debug("events unavailable for %s/%s: %s", ns, name, exc)

    log_tail = ""
    if restart_count:
        try:
            log_tail = core.read_namespaced_pod_log(
                name, ns, tail_lines=log_lines, previous=True, _request_timeout=10
            )
        except Exception:  # noqa: BLE001 - previous logs may not exist yet
            log_tail = ""

    return PodSnapshot(
        namespace=ns,
        name=name,
        phase=pod.status.phase,
        owner_kind=owner_kind,
        owner_name=owner_name,
        restart_count=restart_count,
        waiting_reason=waiting_reason,
        last_terminated_reason=last_reason,
        last_exit_code=last_exit,
        events=events,
        log_tail=log_tail,
    )


def collect(namespace: str | None = None) -> list[PodSnapshot]:
    core, apps = load_client()
    pods = (
        core.list_namespaced_pod(namespace) if namespace else core.list_pod_for_all_namespaces()
    )
    return [snapshot(core, apps, p) for p in pods.items if is_unhealthy(p)]
