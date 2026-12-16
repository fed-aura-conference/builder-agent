# Verification checklist

Run from the agent container (`-c hermes-agent`):
```bash
hermes status                     # Model set, Gateway running, Platforms: Mattermost (after bot)
hermes journey --json --no-color | python3 -c 'import json,sys; print(len(json.load(sys.stdin)["nodes"]))'   # == reference cluster
ls /app/data/hermes/skills | grep -vc '^\.'       # == reference cluster
readlink /app/data/hermes/skills /app/data/hermes/memories /app/data/hermes/kanban/attachments   # relative links into agent-skills/
python3 -c 'from hermes_cli.browser_runtime import chromium_executable; print(chromium_executable())'   # /opt/chrome-linux64/chrome
curl -s -o /dev/null -w '%{http_code}\n' http://mattermost.mattermost.svc.cluster.local:8065/api/v4/system/ping   # 200
tail /app/data/hermes/logs/agent-skills-sync.log   # "pushed:" / "nothing to commit"
```
Gateway log (`oc logs ... -c hermes-agent`) must contain:
```
MCP server 'excalidraw' (HTTP): registered 7 tool(s)
MCP server 'github' (stdio): registered 26 tool(s)
MCP server 'openshift' (stdio): registered 79 tool(s)
```
Studio: `https://builder-agent-studio.<apps-domain>/health` -> `"version":"2026.9.24"`, `"gateway":"running"`.

## Parity against the reference cluster
```bash
helm get values --all builder-agent -n builder-agent --kube-context $OLD > c1.yaml
helm get values --all builder-agent -n builder-agent --kube-context $NEW > c2.yaml
diff c1.yaml c2.yaml        # ONLY routeHost, mattermostToken, mattermostHomeChannel may differ
helm get manifest ... | grep -vE "sandbox<old>|sandbox<new>|MATTERMOST_TOKEN|MATTERMOST_HOME_CHANNEL|checksum/"  # diff -> identical
```

## Codex coding agent
```bash
oc exec -n builder-agent $POD -c ekko-studio -- sh -c 'echo $CODEX_HOME; command -v codex; codex --version; codex mcp list'
```
Expect `CODEX_HOME=/app/.codex`, the binary under
`/app/.hermes/studio/coding-agent/npm/bin/codex` (that path is a PVC subPath
mount), and the same three MCP servers Hermes has — `github`, `openshift`,
`excalidraw` — all `enabled`. Studio's own `ekko-studio-*` servers are added
per run and are expected on top of these.

`codex mcp list` alone is NOT sufficient — it proves only that the CLI can read
its own config. Check the file Studio actually reads, and that the servers reach
a run:
```bash
oc exec ... -c ekko-studio -- grep '^\[mcp_servers' /app/.codex/config.toml
# then, after one Codex message in Studio:
oc exec ... -c ekko-studio -- sh -c 'grep "^\[mcp_servers" "$(find /app/data/hermes/studio/providers -name config.toml -printf "%T@ %p\n" | sort -rn | head -1 | cut -d" " -f2-)"'
# expect github/openshift/excalidraw AND the five ekko-studio-* servers
```
They also appear in the UI under Agent Manager -> Codex -> MCP.

## MLflow tracing

```bash
oc exec -n builder-agent deploy/builder-agent -c hermes-agent -- \
  /opt/hermes/venv/bin/hermes hooks list | grep -c /etc/mlflow-trace/trace.py   # 4
oc exec -n builder-agent deploy/builder-agent -c hermes-agent -- \
  /opt/hermes/venv/bin/hermes -z "Reply with exactly: pong"                     # one real turn
```
Then list the traces (the token, the service CA and the workspace header are all
required — RHOAI MLflow answers 400 "Workspace context is required" without the
last one):
```bash
oc exec -n builder-agent deploy/builder-agent -c hermes-agent -- /opt/hermes/venv/bin/python -c '
import json, ssl, urllib.request
tok = open("/var/run/secrets/kubernetes.io/serviceaccount/token").read().strip()
ctx = ssl.create_default_context(cafile="/var/run/secrets/kubernetes.io/serviceaccount/service-ca.crt")
base = "https://mlflow.redhat-ods-applications.svc:8443/mlflow"
h = {"Authorization": "Bearer " + tok, "Content-Type": "application/json", "x-mlflow-workspace": "builder-agent"}
body = {"locations": [{"type": "MLFLOW_EXPERIMENT", "mlflow_experiment": {"experiment_id": "1"}}], "max_results": 3}
r = urllib.request.Request(base + "/api/3.0/mlflow/traces/search", data=json.dumps(body).encode(), headers=h)
for t in json.load(urllib.request.urlopen(r, context=ctx))["traces"]:
    i = t.get("trace_info", t)
    print(i["request_time"], i["trace_id"], i.get("request_preview"), "->", i.get("response_preview"))'
```
The newest row must be the `pong` turn. Its spans (root `turn`, one `LLM` child
per provider call, one `TOOL` child per tool call) come back from
`/ajax-api/2.0/mlflow/get-trace-artifact?request_id=<trace_id>` — the `/data` and
`/spans` routes do not exist on this server.

In the UI: `https://rh-ai.<apps-domain>/mlflow` -> workspace `builder-agent` ->
experiment `builder_agent` -> Traces.
