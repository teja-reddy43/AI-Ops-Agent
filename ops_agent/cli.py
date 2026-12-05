"""Command-line entry point.

    ops-agent scan [-n NAMESPACE] [--no-llm] [--apply] [--json]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import asdict

from . import collector, llm, remediation, rules
from .models import Diagnosis


def run(snapshots, use_llm: bool) -> list[Diagnosis]:
    results = []
    for snap in snapshots:
        diag = rules.diagnose(snap)
        if diag is None and use_llm:
            try:
                diag = llm.diagnose(snap)
            except Exception as exc:  # noqa: BLE001 - one bad pod should not stop the scan
                logging.warning("LLM diagnosis failed for %s: %s", snap.ref, exc)
        if diag is None:
            diag = Diagnosis(
                pod=snap.ref,
                issue=f"Unhealthy ({snap.waiting_reason or snap.phase})",
                likely_cause="Not enough signal to diagnose automatically.",
                severity=rules.Severity.MEDIUM,
                evidence=snap.events[-3:],
                manual_steps=["kubectl describe pod and kubectl logs --previous"],
                source="none",
            )
        results.append(diag)
    return results


def print_report(diags: list[Diagnosis], actions: dict[str, str]) -> None:
    if not diags:
        print("All pods healthy.")
        return
    for d in diags:
        print(f"\n[{d.severity.value.upper()}] {d.pod}  ({d.source})")
        print(f"  issue : {d.issue}")
        print(f"  cause : {d.likely_cause}")
        for e in d.evidence:
            print(f"  evid  : {e}")
        for s in d.manual_steps:
            print(f"  step  : {s}")
        if d.pod in actions:
            print(f"  action: {actions[d.pod]}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ops-agent", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    scan = sub.add_parser("scan", help="find unhealthy pods and diagnose them")
    scan.add_argument("-n", "--namespace", help="limit to one namespace")
    scan.add_argument("--no-llm", action="store_true", help="rules only, no API calls")
    scan.add_argument("--apply", action="store_true", help="execute allowlisted actions")
    scan.add_argument("--json", action="store_true", help="machine-readable output")
    scan.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)
    use_llm = not args.no_llm and bool(os.environ.get("ANTHROPIC_API_KEY"))

    diags = run(collector.collect(args.namespace), use_llm)

    actions: dict[str, str] = {}
    for d in diags:
        if d.suggested_action:
            try:
                actions[d.pod] = remediation.execute(d.suggested_action, apply=args.apply)
            except remediation.ActionRejected as exc:
                actions[d.pod] = f"[rejected] {exc}"

    if args.json:
        out = [asdict(d) | {"action_result": actions.get(d.pod)} for d in diags]
        print(json.dumps(out, indent=2, default=str))
    else:
        print_report(diags, actions)

    return 1 if any(d.severity.value == "high" for d in diags) else 0


if __name__ == "__main__":
    sys.exit(main())
