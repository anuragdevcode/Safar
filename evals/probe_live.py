#!/usr/bin/env python3
"""Low-cost live Sarvam endpoint probe for Safar (< ₹3.00 strict budget guard).

Reads ``SARVAM_API_KEY`` (and optional Voice Agents / Cowork env vars) from the
process environment or ``SafarBackend/.env``. Never prints, logs, or writes any
secret value, token, or partial key prefix.

Usage:
    python evals/probe_live.py --dry-run
    python evals/probe_live.py --max-budget-inr 3.0
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
import os
import struct
import time
import wave
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = REPO_ROOT / "SafarBackend" / ".env"
LIVE_JSON = REPO_ROOT / "evals" / "results" / "live.json"

SARVAM_BASE = "https://api.sarvam.ai"
DEFAULT_MANAGED_AGENTS_URL = "https://chat.sarvamclaw.sarvam.ai"
DEFAULT_MAX_BUDGET_INR = 3.0


@dataclass(frozen=True)
class ProbePlan:
    product: str
    model: str
    endpoint: str
    estimated_cost_inr: float
    note: str


PROBE_PLANS: tuple[ProbePlan, ...] = (
    ProbePlan(
        product="Sarvam 105B",
        model="sarvam-105b-conversations",
        endpoint=f"POST {SARVAM_BASE}/v2/chat/completions",
        estimated_cost_inr=0.005,
        note="Tiny 16-token chat completion check.",
    ),
    ProbePlan(
        product="Token Factory",
        model="gemma4",
        endpoint=f"POST {SARVAM_BASE}/v2/chat/completions",
        estimated_cost_inr=0.010,
        note="Tiny 16-token Gemma 4 check.",
    ),
    ProbePlan(
        product="Sarvam Prism",
        model="sarvam-prism",
        endpoint=f"POST {SARVAM_BASE}/v2/systemone",
        estimated_cost_inr=0.005,
        note="Single choice classification (output_tokens=0).",
    ),
    ProbePlan(
        product="Bulbul TTS",
        model="bulbul:v4-flash",
        endpoint=f"POST {SARVAM_BASE}/text-to-speech",
        estimated_cost_inr=0.030,
        note="Synthesizes 'Namaste Safar' (13 chars); WAV reused for Dictate probe.",
    ),
    ProbePlan(
        product="Mayura / Translate (od-IN)",
        model="mayura:v1",
        endpoint=f"POST {SARVAM_BASE}/translate",
        estimated_cost_inr=0.060,
        note="Single short phrase en-IN -> od-IN (tests Odia support; falls back to sarvam-translate:v1).",
    ),
    ProbePlan(
        product="Dictate",
        model="dictate-v1",
        endpoint=f"POST {SARVAM_BASE}/v2/dictate",
        estimated_cost_inr=0.020,
        note="Short <=2s WAV clip (reuses Bulbul output when available).",
    ),
    ProbePlan(
        product="Document AI",
        model="sarvam-vision-v1",
        endpoint=f"POST {SARVAM_BASE}/doc-ai/v1/job/parse",
        estimated_cost_inr=0.500,
        note="Minimal 1-page generated receipt PDF (parse basic, ₹0.50/pg).",
    ),
    ProbePlan(
        product="Content Studio (Voices List)",
        model="instant-voice-clone",
        endpoint=f"GET {SARVAM_BASE}/voices",
        estimated_cost_inr=0.000,
        note="Read-only voice catalog check (Dubbing skipped because ₹40/min exceeds ₹3 ceiling).",
    ),
    ProbePlan(
        product="Cowork (Managed Agents)",
        model="managed-agents",
        endpoint=f"GET {DEFAULT_MANAGED_AGENTS_URL}/v2/agents",
        estimated_cost_inr=0.000,
        note="Read-only Managed Agents auth & list check (plus configured agent ID if set).",
    ),
    ProbePlan(
        product="Voice Agents (Samvaad)",
        model="samvaad",
        endpoint="GET https://apps.sarvam.ai/api/app-runtime/.../url",
        estimated_cost_inr=0.000,
        note="Optional signed WS URL mint check; skipped unless all 4 SARVAM_VOICE_AGENT_* vars exist.",
    ),
)


def _load_env_file(path: Path) -> None:
    """Load missing env vars from local .env without printing values."""
    if not path.exists():
        return
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(path, override=False)
        return
    except ImportError:
        pass
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _make_minimal_wav(duration_s: float = 1.0, sample_rate: int = 16_000) -> bytes:
    """Generate a tiny valid 16 kHz mono WAV tone in memory."""
    buf = io.BytesIO()
    n_samples = int(duration_s * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray(n_samples * 2)
        for i in range(n_samples):
            val = int(math.sin(2 * math.pi * 440.0 * (i / sample_rate)) * 4000)
            struct.pack_into("<h", frames, i * 2, val)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _make_minimal_pdf(text: str = "SAFAR TEST RECEIPT INR 1200") -> bytes:
    """Generate a minimal valid 1-page PDF containing ``text`` without external deps."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 18 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream\nendobj\n"
        ),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_start = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_start}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _record(
    plan: ProbePlan,
    *,
    status: str,
    http_status: int | None,
    latency_ms: int | None,
    estimated_cost_inr: float,
    note: str,
    model_override: str | None = None,
    endpoint_override: str | None = None,
) -> dict[str, Any]:
    return {
        "product": plan.product,
        "model": model_override or plan.model,
        "endpoint": endpoint_override or plan.endpoint,
        "httpStatus": http_status,
        "latencyMs": latency_ms,
        "status": status,
        "estimatedCostInr": round(estimated_cost_inr, 4),
        "note": note,
    }


def _sanitized_http_note(resp: httpx.Response) -> str:
    return f"HTTP {resp.status_code}" if resp.status_code >= 400 else "OK"


def _budget_ok(spent: float, cost: float, ceiling: float) -> bool:
    return (spent + cost) <= (ceiling + 1e-9)


def run_probes(max_budget_inr: float) -> dict[str, Any]:
    _load_env_file(ENV_FILE)
    api_key = os.getenv("SARVAM_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("SARVAM_API_KEY is not set in environment or SafarBackend/.env.")

    managed_url = (
        os.getenv("SARVAM_MANAGED_AGENTS_URL", "").strip().rstrip("/")
        or DEFAULT_MANAGED_AGENTS_URL
    )
    cowork_agent_id = os.getenv("SARVAM_COWORK_AGENT_ID", "").strip()
    va_key = os.getenv("SARVAM_VOICE_AGENT_API_KEY", "").strip()
    va_org = os.getenv("SARVAM_VOICE_AGENT_ORG_ID", "").strip()
    va_ws = os.getenv("SARVAM_VOICE_AGENT_WORKSPACE_ID", "").strip()
    va_app = os.getenv("SARVAM_VOICE_AGENT_APP_ID", "").strip()

    sub_headers = {"api-subscription-key": api_key}
    spent = 0.0
    probes: list[dict[str, Any]] = []
    bulbul_wav: bytes | None = None

    with httpx.Client(timeout=20.0) as client:
        # 1. Sarvam 105B
        plan = PROBE_PLANS[0]
        if not _budget_ok(spent, plan.estimated_cost_inr, max_budget_inr):
            probes.append(_record(plan, status="skipped", http_status=None, latency_ms=None, estimated_cost_inr=0.0, note="Budget guard reached."))
        else:
            t0 = time.perf_counter()
            try:
                r = client.post(
                    f"{SARVAM_BASE}/v2/chat/completions",
                    headers={**sub_headers, "Content-Type": "application/json"},
                    json={
                        "model": plan.model,
                        "messages": [{"role": "user", "content": "Reply with one word: ok"}],
                        "max_tokens": 16,
                    },
                )
                ms = round((time.perf_counter() - t0) * 1000)
                spent += plan.estimated_cost_inr
                ok = r.status_code == 200 and bool(r.json().get("choices"))
                probes.append(_record(plan, status="pass" if ok else "fail", http_status=r.status_code, latency_ms=ms, estimated_cost_inr=plan.estimated_cost_inr, note=_sanitized_http_note(r)))
            except Exception as exc:
                probes.append(_record(plan, status="fail", http_status=None, latency_ms=round((time.perf_counter() - t0) * 1000), estimated_cost_inr=0.0, note=f"Error: {type(exc).__name__}"))

        # 2. Token Factory (gemma4)
        plan = PROBE_PLANS[1]
        if not _budget_ok(spent, plan.estimated_cost_inr, max_budget_inr):
            probes.append(_record(plan, status="skipped", http_status=None, latency_ms=None, estimated_cost_inr=0.0, note="Budget guard reached."))
        else:
            t0 = time.perf_counter()
            try:
                r = client.post(
                    f"{SARVAM_BASE}/v2/chat/completions",
                    headers={**sub_headers, "Content-Type": "application/json"},
                    json={
                        "model": plan.model,
                        "messages": [{"role": "user", "content": "Reply with one word: ok"}],
                        "max_tokens": 16,
                    },
                )
                ms = round((time.perf_counter() - t0) * 1000)
                spent += plan.estimated_cost_inr
                ok = r.status_code == 200 and bool(r.json().get("choices"))
                probes.append(_record(plan, status="pass" if ok else "fail", http_status=r.status_code, latency_ms=ms, estimated_cost_inr=plan.estimated_cost_inr, note=_sanitized_http_note(r)))
            except Exception as exc:
                probes.append(_record(plan, status="fail", http_status=None, latency_ms=round((time.perf_counter() - t0) * 1000), estimated_cost_inr=0.0, note=f"Error: {type(exc).__name__}"))

        # 3. Sarvam Prism
        plan = PROBE_PLANS[2]
        if not _budget_ok(spent, plan.estimated_cost_inr, max_budget_inr):
            probes.append(_record(plan, status="skipped", http_status=None, latency_ms=None, estimated_cost_inr=0.0, note="Budget guard reached."))
        else:
            t0 = time.perf_counter()
            try:
                r = client.post(
                    f"{SARVAM_BASE}/v2/systemone",
                    headers={**sub_headers, "Content-Type": "application/json"},
                    json={
                        "model": plan.model,
                        "state": {"utterance": "Plan a 3 day trip to Rishikesh"},
                        "questions": {
                            "gate": {
                                "type": "choice",
                                "instructions": "Classify utterance.",
                                "criteria": {
                                    "QUICK_REPLY": "Simple greeting.",
                                    "DELEGATE_DEEP_WORK": "Trip planning action.",
                                },
                            }
                        },
                    },
                )
                ms = round((time.perf_counter() - t0) * 1000)
                spent += plan.estimated_cost_inr
                ok = r.status_code == 200
                probes.append(_record(plan, status="pass" if ok else "fail", http_status=r.status_code, latency_ms=ms, estimated_cost_inr=plan.estimated_cost_inr, note=_sanitized_http_note(r)))
            except Exception as exc:
                probes.append(_record(plan, status="fail", http_status=None, latency_ms=round((time.perf_counter() - t0) * 1000), estimated_cost_inr=0.0, note=f"Error: {type(exc).__name__}"))

        # 4. Bulbul TTS
        plan = PROBE_PLANS[3]
        if not _budget_ok(spent, plan.estimated_cost_inr, max_budget_inr):
            probes.append(_record(plan, status="skipped", http_status=None, latency_ms=None, estimated_cost_inr=0.0, note="Budget guard reached."))
        else:
            t0 = time.perf_counter()
            try:
                r = client.post(
                    f"{SARVAM_BASE}/text-to-speech",
                    headers={**sub_headers, "Content-Type": "application/json"},
                    json={
                        "text": "Namaste Safar",
                        "target_language_code": "en-IN",
                        "model": plan.model,
                        "speaker": "aparna_en_companion",
                        "output_audio_codec": "wav",
                    },
                )
                ms = round((time.perf_counter() - t0) * 1000)
                spent += plan.estimated_cost_inr
                ok = False
                if r.status_code == 200:
                    audios = r.json().get("audios") or []
                    if audios:
                        bulbul_wav = base64.b64decode(audios[0], validate=True)
                        ok = len(bulbul_wav) > 44
                probes.append(_record(plan, status="pass" if ok else "fail", http_status=r.status_code, latency_ms=ms, estimated_cost_inr=plan.estimated_cost_inr, note=f"wav_bytes={len(bulbul_wav)}" if bulbul_wav else _sanitized_http_note(r)))
            except Exception as exc:
                probes.append(_record(plan, status="fail", http_status=None, latency_ms=round((time.perf_counter() - t0) * 1000), estimated_cost_inr=0.0, note=f"Error: {type(exc).__name__}"))

        # 5. Mayura / Translate (en-IN -> od-IN)
        plan = PROBE_PLANS[4]
        if not _budget_ok(spent, plan.estimated_cost_inr, max_budget_inr):
            probes.append(_record(plan, status="skipped", http_status=None, latency_ms=None, estimated_cost_inr=0.0, note="Budget guard reached."))
        else:
            t0 = time.perf_counter()
            model_used = plan.model
            try:
                r = client.post(
                    f"{SARVAM_BASE}/translate",
                    headers={**sub_headers, "Content-Type": "application/json"},
                    json={
                        "input": "Book train tickets to Puri",
                        "source_language_code": "en-IN",
                        "target_language_code": "od-IN",
                        "model": "mayura:v1",
                    },
                )
                if r.status_code >= 400:
                    model_used = "sarvam-translate:v1"
                    r = client.post(
                        f"{SARVAM_BASE}/translate",
                        headers={**sub_headers, "Content-Type": "application/json"},
                        json={
                            "input": "Book train tickets to Puri",
                            "source_language_code": "en-IN",
                            "target_language_code": "od-IN",
                            "model": model_used,
                        },
                    )
                ms = round((time.perf_counter() - t0) * 1000)
                spent += plan.estimated_cost_inr
                translated = r.json().get("translated_text", "") if r.status_code == 200 else ""
                has_odia = any("\u0B00" <= ch <= "\u0B7F" for ch in translated)
                ok = r.status_code == 200 and has_odia
                note = f"odia_script={has_odia}" if r.status_code == 200 else _sanitized_http_note(r)
                probes.append(_record(plan, status="pass" if ok else "fail", http_status=r.status_code, latency_ms=ms, estimated_cost_inr=plan.estimated_cost_inr, note=note, model_override=model_used))
            except Exception as exc:
                probes.append(_record(plan, status="fail", http_status=None, latency_ms=round((time.perf_counter() - t0) * 1000), estimated_cost_inr=0.0, note=f"Error: {type(exc).__name__}", model_override=model_used))

        # 6. Dictate
        plan = PROBE_PLANS[5]
        if not _budget_ok(spent, plan.estimated_cost_inr, max_budget_inr):
            probes.append(_record(plan, status="skipped", http_status=None, latency_ms=None, estimated_cost_inr=0.0, note="Budget guard reached."))
        else:
            audio_bytes = bulbul_wav or _make_minimal_wav(1.0)
            audio_src = "bulbul_wav" if bulbul_wav else "tone_wav"
            t0 = time.perf_counter()
            try:
                r = client.post(
                    f"{SARVAM_BASE}/v2/dictate",
                    headers=sub_headers,
                    files={"file": ("probe.wav", audio_bytes, "audio/wav")},
                    data={"model": plan.model, "language_code": "en-IN"},
                )
                ms = round((time.perf_counter() - t0) * 1000)
                spent += plan.estimated_cost_inr
                ok = r.status_code == 200
                probes.append(_record(plan, status="pass" if ok else "fail", http_status=r.status_code, latency_ms=ms, estimated_cost_inr=plan.estimated_cost_inr, note=f"source={audio_src}" if ok else _sanitized_http_note(r)))
            except Exception as exc:
                probes.append(_record(plan, status="fail", http_status=None, latency_ms=round((time.perf_counter() - t0) * 1000), estimated_cost_inr=0.0, note=f"Error: {type(exc).__name__}"))

        # 7. Document AI (minimal 1-page PDF parse)
        plan = PROBE_PLANS[6]
        if not _budget_ok(spent, plan.estimated_cost_inr, max_budget_inr):
            probes.append(_record(plan, status="skipped", http_status=None, latency_ms=None, estimated_cost_inr=0.0, note="Budget guard reached."))
        else:
            pdf_bytes = _make_minimal_pdf("SAFAR TEST RECEIPT INR 1200")
            t0 = time.perf_counter()
            try:
                r = client.post(
                    f"{SARVAM_BASE}/doc-ai/v1/job/parse",
                    headers=sub_headers,
                    files={"file": ("receipt.pdf", pdf_bytes, "application/pdf")},
                    data={"language": "en-IN", "output_format": "md", "model": plan.model},
                )
                spent += plan.estimated_cost_inr
                job_id = r.json().get("job_id") if r.status_code in (200, 201, 202) else None
                job_status = "submitted" if job_id else "error"
                if job_id:
                    for _ in range(10):
                        time.sleep(1.5)
                        st = client.get(f"{SARVAM_BASE}/doc-ai/v1/job/{job_id}/status", headers=sub_headers)
                        if st.status_code == 200:
                            job_status = str(st.json().get("status", "pending"))
                            if job_status in ("completed", "partially_completed", "failed", "rejected"):
                                break
                ms = round((time.perf_counter() - t0) * 1000)
                if job_id and job_status in ("completed", "partially_completed"):
                    status = "pass"
                    note = f"job_status={job_status}"
                elif job_id and job_status in ("pending", "processing", "submitted"):
                    status = "warn"
                    note = f"job_timed_out_status={job_status}"
                else:
                    status = "fail"
                    note = f"job_status={job_status}" if job_id else _sanitized_http_note(r)
                probes.append(_record(plan, status=status, http_status=r.status_code, latency_ms=ms, estimated_cost_inr=plan.estimated_cost_inr, note=note))
            except Exception as exc:
                probes.append(_record(plan, status="fail", http_status=None, latency_ms=round((time.perf_counter() - t0) * 1000), estimated_cost_inr=0.0, note=f"Error: {type(exc).__name__}"))

        # 8. Content Studio (read-only voice list)
        plan = PROBE_PLANS[7]
        t0 = time.perf_counter()
        try:
            r = client.get(f"{SARVAM_BASE}/voices", headers=sub_headers)
            ms = round((time.perf_counter() - t0) * 1000)
            ok = r.status_code == 200
            probes.append(_record(plan, status="pass" if ok else "fail", http_status=r.status_code, latency_ms=ms, estimated_cost_inr=0.0, note=_sanitized_http_note(r)))
        except Exception as exc:
            probes.append(_record(plan, status="fail", http_status=None, latency_ms=round((time.perf_counter() - t0) * 1000), estimated_cost_inr=0.0, note=f"Error: {type(exc).__name__}"))

        # 9. Cowork / Managed Agents (read-only health/list)
        plan = PROBE_PLANS[8]
        cowork_endpoint = (
            f"{managed_url}/v2/agents/{cowork_agent_id}"
            if cowork_agent_id
            else f"{managed_url}/v2/agents"
        )
        t0 = time.perf_counter()
        try:
            r = client.get(
                cowork_endpoint,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "X-Panja-Origin": "managed_agents",
                },
            )
            ms = round((time.perf_counter() - t0) * 1000)
            ok = r.status_code == 200
            probes.append(_record(plan, status="pass" if ok else "fail", http_status=r.status_code, latency_ms=ms, estimated_cost_inr=0.0, note=_sanitized_http_note(r), endpoint_override=f"GET {cowork_endpoint}"))
        except Exception as exc:
            probes.append(_record(plan, status="fail", http_status=None, latency_ms=round((time.perf_counter() - t0) * 1000), estimated_cost_inr=0.0, note=f"Error: {type(exc).__name__}", endpoint_override=f"GET {cowork_endpoint}"))

        # 10. Voice Agents / Samvaad (optional)
        plan = PROBE_PLANS[9]
        if not all((va_key, va_org, va_ws, va_app)):
            probes.append(_record(plan, status="skipped", http_status=None, latency_ms=None, estimated_cost_inr=0.0, note="Missing one or more SARVAM_VOICE_AGENT_* env vars."))
        else:
            va_url = (
                f"https://apps.sarvam.ai/api/app-runtime/orgs/{va_org}"
                f"/workspaces/{va_ws}/apps/{va_app}/url?interaction_type=call"
            )
            t0 = time.perf_counter()
            try:
                r = client.get(va_url, headers={"X-API-Key": va_key})
                ms = round((time.perf_counter() - t0) * 1000)
                ok = r.status_code == 200 and bool(r.json().get("url"))
                probes.append(_record(plan, status="pass" if ok else "fail", http_status=r.status_code, latency_ms=ms, estimated_cost_inr=0.0, note="Signed WS URL issued" if ok else _sanitized_http_note(r)))
            except Exception as exc:
                probes.append(_record(plan, status="fail", http_status=None, latency_ms=round((time.perf_counter() - t0) * 1000), estimated_cost_inr=0.0, note=f"Error: {type(exc).__name__}"))

    result = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "maxBudgetInr": max_budget_inr,
        "totalEstimatedCostInr": round(spent, 4),
        "summary": {
            "passed": sum(1 for p in probes if p["status"] == "pass"),
            "warned": sum(1 for p in probes if p["status"] == "warn"),
            "failed": sum(1 for p in probes if p["status"] == "fail"),
            "skipped": sum(1 for p in probes if p["status"] == "skipped"),
        },
        "probes": probes,
    }
    LIVE_JSON.parent.mkdir(parents=True, exist_ok=True)
    LIVE_JSON.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def print_dry_run(max_budget_inr: float) -> int:
    total = sum(p.estimated_cost_inr for p in PROBE_PLANS)
    print(f"DRY RUN — Safar live Sarvam probe plan (ceiling: ₹{max_budget_inr:.2f})")
    print(f"Would write results to: {LIVE_JSON.relative_to(REPO_ROOT)}")
    print("No network requests made and no API keys read or printed.\n")
    for idx, p in enumerate(PROBE_PLANS, start=1):
        print(f" {idx:2}. {p.product:28} | {p.model:25} | ~₹{p.estimated_cost_inr:.3f} | {p.endpoint}")
        print(f"     {p.note}")
    print(f"\nEstimated worst-case total: ₹{total:.3f} (budget ceiling: ₹{max_budget_inr:.2f})")
    if total > max_budget_inr:
        print("WARNING: Estimated total exceeds budget ceiling; later paid probes would be skipped.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Safar low-cost live Sarvam endpoint probe.")
    parser.add_argument("--dry-run", action="store_true", help="Print probe plan without calling APIs.")
    parser.add_argument(
        "--max-budget-inr",
        type=float,
        default=DEFAULT_MAX_BUDGET_INR,
        help=f"Strict estimated spend ceiling in INR (default: {DEFAULT_MAX_BUDGET_INR}).",
    )
    args = parser.parse_args()
    if args.max_budget_inr <= 0:
        raise SystemExit("--max-budget-inr must be positive.")
    if args.dry_run:
        return print_dry_run(args.max_budget_inr)

    result = run_probes(args.max_budget_inr)
    for p in result["probes"]:
        print(
            f"[{p['status'].upper():7}] {p['product']:28} | HTTP={p['httpStatus']} | "
            f"{p['latencyMs']}ms | ₹{p['estimatedCostInr']:.3f} | {p['note']}"
        )
    print(
        f"Total estimated cost: ₹{result['totalEstimatedCostInr']:.3f} / "
        f"₹{result['maxBudgetInr']:.2f} — wrote {LIVE_JSON.relative_to(REPO_ROOT)}"
    )
    return 0 if result["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
