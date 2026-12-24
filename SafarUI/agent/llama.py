#!/usr/bin/env python3
"""
[TEMP LOCAL LLM TEST] Safar — Tool-Calling Agent Harness (`agent/llama.py`)

Upgraded copy of `/llama.py` inside `/agent` with:
  - Dynamic Markdown harness loading (`system.md`, `skills.md`, `menu.md`, `safety.md`)
  - Native Ollama `/api/chat` tool/function calling (`tools` JSON schema)
  - Fallback parser for smaller models (`qwen2.5:3b`) that sometimes leak
    `<tool_call>{...}</tool_call>` or raw JSON tool calls inside `content`
  - Strict allowlist matching SafarUI's Zod UI Action Registry (`src/actions/uiActionRegistry.ts`)
  - Multi-step tool synthesis loop returning both natural `reply` text AND
    validated Safar `AgentEvent` objects (`events: [...]`) ready for `dispatchAgentEvent()`

Zero external pip dependencies — pure Python 3 standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

AGENT_DIR = Path(__file__).resolve().parent
HARNESS_FILES = ("system.md", "skills.md", "menu.md", "safety.md")

DEFAULT_HOST = os.getenv("SAFAR_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.getenv("SAFAR_PORT", "8000"))
DEFAULT_BACKEND = os.getenv("SAFAR_BACKEND", "ollama").strip().lower()
DEFAULT_MODEL = os.getenv("SAFAR_MODEL", "qwen2.5:3b").strip()
DEFAULT_OLLAMA_BASE = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
DEFAULT_OPENAI_URL = os.getenv(
    "SAFAR_MODEL_URL", "http://127.0.0.1:8080/v1/chat/completions"
).strip()
DEFAULT_API_KEY = os.getenv("SAFAR_MODEL_API_KEY", "").strip()
DEFAULT_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "SAFAR_CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:4173,http://localhost:4173",
    ).split(",")
    if origin.strip()
]

MAX_BODY_BYTES = 256 * 1024
MAX_HISTORY_TURNS = 8
MAX_TOOL_ROUNDS = 2
REQUEST_TIMEOUT_SECONDS = 90

# Tool schemas matching SafarUI's strict Zod UI Action Registry
SAFAR_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "setDestination",
            "description": "Set the active destination on Safar's canvas and map (use IDs from menu.md).",
            "parameters": {
                "type": "object",
                "properties": {
                    "destinationId": {
                        "type": ["string", "null"],
                        "enum": ["rishikesh", "landour", "jaipur", "kasol", "gokarna", "udaipur", None],
                        "description": "Destination ID from menu.md, or null to show comparison view.",
                    },
                    "phase": {
                        "type": "string",
                        "enum": ["conversation", "details", "discovery", "research", "decision", "itinerary", "journal"],
                    },
                    "view": {
                        "type": "string",
                        "enum": ["explore", "map", "itinerary", "journal"],
                    },
                    "reason": {"type": "string"},
                },
                "required": ["destinationId"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "updateTripDetails",
            "description": "Update origin, travellers count, month, days, budgetPerPerson, interests, dietary, or transport/stay.",
            "parameters": {
                "type": "object",
                "properties": {
                    "origin": {"type": "string"},
                    "travellers": {"type": "integer", "minimum": 1, "maximum": 20},
                    "month": {"type": "string"},
                    "days": {"type": "integer", "minimum": 1, "maximum": 30},
                    "budgetPerPerson": {"type": "number"},
                    "interests": {
                        "type": "array",
                        "items": {"type": "string", "enum": ["trek", "food", "adventure", "culture", "calm"]},
                    },
                    "transportMode": {"type": "string", "enum": ["bus", "train", "cab", "flight"]},
                    "stayStyle": {"type": "string", "enum": ["hostel", "guesthouse", "camp"]},
                    "dietary": {"type": "string"},
                    "accessibility": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "setCandidateDestinations",
            "description": "Show candidate destinations side-by-side when the traveller has not picked a city yet.",
            "parameters": {
                "type": "object",
                "properties": {
                    "destinationIds": {
                        "type": "array",
                        "items": {"type": "string", "enum": ["rishikesh", "landour", "jaipur", "kasol", "gokarna", "udaipur"]},
                    },
                    "budgetPerPerson": {"type": "number"},
                },
                "required": ["destinationIds"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "showTransportOptions",
            "description": "Select or refresh the active transport mode ticket pass (bus, train, cab, or flight).",
            "parameters": {
                "type": "object",
                "properties": {
                    "selectedMode": {"type": "string", "enum": ["bus", "train", "cab", "flight"]},
                    "status": {"type": "string", "enum": ["loading", "partial", "success", "empty", "error"]},
                },
                "required": ["selectedMode"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "displayRoute",
            "description": "Draw or hide the origin-to-destination route polyline on the Safar map.",
            "parameters": {
                "type": "object",
                "properties": {
                    "destinationId": {"type": "string"},
                    "transportMode": {"type": "string", "enum": ["bus", "train", "cab", "flight"]},
                    "visible": {"type": "boolean"},
                },
                "required": ["visible"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "showHotels",
            "description": "Switch the active stay style (hostel, guesthouse, or camp).",
            "parameters": {
                "type": "object",
                "properties": {
                    "selectedStyle": {"type": "string", "enum": ["hostel", "guesthouse", "camp"]},
                    "status": {"type": "string", "enum": ["loading", "partial", "success", "empty", "error"]},
                },
                "required": ["selectedStyle"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "highlightLocation",
            "description": "Highlight a specific experience or landmark ID from menu.md on the map and cards.",
            "parameters": {
                "type": "object",
                "properties": {
                    "targetId": {"type": "string"},
                    "label": {"type": "string"},
                    "durationMs": {"type": "integer"},
                },
                "required": ["targetId"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "focusMap",
            "description": "Focus the map camera mode (regional, corridor, local) or open the full map tab.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["regional", "corridor", "local"]},
                    "showMapView": {"type": "boolean"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "updateBudget",
            "description": "Update budget target per person and display an optional change summary banner.",
            "parameters": {
                "type": "object",
                "properties": {
                    "budgetPerPerson": {"type": "number"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generateItineraryView",
            "description": "Switch the workspace view to explore, map, itinerary, or journal (travel document).",
            "parameters": {
                "type": "object",
                "properties": {
                    "view": {"type": "string", "enum": ["explore", "map", "itinerary", "journal"]},
                    "openJournal": {"type": "boolean"},
                },
                "required": ["view"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "updateItineraryItem",
            "description": "Remove or reorder an itinerary stop using an experienceId or stopId.",
            "parameters": {
                "type": "object",
                "properties": {
                    "operation": {"type": "string", "enum": ["remove", "reorder"]},
                    "experienceId": {"type": "string"},
                    "stopId": {"type": "string"},
                    "direction": {"type": "string", "enum": ["up", "down"]},
                },
                "required": ["operation"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "requestUserConfirmation",
            "description": "Request explicit manual user confirmation before any booking, payment, or irreversible change.",
            "parameters": {
                "type": "object",
                "properties": {
                    "confirmation": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "kind": {"type": "string", "enum": ["booking", "payment", "budget_tradeoff", "destination_match", "destructive"]},
                            "title": {"type": "string"},
                            "description": {"type": "string"},
                            "confirmLabel": {"type": "string"},
                            "rejectLabel": {"type": "string"},
                            "irreversible": {"type": "boolean"},
                        },
                        "required": ["id", "kind", "title", "description"],
                    }
                },
                "required": ["confirmation"],
            },
        },
    },
]

ALLOWED_TOOLS = {t["function"]["name"] for t in SAFAR_TOOLS}
VALID_DEST_IDS = {"rishikesh", "landour", "jaipur", "kasol", "gokarna", "udaipur"}


@dataclass
class Config:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    backend: str = DEFAULT_BACKEND
    model: str = DEFAULT_MODEL
    ollama_base: str = DEFAULT_OLLAMA_BASE
    openai_url: str = DEFAULT_OPENAI_URL
    api_key: str = DEFAULT_API_KEY
    allowed_origins: tuple[str, ...] = tuple(DEFAULT_ALLOWED_ORIGINS)


class ModelError(Exception):
    def __init__(self, message: str, status_code: int = 502, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.extra = extra or {}


def load_harness_markdown() -> tuple[str, list[str]]:
    sections: list[str] = []
    loaded: list[str] = []
    for filename in HARNESS_FILES:
        path = AGENT_DIR / filename
        if path.is_file():
            content = path.read_text(encoding="utf-8").strip()
            if content:
                sections.append(content)
                loaded.append(filename)
    return "\n\n---\n\n".join(sections), loaded


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _make_event_id() -> str:
    return f"evt_{int(time.time() * 1000):x}_{os.urandom(2).hex()}"


def _http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(body)
            detail = err_json.get("error") or err_json.get("message") or body
        except json.JSONDecodeError:
            detail = body or exc.reason
        if isinstance(detail, dict):
            detail = detail.get("message") or json.dumps(detail)
        raise ModelError(f"Model server returned HTTP {exc.code}: {detail}", status_code=exc.code) from exc
    except urllib.error.URLError as exc:
        raise ModelError(
            f"Could not reach internal model endpoint at {url} ({exc.reason}).",
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
        ) from exc
    except TimeoutError as exc:
        raise ModelError(
            f"Timed out waiting for model response after {timeout}s.",
            status_code=HTTPStatus.GATEWAY_TIMEOUT,
        ) from exc


def list_ollama_models(cfg: Config) -> list[str]:
    try:
        data = _http_json(f"{cfg.ollama_base}/api/tags", timeout=5)
    except ModelError:
        return []
    return [str(m.get("name")) for m in (data.get("models") or []) if m.get("name")]


def parse_leaked_tool_calls(content: str) -> tuple[list[dict[str, Any]], str]:
    """
    Fallback parser for 3B models (`qwen2.5:3b`) that occasionally write
    `<tool_call>{...}</tool_call>` or a raw JSON tool object inside `content`
    instead of populating Ollama's structured `tool_calls` array.
    """
    calls: list[dict[str, Any]] = []
    cleaned = content

    # Pattern 1: <tool_call>...</tool_call>
    for match in re.finditer(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", content, re.DOTALL):
        try:
            obj = json.loads(match.group(1))
            if isinstance(obj, dict) and obj.get("name"):
                calls.append({"function": {"name": obj["name"], "arguments": obj.get("arguments") or {}}})
        except json.JSONDecodeError:
            continue
    if calls:
        cleaned = re.sub(r"<tool_call>.*?</tool_call>", "", cleaned, flags=re.DOTALL).strip()
        return calls, cleaned

    # Pattern 2: Entire content is a raw JSON tool call object
    stripped = content.strip()
    if stripped.startswith("{") and stripped.endswith("}") and '"name"' in stripped:
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict) and obj.get("name") in ALLOWED_TOOLS:
                calls.append({"function": {"name": obj["name"], "arguments": obj.get("arguments") or {}}})
                return calls, ""
        except json.JSONDecodeError:
            pass

    return calls, cleaned


def normalize_tool_call_to_event(
    name: str,
    raw_args: Any,
    session_id: str,
    turn_id: str,
    state_revision: int | None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    if name not in ALLOWED_TOOLS:
        return None, {"ok": False, "error": f"Blocked unknown or disallowed tool '{name}'."}

    if isinstance(raw_args, str):
        try:
            args = json.loads(raw_args)
        except json.JSONDecodeError:
            return None, {"ok": False, "error": f"Invalid JSON arguments for '{name}'."}
    elif isinstance(raw_args, dict):
        args = dict(raw_args)
    else:
        args = {}

    # Sanitize destination IDs against menu.md
    if name == "setDestination":
        dest_id = args.get("destinationId")
        if isinstance(dest_id, str):
            norm = dest_id.strip().lower()
            args["destinationId"] = norm if norm in VALID_DEST_IDS else None
            if args["destinationId"] is None:
                return None, {"ok": False, "error": f"Unknown destinationId '{dest_id}'. Use an ID from menu.md."}

    event: dict[str, Any] = {
        "eventId": _make_event_id(),
        "sessionId": session_id,
        "turnId": turn_id,
        "timestamp": _utc_now(),
        "source": "agent",
        "type": "agent.action",
        "action": name,
        "payload": args,
    }
    if state_revision is not None:
        event["stateRevision"] = state_revision

    # Wrap confirmation requests in the dedicated event type
    if name == "requestUserConfirmation" and isinstance(args.get("confirmation"), dict):
        event = {
            "eventId": _make_event_id(),
            "sessionId": session_id,
            "turnId": turn_id,
            "timestamp": _utc_now(),
            "source": "agent",
            "type": "agent.confirmation.requested",
            "confirmation": args["confirmation"],
        }

    return event, {"ok": True, "action": name, "applied_payload": args}


def build_messages(
    user_message: str,
    source: str,
    history: list[dict[str, Any]] | None = None,
    trip_context: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    harness_text, loaded_files = load_harness_markdown()
    system_parts = [harness_text]
    if source == "voice":
        system_parts.append(
            "Input source is voice transcription; tolerate minor phonetic mistakes and respond concisely for speech."
        )
    if isinstance(trip_context, dict) and trip_context:
        compact_trip = {
            k: v
            for k, v in trip_context.items()
            if k
            in {
                "origin",
                "destinationId",
                "destinationName",
                "travellers",
                "month",
                "days",
                "budgetPerPerson",
                "estimatedTotalPerPerson",
                "transportMode",
                "stayStyle",
                "interests",
                "dietary",
                "view",
                "phase",
                "selectedExperienceIds",
            }
            and v not in (None, "", [])
        }
        if compact_trip:
            system_parts.append(f"Current workspace state JSON: {json.dumps(compact_trip, ensure_ascii=False)}")

    messages: list[dict[str, Any]] = [{"role": "system", "content": "\n\n".join(system_parts)}]

    if isinstance(history, list):
        for turn in history[-MAX_HISTORY_TURNS:]:
            if not isinstance(turn, dict):
                continue
            raw_role = str(turn.get("role", "")).lower()
            role = "assistant" if raw_role in {"assistant", "safar", "model"} else "user"
            content = str(turn.get("content") or turn.get("text") or "").strip()
            if content:
                messages.append({"role": role, "content": content})

    messages.append({"role": "user", "content": user_message})
    return messages, loaded_files


def _invoke_model_once(cfg: Config, messages: list[dict[str, Any]], with_tools: bool) -> tuple[dict[str, Any], str]:
    if cfg.backend == "ollama":
        body: dict[str, Any] = {
            "model": cfg.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.25, "num_predict": 320},
        }
        if with_tools:
            body["tools"] = SAFAR_TOOLS
        res = _http_json(f"{cfg.ollama_base}/api/chat", method="POST", payload=body)
        return res.get("message") or {}, str(res.get("model") or cfg.model)

    if cfg.backend == "openai":
        headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
        body = {
            "model": cfg.model,
            "messages": messages,
            "temperature": 0.25,
            "max_tokens": 320,
        }
        if with_tools:
            body["tools"] = SAFAR_TOOLS
            body["tool_choice"] = "auto"
        res = _http_json(cfg.openai_url, method="POST", headers=headers, payload=body)
        choices = res.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise ModelError("OpenAI-compatible endpoint returned no choices.", status_code=502)
        return choices[0].get("message") or {}, str(res.get("model") or cfg.model)

    raise ModelError(f"Unsupported backend '{cfg.backend}'. Use 'ollama' or 'openai'.", status_code=400)


def run_agent_turn(
    cfg: Config,
    user_message: str,
    source: str = "chat",
    history: list[dict[str, Any]] | None = None,
    trip_context: dict[str, Any] | None = None,
    session_id: str = "*",
    turn_id: str | None = None,
    state_revision: int | None = None,
) -> dict[str, Any]:
    if cfg.backend == "ollama":
        installed = list_ollama_models(cfg)
        if installed and cfg.model not in installed and f"{cfg.model}:latest" not in installed:
            raise ModelError(
                f"Model '{cfg.model}' is not installed in Ollama. Available: {', '.join(installed)}.",
                status_code=HTTPStatus.NOT_FOUND,
                extra={"available_models": installed, "requested_model": cfg.model},
            )

    active_turn = turn_id or f"turn_{int(time.time() * 1000):x}"
    messages, loaded_files = build_messages(
        user_message=user_message,
        source=source,
        history=history,
        trip_context=trip_context,
    )

    started = time.perf_counter()
    emitted_events: list[dict[str, Any]] = []
    tool_audit: list[dict[str, Any]] = []
    used_model = cfg.model
    final_reply = ""

    for round_idx in range(MAX_TOOL_ROUNDS):
        msg, used_model = _invoke_model_once(cfg, messages, with_tools=(round_idx == 0))
        content = str(msg.get("content") or "").strip()
        raw_calls = msg.get("tool_calls") or []

        if not raw_calls and content:
            raw_calls, content = parse_leaked_tool_calls(content)

        if not raw_calls:
            final_reply = content
            break

        messages.append({"role": "assistant", "content": content, "tool_calls": raw_calls})

        for call in raw_calls:
            fn = call.get("function") if isinstance(call, dict) else {}
            fn_name = str((fn or {}).get("name") or "")
            fn_args = (fn or {}).get("arguments") or {}

            event, result_obj = normalize_tool_call_to_event(
                name=fn_name,
                raw_args=fn_args,
                session_id=session_id,
                turn_id=active_turn,
                state_revision=state_revision,
            )
            accepted = event is not None
            if accepted:
                emitted_events.append(event)  # type: ignore[arg-type]

            tool_audit.append({"name": fn_name, "arguments": fn_args, "accepted": accepted, "result": result_obj})
            messages.append({
                "role": "tool",
                "name": fn_name,
                "content": json.dumps(result_obj, ensure_ascii=False),
            })

        # After executing tool calls, ask the model for a concise natural spoken reply
        if round_idx == MAX_TOOL_ROUNDS - 1:
            break
    else:
        final_reply = ""

    if not final_reply and emitted_events:
        names = ", ".join(e.get("action") or e["type"] for e in emitted_events)
        final_reply = f"Updated the workspace using {names}."
    if not final_reply:
        raise ModelError("Model returned an empty reply with no tool calls.", status_code=502)

    # Strip any stray tool XML tags before returning spoken text
    final_reply = re.sub(r"<tool_call>.*?</tool_call>", "", final_reply, flags=re.DOTALL).strip()

    latency_ms = round((time.perf_counter() - started) * 1000)
    return {
        "reply": final_reply,
        "events": emitted_events,
        "tool_calls": tool_audit,
        "harness_files": loaded_files,
        "model": used_model,
        "source": source,
        "backend": cfg.backend,
        "latency_ms": latency_ms,
    }


def make_handler(cfg: Config) -> type[BaseHTTPRequestHandler]:
    class SafarAgentHandler(BaseHTTPRequestHandler):
        server_version = "SafarAgentHarness/2.0"

        def _send_cors(self) -> None:
            origin = self.headers.get("Origin", "")
            if origin and (origin in cfg.allowed_origins or "*" in cfg.allowed_origins):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

        def _write_json(self, status: int, body: dict[str, Any]) -> None:
            encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self._send_cors()
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, fmt: str, *args: Any) -> None:
            sys.stderr.write(f"[agent/llama.py] {self.address_string()} - {fmt % args}\n")

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self._send_cors()
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in {"/", "/health", "/api/health"}:
                available = list_ollama_models(cfg) if cfg.backend == "ollama" else []
                _, loaded = load_harness_markdown()
                self._write_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "agent_harness": True,
                        "harness_files": loaded,
                        "tools": sorted(ALLOWED_TOOLS),
                        "backend": cfg.backend,
                        "model": cfg.model,
                        "model_available": (
                            cfg.model in available or f"{cfg.model}:latest" in available
                            if cfg.backend == "ollama" and available
                            else None
                        ),
                        "available_models": available,
                    },
                )
                return

            if parsed.path == "/harness":
                text, loaded = load_harness_markdown()
                self._write_json(
                    HTTPStatus.OK,
                    {
                        "files": loaded,
                        "tools": [t["function"]["name"] for t in SAFAR_TOOLS],
                        "prompt_chars": len(text),
                    },
                )
                return

            self._write_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {parsed.path}"})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path not in {"/api/chat", "/api/voice", "/chat", "/voice"}:
                self._write_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {parsed.path}"})
                return

            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._write_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length header."})
                return
            if content_length <= 0 or content_length > MAX_BODY_BYTES:
                self._write_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid request body size."})
                return

            try:
                payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._write_json(HTTPStatus.BAD_REQUEST, {"error": "Body must be valid JSON."})
                return

            message = str(payload.get("message") or payload.get("transcript") or payload.get("text") or "").strip()
            if not message:
                self._write_json(HTTPStatus.BAD_REQUEST, {"error": "Missing 'message', 'transcript', or 'text'."})
                return

            default_source = "voice" if parsed.path in {"/api/voice", "/voice"} else "chat"
            source = "voice" if str(payload.get("source") or default_source).lower() == "voice" else "chat"
            history = payload.get("history") if isinstance(payload.get("history"), list) else []
            trip_context = payload.get("trip") if isinstance(payload.get("trip"), dict) else None
            session_id = str(payload.get("sessionId") or "*")
            turn_id = str(payload["turnId"]) if payload.get("turnId") else None
            state_revision = payload.get("stateRevision") if isinstance(payload.get("stateRevision"), int) else None

            try:
                res = run_agent_turn(
                    cfg,
                    user_message=message,
                    source=source,
                    history=history,
                    trip_context=trip_context,
                    session_id=session_id,
                    turn_id=turn_id,
                    state_revision=state_revision,
                )
            except ModelError as exc:
                self._write_json(exc.status_code, {"error": exc.message, **exc.extra})
                return

            self._write_json(HTTPStatus.OK, res)

    return SafarAgentHandler


def run_cli(cfg: Config) -> int:
    _, loaded = load_harness_markdown()
    print(f"Safar agent/llama.py CLI | model={cfg.model} | harness={loaded} | tools={len(SAFAR_TOOLS)}")
    print("Type a message (or 'exit' to quit).\n")
    history: list[dict[str, str]] = []
    while True:
        try:
            user_input = input("You > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not user_input or user_input.lower() in {"exit", "quit"}:
            return 0
        try:
            res = run_agent_turn(cfg, user_input, source="chat", history=history)
        except ModelError as exc:
            print(f"Error: {exc.message}\n")
            continue
        if res["tool_calls"]:
            print("Tool calls:")
            for tc in res["tool_calls"]:
                print(f"  - {tc['name']}({json.dumps(tc['arguments'])}) [accepted={tc['accepted']}]")
        print(f"Safar ({res['model']}, {res['latency_ms']}ms) > {res['reply']}\n")
        history.append({"role": "user", "content": user_input})
        history.append({"role": "assistant", "content": res["reply"]})


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Safar tool-calling agent harness (agent/llama.py).")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--backend", choices=("ollama", "openai"), default=DEFAULT_BACKEND)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--ollama-host", default=DEFAULT_OLLAMA_BASE)
    parser.add_argument("--model-url", default=DEFAULT_OPENAI_URL)
    parser.add_argument("--cli", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cfg = Config(
        host=args.host,
        port=args.port,
        backend=args.backend,
        model=args.model,
        ollama_base=args.ollama_host.rstrip("/"),
        openai_url=args.model_url,
    )
    if args.cli:
        return run_cli(cfg)

    _, loaded = load_harness_markdown()
    print(f"Safar agent/llama.py listening on http://{cfg.host}:{cfg.port}")
    print(f"Backend: {cfg.backend} | Model: {cfg.model}")
    print(f"Loaded harness files: {', '.join(loaded)}")
    print(f"Registered tools ({len(SAFAR_TOOLS)}): {', '.join(sorted(ALLOWED_TOOLS))}")
    print("Endpoints: GET /health, GET /harness, POST /api/chat, POST /api/voice")

    server = ThreadingHTTPServer((cfg.host, cfg.port), make_handler(cfg))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down agent/llama.py.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
