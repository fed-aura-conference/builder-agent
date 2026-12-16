#!/opt/hermes/venv/bin/python
"""Export Hermes turns to MLflow as OpenTelemetry traces.

Wired in as Hermes *shell hooks* (config.yaml `hooks:`), so Hermes runs this
once per event with the event payload on stdin and reads a JSON directive on
stdout. Every event is an observer event here: we always print `{}` and always
exit 0, so a broken exporter can never block a tool call or fail a turn.

Why hooks rather than the `hermes_otel` catalog plugin: that plugin pip-installs
the OpenTelemetry SDK into the Hermes venv on first use, and in this deployment
/opt/hermes/venv is baked into the image and read-only at runtime, so the
install fails at pod start. MLflow's OTLP endpoint accepts plain OTLP/JSON, so
the SDK buys us nothing here — stdlib urllib is enough.

One MLflow trace per *turn*:

    turn  (root, from post_llm_call: user message in, assistant response out)
    ├── llm   (post_api_request: model, provider, token usage, duration)
    └── tool  (post_tool_call: args, result, duration, status)

The child events fire before the root does and each one is its own process, so
children are appended to a per-turn buffer file and the whole trace is POSTed
as one batch when post_llm_call closes the turn. That also keeps the hot path
cheap: only the last event of a turn does any network I/O.

Configuration is entirely by environment (see the chart's mlflowTracing block).
With MLFLOW_TRACE_ENDPOINT unset the script is a no-op, which is what makes it
safe to declare the hooks unconditionally.
"""

from __future__ import annotations

import hashlib
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ENDPOINT = os.environ.get("MLFLOW_TRACE_ENDPOINT", "").rstrip("/")
TRACKING = os.environ.get("MLFLOW_TRACE_TRACKING_URI", "").rstrip("/")
WORKSPACE = os.environ.get("MLFLOW_TRACE_WORKSPACE", "")
EXPERIMENT = os.environ.get("MLFLOW_TRACE_EXPERIMENT", "builder_agent")
SERVICE_NAME = os.environ.get("MLFLOW_TRACE_SERVICE_NAME", "builder-agent")
CA_FILE = os.environ.get(
    "MLFLOW_TRACE_CA_FILE", "/var/run/secrets/kubernetes.io/serviceaccount/service-ca.crt"
)
TOKEN_FILE = os.environ.get(
    "MLFLOW_TRACE_TOKEN_FILE", "/var/run/secrets/kubernetes.io/serviceaccount/token"
)
BUFFER_DIR = os.environ.get("MLFLOW_TRACE_BUFFER_DIR", "/tmp/mlflow-trace")
# Prompts, tool arguments and tool output go to MLflow in full up to this many
# characters each. Lower it to keep payloads small; 0 sends no content at all.
MAX_CHARS = int(os.environ.get("MLFLOW_TRACE_MAX_CHARS", "4000") or 0)
TIMEOUT = float(os.environ.get("MLFLOW_TRACE_HTTP_TIMEOUT", "10"))
# Buffers for turns that never finalized (an interrupted turn emits no
# post_llm_call) would otherwise accumulate for the life of the container.
BUFFER_TTL_SECONDS = 2 * 60 * 60


# ── plumbing ────────────────────────────────────────────────────────────────

def _token() -> str:
    # Read on every call: the projected ServiceAccount token is rotated by the
    # kubelet roughly hourly, so anything cached in a variable goes stale.
    with open(TOKEN_FILE, encoding="utf-8") as handle:
        return handle.read().strip()


def _request(url: str, payload: dict | None, *, method: str = "POST") -> dict:
    headers = {
        "Authorization": "Bearer " + _token(),
        "Content-Type": "application/json",
    }
    if WORKSPACE:
        # RHOAI MLflow is multi-tenant: a workspace maps 1:1 to a namespace and
        # every API call needs one named, or it answers 400 "Workspace context
        # is required for this request."
        headers["x-mlflow-workspace"] = WORKSPACE
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    context = ssl.create_default_context(cafile=CA_FILE) if CA_FILE else None
    with urllib.request.urlopen(request, timeout=TIMEOUT, context=context) as response:
        body = response.read().decode() or "{}"
    return json.loads(body or "{}")


def _experiment_id() -> str:
    """Resolve the experiment by NAME, creating it when it does not exist yet.

    Experiment ids are assigned per tracking server, so nothing portable can
    pin one. Resolving by name means a fresh cluster gets the same experiment
    without a separate bootstrap step. The answer is cached per container.
    """
    cache = os.path.join(BUFFER_DIR, "experiment-id")
    try:
        with open(cache, encoding="utf-8") as handle:
            cached = handle.read().strip()
        if cached:
            return cached
    except OSError:
        pass

    url = TRACKING + "/api/2.0/mlflow/experiments"
    try:
        found = _request(
            url + "/get-by-name?experiment_name=" + urllib.parse.quote(EXPERIMENT),
            None,
            method="GET",
        )
        experiment_id = found["experiment"]["experiment_id"]
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        try:
            experiment_id = _request(url + "/create", {"name": EXPERIMENT})["experiment_id"]
        except urllib.error.HTTPError as created:
            # Lost a race with another hook process: read back what it made.
            if created.code != 400:
                raise
            found = _request(
                url + "/get-by-name?experiment_name=" + urllib.parse.quote(EXPERIMENT),
                None,
                method="GET",
            )
            experiment_id = found["experiment"]["experiment_id"]

    try:
        with open(cache, "w", encoding="utf-8") as handle:
            handle.write(experiment_id)
    except OSError:
        pass
    return experiment_id


# ── span building ───────────────────────────────────────────────────────────

def _ids(seed: str, width: int) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()[:width]


def _clip(value) -> str:
    if value is None:
        return ""
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    if MAX_CHARS and len(text) > MAX_CHARS:
        return text[:MAX_CHARS] + "…[clipped]"
    return text if MAX_CHARS else ""


def _now_ns() -> int:
    return time.time_ns()


def _epoch_ns(value) -> int | None:
    """Best-effort timestamp parse: Hermes sends epoch seconds or ISO-8601."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value * 1_000_000_000)
    try:
        from datetime import datetime

        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return int(parsed.timestamp() * 1_000_000_000)
    except Exception:
        return None


def _attributes(pairs: dict) -> list:
    out = []
    for key, value in pairs.items():
        if value is None or value == "":
            continue
        if isinstance(value, bool):
            out.append({"key": key, "value": {"boolValue": value}})
        elif isinstance(value, int):
            out.append({"key": key, "value": {"intValue": str(value)}})
        elif isinstance(value, float):
            out.append({"key": key, "value": {"doubleValue": value}})
        else:
            out.append({"key": key, "value": {"stringValue": str(value)}})
    return out


def _span(name, span_id, parent_id, start_ns, end_ns, trace_id, attributes, error=None) -> dict:
    span = {
        "traceId": trace_id,
        "spanId": span_id,
        "name": name,
        "kind": 1,
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(end_ns),
        "attributes": _attributes(attributes),
        "status": {"code": 2, "message": str(error)[:400]} if error else {},
    }
    if parent_id:
        span["parentSpanId"] = parent_id
    return span


# ── buffering ───────────────────────────────────────────────────────────────

def _buffer_path(turn_id: str) -> str:
    return os.path.join(BUFFER_DIR, _ids(turn_id, 32) + ".jsonl")


def _buffer(turn_id: str, record: dict) -> None:
    os.makedirs(BUFFER_DIR, exist_ok=True)
    with open(_buffer_path(turn_id), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, default=str) + "\n")


def _drain(turn_id: str) -> list:
    path = _buffer_path(turn_id)
    records = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    try:
                        records.append(json.loads(line))
                    except ValueError:
                        continue
        os.unlink(path)
    except OSError:
        pass
    return records


def _prune() -> None:
    cutoff = time.time() - BUFFER_TTL_SECONDS
    try:
        for name in os.listdir(BUFFER_DIR):
            if not name.endswith(".jsonl"):
                continue
            path = os.path.join(BUFFER_DIR, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    os.unlink(path)
            except OSError:
                continue
    except OSError:
        pass


# ── events ──────────────────────────────────────────────────────────────────

def on_tool_call(payload: dict) -> None:
    turn_id = payload.get("turn_id") or payload.get("session_id")
    if not turn_id:
        return
    end_ns = _now_ns()
    duration_ms = payload.get("duration_ms") or 0
    _buffer(turn_id, {
        "kind": "tool",
        "name": payload.get("tool_name") or "tool",
        "seed": payload.get("tool_call_id") or str(end_ns),
        "start_ns": end_ns - int(float(duration_ms) * 1_000_000),
        "end_ns": end_ns,
        "inputs": _clip(payload.get("args")),
        "outputs": _clip(payload.get("result")),
        "error": payload.get("error_message") if payload.get("status") != "success" else None,
        "attributes": {
            "tool.name": payload.get("tool_name"),
            "tool.status": payload.get("status"),
            "tool.error_type": payload.get("error_type"),
            "tool.duration_ms": duration_ms,
        },
    })


def on_api_request_start(payload: dict) -> None:
    """Buffer the prompt.

    `post_api_request` reports what came back but not what went out — the
    sanitized `request` is only on the pre event — so the LLM span's input has
    to be picked up here and merged in at flush time by api_request_id.
    """
    turn_id = payload.get("turn_id") or payload.get("session_id")
    request_id = payload.get("api_request_id")
    if not turn_id or not request_id:
        return
    _buffer(turn_id, {
        "kind": "llm_request",
        "seed": str(request_id),
        "inputs": _clip(payload.get("request") or payload.get("request_messages")),
    })


def on_api_request(payload: dict) -> None:
    turn_id = payload.get("turn_id") or payload.get("session_id")
    if not turn_id:
        return
    end_ns = _epoch_ns(payload.get("ended_at")) or _now_ns()
    start_ns = _epoch_ns(payload.get("started_at"))
    if start_ns is None:
        start_ns = end_ns - int(float(payload.get("api_duration") or 0) * 1_000_000_000)
    usage = payload.get("usage") or {}
    _buffer(turn_id, {
        "kind": "llm",
        "name": str(payload.get("model") or "llm"),
        "seed": str(payload.get("api_request_id") or end_ns),
        "start_ns": start_ns,
        "end_ns": end_ns,
        "inputs": _clip(payload.get("request")),
        "outputs": _clip(payload.get("response") or payload.get("assistant_message")),
        "error": payload.get("error"),
        "attributes": {
            "gen_ai.request.model": payload.get("model"),
            "gen_ai.system": payload.get("provider"),
            "gen_ai.response.model": payload.get("response_model"),
            "gen_ai.response.finish_reason": payload.get("finish_reason"),
            "gen_ai.usage.input_tokens": usage.get("prompt_tokens") or usage.get("input_tokens"),
            "gen_ai.usage.output_tokens": usage.get("completion_tokens") or usage.get("output_tokens"),
            "llm.api_mode": payload.get("api_mode"),
            "llm.retry_count": payload.get("retry_count"),
        },
    })


def on_turn_end(payload: dict) -> None:
    turn_id = payload.get("turn_id") or payload.get("session_id")
    if not turn_id:
        return
    buffered = _drain(turn_id)
    prompts = {
        record["seed"]: record.get("inputs", "")
        for record in buffered if record["kind"] == "llm_request"
    }
    children = [record for record in buffered if record["kind"] != "llm_request"]
    for child in children:
        if child["kind"] == "llm" and not child.get("inputs"):
            child["inputs"] = prompts.get(str(child["seed"]), "")
    trace_id = _ids("trace:" + str(turn_id), 32)
    root_id = _ids("root:" + str(turn_id), 16)
    end_ns = _now_ns()
    # The turn starts when its first child did. Clamped, because a child's
    # start is derived from timestamps the payload supplied: one bad parse
    # would otherwise stretch the turn across hours in the UI.
    start_ns = min([child["start_ns"] for child in children] or [end_ns])
    start_ns = min(max(start_ns, end_ns - 3600 * 1_000_000_000), end_ns)

    spans = [_span(
        "turn",
        root_id,
        None,
        start_ns,
        end_ns,
        trace_id,
        {
            "mlflow.spanType": "AGENT",
            "mlflow.spanInputs": json.dumps({"user_message": _clip(payload.get("user_message"))}),
            "mlflow.spanOutputs": json.dumps({"response": _clip(payload.get("assistant_response"))}),
            "hermes.session_id": payload.get("session_id"),
            "hermes.turn_id": payload.get("turn_id"),
            "hermes.task_id": payload.get("task_id"),
            "hermes.platform": payload.get("platform"),
            "hermes.model": payload.get("model"),
        },
    )]

    for child in sorted(children, key=lambda item: item["start_ns"]):
        attributes = dict(child.get("attributes") or {})
        attributes["mlflow.spanType"] = "LLM" if child["kind"] == "llm" else "TOOL"
        attributes["mlflow.spanInputs"] = json.dumps({"input": child.get("inputs", "")})
        attributes["mlflow.spanOutputs"] = json.dumps({"output": child.get("outputs", "")})
        spans.append(_span(
            child["name"],
            _ids(child["kind"] + ":" + str(child["seed"]), 16),
            root_id,
            child["start_ns"],
            child["end_ns"],
            trace_id,
            attributes,
            child.get("error"),
        ))

    body = {"resourceSpans": [{
        "resource": {"attributes": _attributes({
            "service.name": SERVICE_NAME,
            "deployment.environment.name": os.environ.get("MLFLOW_TRACE_ENVIRONMENT", "cluster"),
        })},
        "scopeSpans": [{"scope": {"name": "hermes-mlflow-trace"}, "spans": spans}],
    }]}

    headers = {
        "Authorization": "Bearer " + _token(),
        "Content-Type": "application/json",
        "x-mlflow-experiment-id": _experiment_id(),
    }
    if WORKSPACE:
        headers["x-mlflow-workspace"] = WORKSPACE
    request = urllib.request.Request(
        ENDPOINT, data=json.dumps(body).encode(), headers=headers, method="POST"
    )
    context = ssl.create_default_context(cafile=CA_FILE) if CA_FILE else None
    with urllib.request.urlopen(request, timeout=TIMEOUT, context=context) as response:
        response.read()
    _prune()


def _flatten(payload: dict) -> dict:
    """Shell hooks get a Claude-Code-shaped envelope, not the raw kwargs.

    Hermes pipes `{hook_event_name, tool_name, tool_input, session_id, cwd,
    profile, extra}`, where `extra` holds every event-specific field the hook
    table lists — turn_id, duration_ms, usage, user_message and the rest. Read
    the envelope as one flat dict so the handlers below can just name a field.
    """
    merged = {key: value for key, value in payload.items() if key != "extra"}
    merged.update(payload.get("extra") or {})
    if payload.get("tool_input") is not None:
        merged.setdefault("args", payload["tool_input"])
    return merged


HANDLERS = {
    "pre_api_request": on_api_request_start,
    "post_tool_call": on_tool_call,
    "post_api_request": on_api_request,
    "post_llm_call": on_turn_end,
}


def main() -> None:
    raw = sys.stdin.read()
    if not ENDPOINT or not TRACKING:
        return
    payload = json.loads(raw or "{}")
    event = payload.get("hook_event_name") or os.environ.get("HOOK_EVENT") or ""
    handler = HANDLERS.get(event)
    if handler:
        handler(_flatten(payload))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 — an exporter must never fail a turn
        print("mlflow-trace: " + type(error).__name__ + ": " + str(error)[:300], file=sys.stderr)
    # Hermes parses stdout as a hook directive; an empty object means "no-op".
    print("{}")
    sys.exit(0)
