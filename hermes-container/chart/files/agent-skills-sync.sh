#!/usr/bin/env bash
# Push Hermes' learned state to the agent-skills git repo.
#
# Invoked two ways, both with the same effect:
#   * as a Hermes shell hook (config.yaml `hooks:`) on on_skill_lifecycle,
#     post_curator_run and on_session_end -- Hermes pipes a JSON payload on stdin
#     and expects nothing back; we drain stdin and print nothing.
#   * every N seconds by the agent-skills-sync sidecar, as a safety net.
#
# $HERMES_HOME/skills, memories and kanban/attachments are SYMLINKS into the
# clone at $HERMES_HOME/agent-skills (see the deployment initContainer), so
# there is nothing to copy: Hermes already writes into the working tree.
# kanban.db and Studio's config.json are live files owned by other processes,
# so they are snapshotted into the repo rather than linked.
#
# Never prints the token. Serialised with flock so a hook and the sidecar
# cannot race each other on the same working tree.
set -uo pipefail
# Read the hook payload (JSON on stdin; empty when run by the sidecar) and pull
# hook_event_name out of it for the commit message. Never echoed back.
PAYLOAD="$(cat 2>/dev/null || true)"
HOOK_EVENT="${HOOK_EVENT:-$(printf '%s' "$PAYLOAD" | python3 -c 'import json,sys; print((json.loads(sys.stdin.read() or "{}") or {}).get("hook_event_name",""))' 2>/dev/null)}"
HOOK_EVENT="${HOOK_EVENT:-sidecar}"
HERMES_HOME="${HERMES_HOME:-/app/data/hermes}"
REPO="$HERMES_HOME/agent-skills"
LOG="$HERMES_HOME/logs/agent-skills-sync.log"
LOCK="$HERMES_HOME/.agent-skills-sync.lock"
mkdir -p "$(dirname "$LOG")"
log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >>"$LOG"; }
[ -d "$REPO/.git" ] || { log "skip: no clone at $REPO"; exit 0; }
[ -n "${AGENT_SKILLS_GIT_TOKEN:-}" ] || { log "skip: AGENT_SKILLS_GIT_TOKEN unset"; exit 0; }
exec 9>"$LOCK"; flock -w 120 9 || { log "skip: lock busy"; exit 0; }
cd "$REPO" || exit 0
# token supplied through a credential helper, never embedded in the remote URL
export GIT_CONFIG_COUNT=3
export GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0='!f(){ printf "username=x-access-token\npassword=%s\n" "$AGENT_SKILLS_GIT_TOKEN"; }; f'
export GIT_CONFIG_KEY_1=safe.directory GIT_CONFIG_VALUE_1="$REPO"
export GIT_CONFIG_KEY_2=pull.rebase GIT_CONFIG_VALUE_2=true
export GIT_AUTHOR_NAME="${AGENT_SKILLS_GIT_NAME:-builder-agent}" GIT_AUTHOR_EMAIL="${AGENT_SKILLS_GIT_EMAIL:-builder-agent@users.noreply.github.com}"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
# snapshots of live files (consistent copies; the originals stay where their owners expect them)
if [ -f "$HERMES_HOME/kanban.db" ]; then
  # Only replace the snapshot when the logical content changed: a raw backup is
  # byte-different on every run (page headers, WAL checkpoints) and would
  # otherwise produce a "kanban" commit every sidecar interval.
  python3 - "$HERMES_HOME/kanban.db" "$REPO/kanban/kanban.db" <<'PY' 2>>"$LOG" || log "warn: kanban snapshot failed"
import sqlite3, sys, pathlib, hashlib, os
live, snap = sys.argv[1], sys.argv[2]
pathlib.Path(snap).parent.mkdir(parents=True, exist_ok=True)
def digest(path):
    if not os.path.exists(path): return None
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True); h = hashlib.sha256()
    for line in c.iterdump(): h.update(line.encode())
    c.close(); return h.hexdigest()
if digest(live) != digest(snap):
    src = sqlite3.connect(f"file:{live}?mode=ro", uri=True); dst = sqlite3.connect(snap + ".tmp")
    src.backup(dst); dst.close(); src.close(); os.replace(snap + ".tmp", snap)
PY
fi
if [ -f "$HERMES_HOME/studio/.ekko/config/config.json" ]; then
  mkdir -p "$REPO/studio" && cp -f "$HERMES_HOME/studio/.ekko/config/config.json" "$REPO/studio/config.json"
fi
git add -A >>"$LOG" 2>&1
if git diff --cached --quiet; then log "nothing to commit"; exit 0; fi
summary="$(git diff --cached --name-only | sed 's|/.*||' | sort -u | tr '\n' ' ')"
git commit -q -m "sync(${HOOK_EVENT}): ${summary% }" \
  -m "Automated push from the builder-agent pod $(hostname)." >>"$LOG" 2>&1 || { log "commit failed"; exit 0; }
git pull -q --rebase origin "${AGENT_SKILLS_BRANCH:-main}" >>"$LOG" 2>&1 || log "warn: rebase failed, pushing anyway"
if git push -q origin "HEAD:${AGENT_SKILLS_BRANCH:-main}" >>"$LOG" 2>&1; then log "pushed: $summary"; else log "push FAILED"; fi
exit 0
