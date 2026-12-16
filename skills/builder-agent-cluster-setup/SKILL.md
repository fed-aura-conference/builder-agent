---
name: builder-agent-cluster-setup
description: Stand up the complete builder-agent stack (Mattermost operator + Mattermost, Hermes agent + Ekko Studio sidecar, three MCP servers, git-synced skills/memories) on a fresh OpenShift cluster, verified identical to an existing one. Use when migrating to a new cluster, rebuilding after a sandbox expires, or onboarding a second environment.
---

# builder-agent cluster setup

Reproduces the builder-agent environment from scratch on an OpenShift cluster and
proves it matches a reference cluster. Everything below was executed end to end on
2026-12-02 (cluster `sandbox2308` -> `sandbox3412`); timings and gotchas are real.

Sources of truth:
- Helm chart: `fed-aura-conference/builder-agent/hermes-container/chart` (+ gitignored `values.local.yaml`)
- Mattermost chart: `fed-aura-conference/builder-agent/mattermost/mattermost-ocp`
- Learned state (skills, memories, journey, kanban attachments): `github.com/fed-aura-conference/agent-skills`

## Procedure (summary — details in references/runbook.md)

1. **Login** with `oc login --insecure-skip-tls-verify=true --token=... --server=...`
   (sandbox clusters use a self-signed CA). Helm reads the same kubeconfig; pass
   `--kube-context <ctx>` on every helm command when more than one cluster is logged in.
2. **Facts**: OCP version >= 4.14 (the chart pins the SCC with
   `openshift.io/required-scc`), default StorageClass, apps domain
   (`oc get ingresses.config/cluster -o jsonpath='{.spec.domain}'`), amd64 nodes.
3. **Mattermost operator**: `helm install mattermost-operator mattermost/mattermost-operator
   --version 1.0.5 -n mattermost-operator --create-namespace` (repo `https://helm.mattermost.com`).
   The operator is NOT in OperatorHub on sandbox clusters.
4. **Mattermost**: `helm install mattermost ./mattermost-ocp -n mattermost --create-namespace`
   with chart defaults. Ready in ~60 s; the Route host is auto-derived.
5. **builder-agent**: edit `values.local.yaml` -> `studio.routeHost` for the new domain,
   blank `envSecret.mattermostToken`/`mattermostHomeChannel`; then
   `oc create ns builder-agent && helm upgrade --install builder-agent chart -n builder-agent
   -f chart/values.yaml -f chart/values.local.yaml`.
   The initContainer clones agent-skills onto the fresh PVC and symlinks skills/,
   memories/ and kanban/attachments into it — the Learning Journey comes back with them.
6. **Mattermost bot** (manual, UI): first signup = system admin; create a team; System
   Console -> Integrations -> Bot Accounts -> add `builder-agent` (role Member); add it to the
   team and `/invite @builder-agent` in channels; put token + channel id in
   `values.local.yaml`; `helm upgrade`. Hooks/checksums roll the pod automatically.
7. **Codex coding agent** (manual, UI — runbook 4d): the chart already persists the
   Codex install on the PVC, sets `CODEX_HOME`, and renders the `mcpServers` block
   into `$CODEX_HOME/config.toml` so Codex gets the same MCPs as Hermes. Which
   coding agents exist in a room is Studio runtime state, so add `codex` in the UI
   (provider `openai-api`, apiMode `codex_responses`, same model as the hermes agent).
8. **MLflow tracing** (optional, on by default): the agent exports one MLflow
   trace per turn to the in-cluster RHOAI MLflow. Nothing to install — it is four shell hooks and a script in the chart — but two facts must match the cluster, so
   read them off it rather than trusting `values.yaml`:
   `oc get mlflow mlflow -n redhat-ods-applications -o jsonpath='{.status.address.url}'`
   gives the REST base (ends `/mlflow`); the OTLP endpoint is `/v1/traces` at the
   same host *without* that prefix. A workspace maps 1:1 to a namespace, so
   `mlflowTracing.workspace` must be a namespace that exists (`builder-agent`).
   The experiment (`builder_agent`) is created on first export. If the cluster has
   no MLflow, set `mlflowTracing.enabled: false` — the chart is the only thing that
   has to change.
9. **Verify** (references/verification.md): journey node count, MCP tool counts
   (excalidraw 7 / github 26 / openshift 79), `chromium_executable()`, Mattermost svc
   ping, sync log, and the parity diff against the reference cluster.

## Hard rules

- **One git writer.** Scale the old cluster's `builder-agent` Deployment to 0 before
  the new one starts pushing; `.usage.json` and `kanban.db` conflict otherwise.
- **Never put secrets in `values.yaml`.** They live in gitignored `values.local.yaml`.
- Studio-owned state (`$HERMES_HOME/studio/*.db`, provider pool, Learning Journey UI
  prefs, admin password) is NOT in git; a new PVC resets Studio to `admin`/`123456`
  and re-imports the model from the chart. Copy `hermes-web-ui.db` with `oc cp` if needed.

See `references/runbook.md` for exact commands and `references/gotchas.md` for every
failure met while building this.
