# builder-agent

Build assistant for the Fictitious Bank project (agentic-conference).

Shared workspace: `/app/data/hermes/studio/group-chat/default/mx3fyqad58fs2h`

## Status — 2026-12-01
- GitHub MCP: configured (`github: npx @modelcontextprotocol/server-github`, enabled)
- Workspace scaffold: API + RAG ingest + eval harness + Helm/OpenShift (pending scope confirmation)
- Last verified commit: `8f43de2` → updated via builder-agent MCP push test

## Deploying this from scratch

`skills/builder-agent-cluster-setup/` is the verified runbook for standing the
whole stack up on a fresh OpenShift cluster: Mattermost operator + Mattermost,
the Hermes agent with the Ekko Studio sidecar, the three MCP servers
(excalidraw / github / openshift), and the git-synced skills+memories from the
agent-skills repo. It was written while migrating sandbox2308 -> sandbox3412 and
amended each time something broke, so `references/gotchas.md` is the real list
of traps (SCC/anyuid, HERMES_HOME ownership, Chromium flags, approval modes).

Kept in SKILL.md form so Hermes can load it directly if this repo is ever
mounted or added as a skills tap.

## Usage
1. Confirm scope (audience + top 3–5 v1 use cases)
2. Scaffold in shared workspace
3. Push to `fed-aura-conference/fictitious-bank-assistant`

> Updated by builder-agent — MCP write verification 2026-12-01.

---
*Attribution: pushed via PAT `RHRolun`; co-authored by `builder-agent <builder-agent@hermes.local>` — see commit trailer for bot attribution.*
