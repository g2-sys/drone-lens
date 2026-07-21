# DroneLens — Upgrade Plan

> **Status:** WIP scaffold — direction agreed, feature scope still being decided.
> **Baseline:** new branch off `main` (HEAD `3bd183a`).
> **Companion doc:** see [ARCHITECTURE.md](ARCHITECTURE.md) for current-state reference, the
> [dependency map](ARCHITECTURE.md#5-dependency-map), and the
> [safety-critical index](ARCHITECTURE.md#9-safety-critical-code).

## Context

The current `main` build is a working but lean GCS. We want to layer on **new features** and
**reliability** improvements without destabilizing the safety-critical flight paths. This plan
tracks scope, sequencing, and verification. It is a living document — decisions get promoted from
"Open decisions" into "Workstreams" as we lock them in.

## Direction (agreed)

- Focus areas: **new features + reliability/robustness**.
- Build on a **new branch off `main`** (not a merge of `video-and-gimbal`, though we may cherry-pick
  or re-implement specific pieces from it).
- Preserve every ⚠️ safety-critical path; changes to them require SITL testing before hardware.

## Open decisions (need input before finalizing)

1. **Which new features this round?** Candidates (some exist on `video-and-gimbal`):
   - Active-track (click-to-track gimbal / YOLO loop)
   - Flight-data recorder (fused nav + SIYI + video)
   - Gimbal angle/zoom feedback (currently fire-and-forget, no readback)
   - Multi-viewer video (shared NVENC encode + tee)
2. **Which reliability fixes are in scope?** Candidates: MAVLink auto-reconnect · single-receive-loop
   (fix connection contention) · config/code drift cleanup · deployment fixes.
3. Re-implement vs. cherry-pick the `video-and-gimbal` pieces for any chosen feature.

## Candidate workstreams

### A. Reliability (from [ARCHITECTURE.md §10](ARCHITECTURE.md#10-known-gaps--drift))
- **A1 — MAVLink auto-reconnect.** Make `mavlink_manager` retry the link and (re)start telemetry +
  handler registration when it comes up, instead of giving up at boot.
  Files: [`core/mavlink_manager.py`](backend/core/mavlink_manager.py), [`main.py`](backend/main.py).
- **A2 — Single receive loop / fix contention.** Route all `recv_match` through
  `mavlink_manager._receive_loop` with async queues/futures so mission/param/fence/log no longer
  steal messages. Files: [`core/mavlink_manager.py`](backend/core/mavlink_manager.py) +
  `services/{mission,param,fence,log}_service.py`. ⚠️ touches safety-critical write paths.
- **A3 — Config/code drift cleanup.** Decide fate of dead `recorder:`/`tracking:` config + stale
  `.pyc`; wire `joystick.channel_map`; reconsider `enabled: true` default.

### B. Frontend consolidation (informed by the [consumer map](ARCHITECTURE.md#5-dependency-map))
- **B1 — Unify WebSocket usage.** Migrate the 4 raw sockets (VideoPanel, GimbalJoystick,
  JoystickView, CalibrationView) onto `useWebSocket`; make JoystickView reuse App's single
  `/ws/telemetry` connection instead of opening a duplicate.
- **B2 — Wire half-wired settings** (tile URL, trail length, HUD toggles, units) from localStorage
  into DroneMap/TelemetryStrip. Consider a shared map composable (3 Leaflet maps are copy-pasted).
- (Optional) evaluate Pinia given `useTelemetry`/`useToast`/`useApi` are near-universal.

### C. Features
- _To be filled once feature scope is chosen (decision #1)._ Each feature gets: backend service +
  config dataclass + route/WS, frontend view/component, and an entry in the consumer map.

## Proposed sequencing

1. Cut the new branch off `main`.
2. **Reliability first** (A1 → A2 → A3) — a stable link/connection layer de-risks everything on top.
3. **Frontend consolidation** (B1) — clears duplication before new feature UIs land on it.
4. **Features** (C) — built on the hardened base.

## Verification

- **SITL** for all flight-path changes: `sim_vehicle.py -v ArduCopter`, point `config.yaml`
  `connection` at the SITL UDP endpoint, exercise arm/mode/mission/joystick before any hardware.
- **Link-loss drill** for A1: kill/restart mavlink-router, confirm telemetry auto-recovers.
- **Contention test** for A2: hammer param/mission/fence ops while telemetry streams; confirm no
  dropped acks or stale reads.
- **Frontend**: rebuild `frontend/dist`, hard-refresh, verify each tab in the consumer map still
  functions (telemetry, toasts, all 4 WS topics).
- Add the currently-absent **backend test suite** (pytest is already a dev dep) at least around A1/A2.

## Risks

- A2 rewrites shared, safety-critical read paths — stage behind SITL, review carefully.
- Any feature touching the gimbal/RC-override path inherits the ⚠️ safety constraints.
- No auth today; adding network-exposed features widens the attack surface (see §9).
