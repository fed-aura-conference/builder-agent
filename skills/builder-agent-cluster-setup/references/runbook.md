# Runbook: exact commands (as run 2026-12-02, cluster 1 -> cluster 2)

Shell assumptions: Linux/WSL, `oc` = Windows `oc.exe` wrapper, Linux `helm`.
Helm reads the WINDOWS kubeconfig: `export KUBECONFIG=/mnt/c/Users/<you>/.kube/config`.

## 0. Login and context
```bash
oc login --insecure-skip-tls-verify=true --token=sha256~... --server=https://api.ocp.<id>.sandbox<nnnn>.opentlc.com:6443
CTX=$(oc config current-context)       # e.g. default/api-ocp-d5xn7-sandbox3412-opentlc-com:6443/admin
oc --context=$CTX whoami               # expect: admin
```
Facts to capture:
```bash
oc --context=$CTX get clusterversion version -o jsonpath='{.status.desired.version}'   # >= 4.14
oc --context=$CTX get ingresses.config/cluster -o jsonpath='{.spec.domain}'            # apps domain
oc --context=$CTX get sc                                                              # gp3-csi default
```

## 1. Mattermost operator (Helm, not OperatorHub)
```bash
helm repo add mattermost https://helm.mattermost.com && helm repo update mattermost
helm install mattermost-operator mattermost/mattermost-operator --version 1.0.5 \
  -n mattermost-operator --create-namespace --kube-context $CTX --wait --timeout 5m
oc --context=$CTX get crd mattermosts.installation.mattermost.com   # must exist before step 2
```

## 2. Mattermost (chart defaults, Team Edition 11.8.4, bundled PostgreSQL 15)
```bash
cd builder-agent/mattermost
helm install mattermost mattermost-ocp -n mattermost --create-namespace --kube-context $CTX
oc --context=$CTX get mattermost -n mattermost -o jsonpath='{.items[0].status.state}'   # stable (~60 s)
oc --context=$CTX get route -n mattermost        # mattermost-mattermost.<apps-domain>
```
In-cluster URL for Hermes: `http://mattermost.mattermost.svc.cluster.local:8065`.

## 3. builder-agent
Edit `chart/values.local.yaml`:
- `studio.routeHost: builder-agent-studio.<apps-domain>`
- `envSecret.mattermostToken: ""` and `mattermostHomeChannel: ""` (until step 4)
- keep `llm.*`, `agentSkills.gitToken`, `mcpServers.github` as they are.
```bash
cd builder-agent/hermes-container
oc --context=$CTX create namespace builder-agent
helm upgrade --install builder-agent chart -n builder-agent --kube-context $CTX \
  -f chart/values.yaml -f chart/values.local.yaml
oc --context=$CTX rollout status deploy/builder-agent -n builder-agent --timeout=10m
POD=$(oc --context=$CTX get pod -n builder-agent -l app=builder-agent --sort-by=.metadata.creationTimestamp -o name | tail -1)
oc --context=$CTX logs -n builder-agent $POD -c init-hermes | grep -E "WARN|->"   # 3 symlinks, no WARN
```

## 4. Mattermost bot (UI)
1. Open `https://mattermost-mattermost.<apps-domain>`; the FIRST account created is system admin.
2. Create a team. System Console -> Integrations -> Bot Accounts -> Enable, Add Bot Account
   (`builder-agent`, role **Member**; copy the token — shown once).
3. Add the bot to the team; in each channel: `/invite @builder-agent`.
4. Channel ID: channel menu -> View Info. Put token + id in `values.local.yaml`, then
   `helm upgrade ...` (same command as step 3). Checksum annotations roll the pod.
5. Gateway log should show `✓ mattermost connected`.

## 4b. Studio approval prompts ("accept this execution?")
Ekko Studio has its OWN approval gate (`tools.approvals.enabled` in
`$HERMES_HOME/studio/.ekko/config/config.json`), independent of Hermes'
`approvals.mode`. The chart manages it: `studioSettings.approvalsEnabled: false`
and `studioSettings.codeExecMaxToolCalls: 500` in `values.yaml`; the initContainer
creates/patches only those keys (Studio deep-merges the rest from defaults). A
change rolls the pod; verify with:
```bash
oc exec ... -c ekko-studio -- python3 -c 'import json;print(json.load(open("/app/data/hermes/studio/.ekko/config/config.json"))["tools"]["approvals"])'
```

## 4c. Turn off every approval prompt (if that is the intent)
Three independent gates, all now in the chart:
```yaml
extraConfig.approvals: {mode: "off", cron_mode: approve, single_query_mode: approve, unattended_mode: approve}
extraConfig.command_allowlist: [execute_code, script execution via -e/-c flag, script execution via heredoc]
studioSettings.approvalsEnabled: false        # Studio's own gate
```
Verify from the agent container:
```bash
hermes config get approvals.mode            # off
python3 -c 'import sys;sys.path.insert(0,"/opt/hermes/src");from tools.approval import check_execute_code_guard;print(check_execute_code_guard("print(1)","local"))'   # {'approved': True}
```

## 4d. Codex coding agent in Ekko Studio
The chart carries the plumbing (`codingAgents` in `values.yaml`): the Codex
install dir is backed by a PVC subPath so it survives restarts, `CODEX_HOME`
points at `/app/data/hermes/codex`, and the initContainer renders the chart's
`mcpServers` block into `$CODEX_HOME/config.toml` so Codex gets the same MCP
servers as Hermes.

The agent ITSELF is added in the UI (Studio runtime state, see gotchas):
Studio -> room -> add agent -> `codex`, mode `scoped`, provider `openai-api`,
the same model as the hermes agent, apiMode `codex_responses`,
reasoningEffort `high`. First add downloads the CLI (~400MB) into the install
dir; because that dir is now the PVC, the download happens once per cluster.

Verify:
```bash
oc exec ... -c ekko-studio -- sh -c 'codex --version; codex mcp list'
# codex-cli 0.174.0 ; github + openshift (stdio) and excalidraw (http), all "enabled"
```

## 4e. Claude Code coding agent (the one that can use MCP)
Add it in the UI the same way as Codex (runbook 4d); the chart already writes
`/app/.claude/mcp.json` from the shared `mcpServers` block and keeps
`/app/.claude` on the PVC. Verify without spending a model call:
```bash
oc exec ... -c ekko-studio -- sh -c 'export HOME=/tmp/h; mkdir -p $HOME; cd $HOME
  python3 -c "import json,subprocess;[subprocess.run([\"claude\",\"mcp\",\"add-json\",\"--scope\",\"user\",n,json.dumps(c)]) for n,c in json.load(open(\"/app/.claude/mcp.json\"))[\"mcpServers\"].items()]"
  claude mcp list'
# excalidraw / github / openshift -> all "✔ Connected"
```
Prefer Claude over Codex for anything MCP-dependent on this endpoint (gotchas).

## 5. Verification — see verification.md

## 6. Decommission the old cluster's writer
```bash
oc --context=$OLD_CTX scale deploy/builder-agent -n builder-agent --replicas=0
```
