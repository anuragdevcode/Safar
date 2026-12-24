# Safar Local Agent Harness (`agent/`)

Testing harness wrapping local Ollama (`qwen2.5:3b` by default) with **native tool calling**, Markdown harness prompts, allowlist validation, and Safar `AgentEvent` JSON emission.

## Files
- `llama.py` — Single-file Python HTTP server + CLI tool-calling runner (stdlib only).
- `system.md` — Core Safar persona, voice rules, and grounding instructions.
- `skills.md` — Playbooks mapping traveller requests to UI actions.
- `menu.md` — Real destination, transport, stay, and experience IDs from `src/data/destinations.ts`.
- `safety.md` — Strict allowlist and explicit confirmation guardrails.

## Run
Stop any older `llama.py` already listening on port `8000` first, or pass `--port 8001`.

```bash
# HTTP server compatible with SafarUI (default model: qwen2.5:3b)
python3 agent/llama.py

# Inspect loaded markdown harness files and tool definitions
curl http://127.0.0.1:8000/harness

# Terminal tool-calling test (prints every tool call + AgentEvent generated)
python3 agent/llama.py --cli
```

## Response Shape (`POST /api/chat`, `POST /api/voice`)
```json
{
  "reply": "Updated your trip to Rishikesh for 4 friends in February.",
  "events": [
    {
      "eventId": "evt_...",
      "sessionId": "...",
      "turnId": "...",
      "timestamp": "...",
      "source": "agent",
      "type": "agent.action",
      "action": "setDestination",
      "payload": { "destinationId": "rishikesh", "phase": "discovery" }
    }
  ],
  "tool_calls": [
    { "name": "setDestination", "arguments": { "destinationId": "rishikesh" }, "accepted": true }
  ],
  "model": "qwen2.5:3b",
  "source": "chat",
  "backend": "ollama",
  "latency_ms": 2150
}
```
