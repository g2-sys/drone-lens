# Natural-Language ArduPilot Tuning Agent — Local Ground App

## Context

**Why:** ArduPilot has 800+ interdependent parameters. Operators change the "obvious" one for a goal
(e.g. `ANGLE_MAX` to raise max lean angle) and get silently blocked by a *hidden limiter*
(`PSC_ANGLE_MAX` caps lean angle in autonomous modes independently of `ANGLE_MAX`; `ATC_*`, `PILOT_*`).
The user wants to describe a goal in natural language and get the full coordinated set of parameter
changes needed to actually achieve it.

**Confirmed constraints (from the user):**
1. **Runs LOCALLY on the ground-control computer.** Not on Lovable, not in any cloud, and NOT on the
   drone/Jetson. The drone makes no API calls; drone↔ground traffic is untouched.
2. **Pre-flight, on the ground.** No live telemetry read required, no mid-flight changes. Current
   values (optional) come from an offline `.param` file exported from Mission Planner/DroneLens.
3. **Do NOT touch existing code.** Everything in a **new branch (`claude/tuning-agent`) + new folder
   (`tuning-agent/`)**, fully reversible (delete the folder/branch to revert).

## Design: minimal local FastAPI app (mirrors the repo's stack)

The DroneLens repo is Python/FastAPI + a JS frontend, so the tuning agent is a small self-contained
Python app that the operator runs on their own computer:

```
Ground computer (operator's laptop, has internet)
┌───────────────────────────────────────────┐
│ python app.py  →  http://localhost:8000    │
│   Browser UI (static page, no build step)  │
│        │  POST /api/tune                    │
│        ▼                                    │
│   FastAPI  →  Claude API                    │   ANTHROPIC_API_KEY in local .env
│        │  proposed param diff (JSON)        │
│        ▼                                    │
│   Review + export .param diff               │
└──────────────────┬──────────────────────────┘
                   │ load .param onto FC (Mission Planner or DroneLens Params view),
                   │ at setup only, on the ground
                   ▼
              Flight controller
```

The key stays on the operator's machine (local `.env` / env var). No cloud. No secrets in the browser.
The agent never contacts the drone; output is a `.param` diff the operator loads with existing tooling.

Deliberately **no npm/Vite build** — a static HTML + vanilla-JS page served by FastAPI keeps
"get it running" to `pip install` + `python app.py`.

## Files (all under `tuning-agent/`, on branch `claude/tuning-agent`)

- `app.py` — FastAPI app.
  - `GET /` → serves `static/index.html`.
  - `GET /api/status` → `{has_key, model}` (frontend readiness check).
  - `POST /api/tune` — body `{goal, vehicleType?, currentParams?, history?}`. Calls Claude via the
    official `anthropic` SDK: `claude-opus-4-8`, `thinking={"type":"adaptive"}`,
    `output_config={"effort":"high", "format": {json_schema}}`. Returns
    `{reply, needs_clarification, questions, changes:[{name,current,proposed,reason,risk}]}`.
    Reads `ANTHROPIC_API_KEY` from env (via `python-dotenv`). Clear error if the key is missing.
  - System prompt: reason about limiter/interaction params (the `PSC_ANGLE_MAX`-class problem),
    only real ArduPilot params, use uploaded current values, explain + risk-flag each change, ask a
    clarifying question when ambiguous.
- `static/index.html` + `static/app.js` + `static/style.css` — vanilla-JS UI:
  chat transcript + input, vehicle-type dropdown (Copter/Plane/Rover), optional `.param` upload
  (parsed to `{NAME:value}`), proposal table (include checkbox, name, current → proposed, reason,
  risk badge), and an **Export .param** button (downloads only checked rows as `NAME,VALUE`).
- `requirements.txt` — `fastapi`, `uvicorn[standard]`, `anthropic>=0.116.0`, `python-dotenv`.
- `.env.example` — `ANTHROPIC_API_KEY=`.
- `README.md` — run steps + how to load the exported `.param` onto the vehicle.

## Apply-to-FC method (v1)
Export a `.param` **diff** (only changed params) → operator loads it via Mission Planner or the
existing DroneLens Params view. Agent never contacts the drone. (Optional later: a "push to vehicle"
button hitting DroneLens's existing `/api/params/{name}` PUT endpoints at setup time — out of scope.)

## Safety / reversibility
- No write path to any vehicle from the agent — output is a file the human loads deliberately.
- API key stays in a local `.env`, server-side of localhost; never in the committed code or browser.
- Entirely new branch + folder; deleting reverts completely. No existing file modified.

## Verification
1. `cd tuning-agent && pip install -r requirements.txt`, set `ANTHROPIC_API_KEY`, `python app.py`.
2. Open `http://localhost:8000`, enter "I want a maximum lean angle of ~45°" (Copter). Assert the
   proposal includes `ANGLE_MAX` (~4500) **and** surfaces the `PSC_ANGLE_MAX` limiter (the exact
   hidden blocker the user hit).
3. Upload a sample `.param` → confirm the `current` column populates and no redundant changes appear.
4. Export → confirm the downloaded `.param` contains only checked rows as `NAME,VALUE`.
5. `curl` `POST /api/tune` directly to sanity-check the JSON contract.

## Status
- Files scaffolded and committed on branch `claude/tuning-agent`.
- Verified locally: deps install, server boots, `/api/status` + index + static assets + no-key error
  path respond correctly.
- NOT yet verified end-to-end: the live Claude call (no API key was available in the build
  environment). Run step 2 above with your key to confirm the hidden-limiter reasoning.

## Ideas / next steps (not built)
- Optional "push to vehicle" button using DroneLens's existing `/api/params/{name}` endpoints.
- ArduPilot metadata layer (ranges/units/enums from the official XML) for tighter guardrails.
