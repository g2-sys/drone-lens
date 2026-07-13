# DroneLens Tuning Agent (local)

A small **local** app that turns a natural-language tuning goal into a coordinated set of
ArduPilot parameter changes — including the *hidden limiter* parameters that silently block the
obvious change (the classic case: raising `ANGLE_MAX` does nothing in autonomous modes if
`PSC_ANGLE_MAX` is set lower).

It runs on your **ground-control computer**, before flight. It never contacts the drone: you review
the proposed changes, export a `.param` diff, and load it onto the vehicle with your existing tooling
(Mission Planner or the DroneLens Params view) while on the ground. The Anthropic API key stays on
your machine.

> This lives in its own folder and is completely separate from the DroneLens backend/frontend —
> nothing in the main app is changed.

## Setup

```bash
cd tuning-agent
python -m venv venv && source venv/bin/activate   # optional
pip install -r requirements.txt
cp .env.example .env          # then edit .env and paste your ANTHROPIC_API_KEY
python app.py
```

Open <http://localhost:8000>.

## Using it

1. Pick the vehicle type (Copter/Plane/Rover).
2. *(Optional but recommended)* Upload your current `.param` file (exported from Mission Planner or
   DroneLens). This lets the agent see your current values, avoid redundant changes, and catch values
   that would fight your goal.
3. Type a goal, e.g. *"I want a maximum lean angle of about 45 degrees."*
4. Review the proposed changes. Each row shows the parameter, `current → proposed`, the reason, and a
   risk badge. Uncheck anything you don't want.
5. Click **Export .param** to download only the checked changes as a standard ArduPilot `.param` file.
6. Load that file onto the vehicle (Mission Planner: *Config → Full Parameter List → Load from file*,
   or the DroneLens Params view). Re-check values before arming.

## Safety

- The agent has **no write access to any vehicle**. Its only output is a file you load deliberately.
- Do this on the ground, pre-flight. Always re-verify safety-critical parameters yourself.
- This is an assistant, not a certified tuning tool. Use at your own risk.

## API (if you want to script it)

`POST /api/tune`

```json
{
  "goal": "I want ~45 degrees max lean angle",
  "vehicleType": "Copter",
  "currentParams": { "ANGLE_MAX": "3000", "PSC_ANGLE_MAX": "3000" },
  "history": [{ "role": "user", "text": "..." }, { "role": "assistant", "text": "..." }]
}
```

Response:

```json
{
  "reply": "…explanation…",
  "needs_clarification": false,
  "questions": [],
  "changes": [
    { "name": "ANGLE_MAX", "current": "3000", "proposed": "4500",
      "reason": "…", "risk": "medium" }
  ]
}
```
