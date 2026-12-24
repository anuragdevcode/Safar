#!/usr/bin/env python3
"""
[TEMP LOCAL LLM TEST] Safar — Single-file local LLM bridge (llama.py)
NOTE: Temporary test file for evaluating the local model with Safar's chat/voice dock.
Safe to modify or delete along with the `[TEMP LOCAL LLM TEST]` blocks in `src/App.tsx`.

Accepts messages from Safar's voice or chat input over HTTP (or CLI mode)
and routes them to the configured internal/local model via Ollama or any
OpenAI-compatible inference endpoint (llama.cpp, vLLM, LM Studio).

Zero external pip dependencies — pure Python 3 standard library.

Examples:
  # Run HTTP server (defaults to requested model name "grok-2.5-3b")
  python3 llama.py

  # Override with a locally installed Ollama model (e.g. qwen2.5:3b)
  python3 llama.py --model qwen2.5:3b

  # Use an OpenAI-compatible internal endpoint instead of Ollama
  python3 llama.py --backend openai --model-url http://127.0.0.1:8080/v1/chat/completions --model grok-2.5-3b

  # Quick interactive terminal test
  python3 llama.py --cli --model qwen2.5:3b
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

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
MAX_HISTORY_TURNS = 10
REQUEST_TIMEOUT_SECONDS = 90

SAFAR_SYSTEM_PROMPT = (
    "You are Safar, a calm, concise, voice-first AI travel companion. "
    "Answer messages coming from either voice transcription or the chat box naturally in plain conversational prose "
    "(no markdown tables, no bullet spam, no emojis) so replies sound great when spoken aloud. "
    "Keep answers focused, practical, and accurate in 2 to 4 sentences unless asked for detail. "
    "When trip context is provided (origin, destination, travellers, month, budget, transport, stay), "
    "respect those confirmed details and note when prices or availability are estimates rather than live fares."
)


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
    models = data.get("models") or []
    return [str(m.get("name")) for m in models if m.get("name")]


def build_messages(
    user_message: str,
    source: str,
    history: list[dict[str, Any]] | None = None,
    trip_context: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    system_parts = [SAFAR_SYSTEM_PROMPT]
    if source == "voice":
        system_parts.append(
            "This input came from voice transcription, so tolerate minor phonetic errors and reply concisely."
        )
    if isinstance(trip_context, dict) and trip_context:
        compact_trip = {
            k: v
            for k, v in trip_context.items()
            if k
            in {
                "origin",
                "destinationId",
                "destination",
                "travellers",
                "month",
                "days",
                "budgetPerPerson",
                "estimatedTotalPerPerson",
                "transportMode",
                "stayStyle",
                "interests",
                "dietary",
            }
            and v not in (None, "", [])
        }
        if compact_trip:
            system_parts.append(f"Current trip context: {json.dumps(compact_trip, ensure_ascii=False)}")

    messages: list[dict[str, str]] = [{"role": "system", "content": " ".join(system_parts)}]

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
    return messages


def call_internal_model(
    cfg: Config,
    user_message: str,
    source: str = "chat",
    history: list[dict[str, Any]] | None = None,
    trip_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    messages = build_messages(user_message, source=source, history=history, trip_context=trip_context)
    started = time.perf_counter()

    if cfg.backend == "ollama":
        installed = list_ollama_models(cfg)
        if installed and cfg.model not in installed:
            # Handle tags without explicit ":latest"
            if f"{cfg.model}:latest" not in installed:
                raise ModelError(
                    f"Model '{cfg.model}' is not installed in local Ollama. "
                    f"Available models: {', '.join(installed)}. "
                    f"Run with --model <name> (for example: python3 llama.py --model {installed[0]}).",
                    status_code=HTTPStatus.NOT_FOUND,
                    extra={"available_models": installed, "requested_model": cfg.model},
                )

        res = _http_json(
            f"{cfg.ollama_base}/api/chat",
            method="POST",
            payload={
                "model": cfg.model,
                "messages": messages,
                "stream": False,
                "options": {
                    "temperature": 0.4,
                    "num_predict": 320,
                },
            },
        )
        msg = res.get("message") or {}
        reply = str(msg.get("content") or "").strip()
        if not reply:
            raise ModelError("Model returned an empty response.", status_code=HTTPStatus.BAD_GATEWAY)
        used_model = str(res.get("model") or cfg.model)

    elif cfg.backend == "openai":
        headers: dict[str, str] = {}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        res = _http_json(
            cfg.openai_url,
            method="POST",
            headers=headers,
            payload={
                "model": cfg.model,
                "messages": messages,
                "temperature": 0.4,
                "max_tokens": 320,
            },
        )
        choices = res.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise ModelError("OpenAI-compatible endpoint returned no choices.", status_code=HTTPStatus.BAD_GATEWAY)
        reply = str((choices[0].get("message") or {}).get("content") or "").strip()
        if not reply:
            raise ModelError("Model returned an empty response.", status_code=HTTPStatus.BAD_GATEWAY)
        used_model = str(res.get("model") or cfg.model)

    else:
        raise ModelError(f"Unsupported backend '{cfg.backend}'. Use 'ollama' or 'openai'.", status_code=400)

    latency_ms = round((time.perf_counter() - started) * 1000)
    return {
        "reply": reply,
        "model": used_model,
        "source": source,
        "backend": cfg.backend,
        "latency_ms": latency_ms,
    }


def make_handler(cfg: Config) -> type[BaseHTTPRequestHandler]:
    class SafarHandler(BaseHTTPRequestHandler):
        server_version = "SafarLlamaBridge/1.0"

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
            sys.stderr.write(f"[llama.py] {self.address_string()} - {fmt % args}\n")

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self._send_cors()
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in {"/", "/health", "/api/health"}:
                available = list_ollama_models(cfg) if cfg.backend == "ollama" else []
                model_present = (
                    cfg.model in available or f"{cfg.model}:latest" in available
                    if cfg.backend == "ollama" and available
                    else None
                )
                self._write_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "backend": cfg.backend,
                        "model": cfg.model,
                        "endpoint": cfg.ollama_base if cfg.backend == "ollama" else cfg.openai_url,
                        "model_available": model_present,
                        "available_models": available,
                        "routes": ["/health", "/api/chat", "/api/voice"],
                    },
                )
                return

            self._write_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {parsed.path}"})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path not in {"/api/chat", "/api/voice", "/chat", "/voice"}:
                self._write_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {parsed.path}"})
                return

            content_length_raw = self.headers.get("Content-Length", "0")
            try:
                content_length = int(content_length_raw)
            except ValueError:
                self._write_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length header."})
                return

            if content_length <= 0:
                self._write_json(HTTPStatus.BAD_REQUEST, {"error": "Request body is required."})
                return
            if content_length > MAX_BODY_BYTES:
                self._write_json(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    {"error": f"Request body exceeds {MAX_BODY_BYTES} bytes."},
                )
                return

            raw = self.rfile.read(content_length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._write_json(HTTPStatus.BAD_REQUEST, {"error": "Body must be valid JSON."})
                return

            if not isinstance(payload, dict):
                self._write_json(HTTPStatus.BAD_REQUEST, {"error": "JSON body must be an object."})
                return

            message = str(payload.get("message") or payload.get("transcript") or payload.get("text") or "").strip()
            if not message:
                self._write_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Provide a non-empty 'message', 'transcript', or 'text' field."},
                )
                return

            default_source = "voice" if parsed.path in {"/api/voice", "/voice"} else "chat"
            source = str(payload.get("source") or default_source).strip().lower()
            if source not in {"voice", "chat", "text"}:
                source = default_source

            history = payload.get("history") if isinstance(payload.get("history"), list) else []
            trip_context = payload.get("trip") if isinstance(payload.get("trip"), dict) else None

            try:
                result = call_internal_model(
                    cfg,
                    user_message=message,
                    source="voice" if source == "voice" else "chat",
                    history=history,
                    trip_context=trip_context,
                )
            except ModelError as exc:
                self._write_json(exc.status_code, {"error": exc.message, **exc.extra})
                return

            self._write_json(HTTPStatus.OK, result)

    return SafarHandler


def run_cli(cfg: Config) -> int:
    print(f"Safar CLI mode · backend={cfg.backend} · model={cfg.model}")
    if cfg.backend == "ollama":
        installed = list_ollama_models(cfg)
        if installed and cfg.model not in installed and f"{cfg.model}:latest" not in installed:
            print(f"Warning: '{cfg.model}' not found in Ollama. Installed: {', '.join(installed)}")
    print("Type your message (or 'exit' to quit).\n")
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
            res = call_internal_model(cfg, user_input, source="chat", history=history)
        except ModelError as exc:
            print(f"Error: {exc.message}\n")
            continue
        reply = res["reply"]
        print(f"Safar ({res['model']}, {res['latency_ms']}ms) > {reply}\n")
        history.append({"role": "user", "content": user_input})
        history.append({"role": "assistant", "content": reply})


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Safar single-file voice/chat LLM bridge.")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Bind address (default: {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"HTTP port (default: {DEFAULT_PORT})")
    parser.add_argument(
        "--backend",
        choices=("ollama", "openai"),
        default=DEFAULT_BACKEND,
        help="Inference backend: 'ollama' or 'openai'-compatible HTTP API.",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Internal model name/tag (default: {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--ollama-host",
        default=DEFAULT_OLLAMA_BASE,
        help=f"Ollama base URL (default: {DEFAULT_OLLAMA_BASE}).",
    )
    parser.add_argument(
        "--model-url",
        default=DEFAULT_OPENAI_URL,
        help=f"OpenAI-compatible chat completions URL (default: {DEFAULT_OPENAI_URL}).",
    )
    parser.add_argument("--cli", action="store_true", help="Run an interactive terminal prompt instead of HTTP server.")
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

    print(f"Safar llama.py listening on http://{cfg.host}:{cfg.port}")
    print(f"Backend: {cfg.backend} | Model: {cfg.model}")
    if cfg.backend == "ollama":
        installed = list_ollama_models(cfg)
        if installed:
            print(f"Installed Ollama models: {', '.join(installed)}")
            if cfg.model not in installed and f"{cfg.model}:latest" not in installed:
                print(
                    f"NOTE: '{cfg.model}' is not currently installed in Ollama. "
                    f"If you meant '{installed[1] if len(installed) > 1 else installed[0]}', restart with: "
                    f"python3 llama.py --model qwen2.5:3b"
                )
        else:
            print(f"NOTE: Could not list models from {cfg.ollama_base}. Make sure Ollama is running.")
    print("Endpoints: GET /health, POST /api/chat, POST /api/voice")

    server = ThreadingHTTPServer((cfg.host, cfg.port), make_handler(cfg))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down llama.py.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
