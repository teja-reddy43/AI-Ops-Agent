"""Asks Claude to diagnose pods the rules could not explain.

The model returns JSON only. Its suggested action is treated as a proposal: remediation.py
re-checks it against the allowlist before anything can run.
"""

from __future__ import annotations

import json
import os
import re

from .models import Action, Diagnosis, PodSnapshot, Severity

DEFAULT_MODEL = os.environ.get("OPS_AGENT_MODEL", "claude-sonnet-5-5")

SYSTEM_PROMPT = """You are a senior Kubernetes SRE. You receive a snapshot of one unhealthy pod:
its status, recent events and the tail of its previous container logs.

Reply with a single JSON object and nothing else:
{
  "issue": "<one line>",
  "likely_cause": "<one or two sentences, grounded in the evidence>",
  "severity": "low" | "medium" | "high",
  "evidence": ["<short quotes from events or logs>"],
  "suggested_action": null | {"kind": "rollout_restart" | "scale", "params": {}},
  "manual_steps": ["<concrete kubectl or config steps>"]
}

Only suggest an action if it is safe and likely to help. Never suggest deleting resources.
If the evidence is not enough, say so in likely_cause and suggest no action."""


def _snapshot_prompt(snap: PodSnapshot) -> str:
    return json.dumps(
        {
            "pod": snap.ref,
            "phase": snap.phase,
            "owner": f"{snap.owner_kind}/{snap.owner_name}" if snap.owner_kind else None,
            "restart_count": snap.restart_count,
            "waiting_reason": snap.waiting_reason,
            "last_terminated_reason": snap.last_terminated_reason,
            "last_exit_code": snap.last_exit_code,
            "events": snap.events[-10:],
            "log_tail": snap.log_tail[-4000:],
        },
        indent=2,
    )


def parse_response(text: str, snap: PodSnapshot) -> Diagnosis:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("model did not return JSON")
    data = json.loads(match.group(0))

    action = None
    sa = data.get("suggested_action")
    if sa and snap.owner_kind == "Deployment" and snap.owner_name:
        action = Action(sa.get("kind", ""), snap.namespace, snap.owner_name, sa.get("params") or {})

    severity = data.get("severity", "medium")
    if severity not in {s.value for s in Severity}:
        severity = "medium"

    return Diagnosis(
        pod=snap.ref,
        issue=data.get("issue", "unknown"),
        likely_cause=data.get("likely_cause", ""),
        severity=Severity(severity),
        evidence=list(data.get("evidence") or [])[:5],
        suggested_action=action,
        manual_steps=list(data.get("manual_steps") or []),
        source="llm",
    )


def diagnose(snap: PodSnapshot, model: str = DEFAULT_MODEL) -> Diagnosis:
    import anthropic

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    msg = client.messages.create(
        model=model,
        max_tokens=800,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": _snapshot_prompt(snap)}],
    )
    text = "".join(block.text for block in msg.content if block.type == "text")
    return parse_response(text, snap)
