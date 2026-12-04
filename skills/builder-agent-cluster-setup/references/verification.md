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
