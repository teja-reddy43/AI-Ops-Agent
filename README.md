# k8s-ai-ops-agent

A small command-line agent that finds unhealthy pods in a Kubernetes cluster, explains what is wrong, and proposes fixes that are checked against a strict allowlist before anything runs.

It combines two kinds of diagnosis:

1. **Deterministic rules** for the failures I see most often in production: OOMKilled, ImagePullBackOff, missing Secrets or ConfigMaps, unschedulable pods and crash loops caused by unreachable dependencies.
2. **An LLM (Claude)** for the pods the rules cannot explain. It reads the pod status, recent events and previous container logs, and answers in structured JSON.

Rules always run first, so the agent stays predictable, fast and cheap, and still works with no API key at all.

## Why I built it

Most of my day-to-day troubleshooting on Kubernetes and OpenShift follows the same loop: `kubectl get pods`, `describe`, `logs --previous`, read the events, guess, fix. This project automates that loop. More importantly, it explores a question I care about: **when is it safe to let software fix infrastructure on its own?** The answer here is a narrow, explicit safety model rather than trusting whatever a model suggests.

## How it works

```mermaid
flowchart LR
    K[(Kubernetes API)] -->|pods, events, logs| C[collector<br/>read-only]
    C --> R{rules match?}
    R -- yes --> D[Diagnosis]
    R -- no --> L[LLM diagnosis<br/>JSON only] --> D
    D --> G{allowlist +<br/>guardrails}
    G -- rejected --> X[report only]
    G -- allowed --> M{--apply?}
    M -- no --> DR[dry-run report]
    M -- yes --> P[patch Deployment]
```

## Safety model

| Guardrail | What it does |
| --- | --- |
| Dry run by default | Nothing changes unless you pass `--apply` |
| Action allowlist | Only `rollout_restart` and `scale` can ever run, whatever the rules or the LLM propose |
| Owner resolution | Actions target the pod's real Deployment (Pod → ReplicaSet → Deployment), never a name taken from model output |
| Protected namespaces | `kube-system`, `kube-public` and `kube-node-lease` are never touched |
| Bounded scaling | Replicas must be an integer from 1 to 10 |
| Least-privilege RBAC | Scanning needs read-only access; `patch` on Deployments is a separate, optional role |

## Quick start

```bash
pip install -e ".[dev]"

# rules only, no API calls, against your current kubeconfig context
ops-agent scan --no-llm

# rules + LLM for anything the rules can't explain
export ANTHROPIC_API_KEY=...
ops-agent scan -n shop

# actually apply allowlisted fixes
ops-agent scan -n shop --apply

# JSON for piping into other tools
ops-agent scan --json
```

Example output:

```
[HIGH] shop/api-7d9f-abc  (rules)
  issue : Container crash-looping (6 restarts)
  cause : App cannot reach a dependency (database, API or DNS).
  evid  : psycopg2.OperationalError: connection refused
  step  : Check the previous container logs: kubectl logs --previous
  action: [dry-run] would rollout_restart shop/api

[HIGH] shop/worker-5c6b-xyz  (rules)
  issue : Container killed for exceeding its memory limit (OOMKilled)
  cause : Memory limit too low for the workload, or a memory leak.
  step  : Raise resources.limits.memory in the manifest, or profile the app for a leak
```

The exit code is `1` when any high-severity issue is found, so the agent can gate a pipeline or alert from a CronJob.

## Running in the cluster

`deploy/` contains a hardened CronJob (non-root, read-only root filesystem, all capabilities dropped) that scans every 15 minutes in dry-run mode, plus the RBAC it needs:

```bash
kubectl apply -f deploy/rbac.yaml
kubectl -n ops-agent create secret generic ops-agent-llm --from-literal=ANTHROPIC_API_KEY=...
kubectl apply -f deploy/cronjob.yaml
```

The image is built, pushed to GHCR and scanned with Trivy by GitHub Actions on every push to `main`.

## Project layout

```
ops_agent/
├── collector.py    # read-only snapshot of unhealthy pods, events and log tails
├── rules.py        # deterministic diagnosis for common failure patterns
├── llm.py          # Claude prompt, JSON parsing, owner-safe action mapping
├── remediation.py  # allowlist, guardrails, dry-run and apply
├── models.py       # PodSnapshot, Diagnosis, Action
└── cli.py          # `ops-agent scan`
tests/              # rules, guardrails and LLM-parsing tests (no cluster needed)
deploy/             # RBAC and CronJob manifests
```

## Testing

```bash
pytest -q
ruff check .
```

The tests cover every rule, every guardrail and the LLM response parser using fixtures, so they run without a cluster or an API key.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | unset | Enables LLM diagnosis; without it the agent runs rules only |
| `OPS_AGENT_MODEL` | `claude-sonnet-5-5` | Model used for LLM diagnosis |

## Roadmap

- [ ] Read firing alerts from Prometheus Alertmanager as an extra trigger
- [ ] Track whether an applied fix actually made the pod healthy, and back off if not
- [ ] Rate-limit actions per Deployment so a flapping workload is not restarted repeatedly

## License

MIT
