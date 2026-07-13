"""DroneLens Tuning Agent — local ground-side app.

Runs on the operator's computer (NOT on the drone/Jetson, not in the cloud).
It turns a natural-language tuning goal into a coordinated set of ArduPilot
parameter changes — including the hidden limiter parameters that silently block
the obvious change (e.g. PSC_ANGLE_MAX capping lean angle even after you raise
ANGLE_MAX).

The Anthropic API key stays on this machine (local .env). The agent never
contacts the drone; it emits a proposed change set that you export as a
`.param` diff and load onto the vehicle with your existing tooling
(Mission Planner or the DroneLens Params view) while on the ground.

Run:
    pip install -r requirements.txt
    cp .env.example .env   # then put your key in it
    python app.py
    # open http://localhost:8000
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger("tuning-agent")

MODEL = "claude-opus-4-8"
STATIC_DIR = Path(__file__).parent / "static"

# Structured-output schema. Values are strings so they map cleanly onto the
# ArduPilot `.param` line format (`NAME,VALUE`) with no float reformatting.
PROPOSAL_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "needs_clarification": {"type": "boolean"},
        "questions": {"type": "array", "items": {"type": "string"}},
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "current": {"type": ["string", "null"]},
                    "proposed": {"type": "string"},
                    "reason": {"type": "string"},
                    "risk": {"type": "string", "enum": ["low", "medium", "high"]},
                },
                "required": ["name", "current", "proposed", "reason", "risk"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["reply", "needs_clarification", "questions", "changes"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You are an expert ArduPilot parameter-tuning assistant used on the ground, before flight.

The operator describes a goal in natural language (e.g. "I want a maximum lean angle of 45 degrees"). Return the COMPLETE, coordinated set of parameter changes needed to actually achieve that goal on the real vehicle — not just the single most obvious parameter.

Critical behaviors:
- Reason explicitly about limiter/interaction parameters that can silently block the goal. Classic example: raising ANGLE_MAX does NOT change the autonomous-mode lean limit if PSC_ANGLE_MAX is set lower and non-zero — surface and address that. Consider the whole control path (ATC_*, PSC_*, PILOT_*, and mode-specific limits) for the requested behavior.
- Only propose parameters that genuinely exist in ArduPilot for the given vehicle type. Never invent names.
- If the operator uploaded their current parameters, use them: fill the "current" field, avoid redundant changes, and account for values that would otherwise fight the goal.
- Explain every change in plain language. Flag risky changes (aggressive gains, safety limits, anything that could cause instability or a flyaway) as medium or high risk.
- Prefer the minimal coordinated set; do not tune unrelated parameters.
- If the goal is ambiguous (which flight mode? RC vs guided? units?), set needs_clarification=true, ask concise questions, and return an empty changes array.

Values in "proposed" and "current" are plain strings in the parameter's real units (centidegrees, etc.)."""


class Turn(BaseModel):
    role: str  # "user" | "assistant"
    text: str


class TuneRequest(BaseModel):
    goal: str
    vehicleType: str | None = None
    currentParams: dict[str, str | float | int] | None = None
    history: list[Turn] | None = None


def _build_user_content(req: TuneRequest) -> str:
    parts = [f"Vehicle type: {req.vehicleType or 'ArduCopter (assume Copter unless told otherwise)'}"]
    if req.currentParams:
        lines = "\n".join(f"{k}={v}" for k, v in req.currentParams.items())
        parts.append(
            "Current parameters (uploaded .param export — use these for the "
            f'"current" field and to detect conflicts):\n{lines}'
        )
    else:
        parts.append(
            "No current parameters were provided. Propose changes from the goal and your "
            "ArduPilot knowledge; set current to null."
        )
    parts.append(f"Goal: {req.goal}")
    return "\n\n".join(parts)


app = FastAPI(title="DroneLens Tuning Agent", version="0.1.0")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/status")
async def status() -> dict:
    return {"has_key": bool(os.environ.get("ANTHROPIC_API_KEY")), "model": MODEL}


@app.post("/api/tune")
async def tune(req: TuneRequest) -> dict:
    if not req.goal.strip():
        raise HTTPException(status_code=400, detail="Missing 'goal'")
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.",
        )

    # Import here so a missing dependency surfaces as a clear runtime error.
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)

    messages = [{"role": t.role, "content": t.text} for t in (req.history or [])]
    messages.append({"role": "user", "content": _build_user_content(req)})

    try:
        resp = client.messages.create(
            model=MODEL,
            max_tokens=8000,
            thinking={"type": "adaptive"},
            output_config={
                "effort": "high",
                "format": {"type": "json_schema", "schema": PROPOSAL_SCHEMA},
            },
            system=SYSTEM_PROMPT,
            messages=messages,
        )
    except anthropic.APIError as e:
        logger.exception("Claude request failed")
        raise HTTPException(status_code=502, detail=f"Claude request failed: {e}")

    if resp.stop_reason == "refusal":
        return {
            "reply": "The request was declined by the model's safety system. Try rephrasing the goal.",
            "needs_clarification": False,
            "questions": [],
            "changes": [],
        }

    text = next((b.text for b in resp.content if b.type == "text"), None)
    if text is None:
        raise HTTPException(status_code=502, detail="No response text from the model.")
    return json.loads(text)


# Static assets (index.html is served at "/"; app.js / style.css from /static).
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    logger.info("DroneLens Tuning Agent on http://localhost:%d", port)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
