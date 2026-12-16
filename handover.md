# SPIDERS.Mk1 frontend handover

17 December 2026 IST | feature/design-revamp | Based on 9b509d0

This handover covers the last hour of work on audio, notifications and the status ribbon. The changes are frontend-only. They use the existing WebSocket events and public/confidence-alert.mp3. No backend, detector, firmware, dependency or database changes are required.

## Final behavior

| Event | Sound | Red popup |
| --- | --- | --- |
| New individual IDS alert, including an anomaly | Yes | No |
| First OPEN event for an incident, at any confidence | Yes | Yes, for two seconds |
| Repeated event with the same session, event type and ID | No | No |
| Flight > Preview incident or Settings > Appearance > Test alert sound | Yes | Sample GPS position discrepancy at 87% |

The earlier 60% threshold and intermediate five-second top-right alert design are superseded. Confidence is displayed as a percentage rounded to one decimal place when needed. Zero is valid. Missing, nonnumeric or out-of-range scores display "Confidence unavailable". A later confidence update does not trigger a second notification for the same incident.

## Code changes

- **frontend/src/services/store.ts** handles individual alert audio and incident announcements separately. A shared set remembers up to 5,000 session, event type and ID combinations. The existing audio element plays one chime at a time. A burst queues at most one follow-up chime. When the browser rejects autoplay, a pending chime retries on a click or keypress. Successful playback clears the audio prompt. Other playback failures show an error. Incident removal runs after 2,000 ms.
- **frontend/src/components/ui.tsx** renders incident cards separately from ordinary application messages. Each card has a red warning icon, incident label, confidence, title and accessible dismiss button. The old reference row and confidence progress bar are removed from the visible card.
- **frontend/src/components/notifications.css** positions cards above the lower-right status bar, adds entry and fade transitions, and respects reduced motion for popup transitions. It also styles the responsive ribbon, dropdown and recording animation. The active red dot and entire RECORDING label share a 1.2-second opacity cycle. Idle status is steady grey and can collapse to a dot on narrow screens.
- **frontend/src/App.tsx** keeps MAVLink and the recording indicator visible. A three-line System status disclosure contains IDS, flight controller, GPS, battery, mode, arming and system ID when available. Escape or loss of focus closes it. Recording follows the existing health feed. The indicator does not start or stop recording.
- **frontend/src/pages/Settings.tsx** explains the incident and alert behavior and how to enable blocked sound.

## Verification and reproduction

1. With the project dependencies installed, run `npm.cmd run build` in frontend. This runs TypeScript checks and the Vite production build. Run `.\scripts\start.ps1` from the repository root for the local app and refresh the browser.
2. Open Flight and choose Preview incident. Expect a chime and a lower-right card that disappears after two seconds. The preview is synthetic.
3. From Connection Center, choose Simulation, GPS_JUMP and 5x speed. Start the simulation. The recording dot and text should brighten and dim together. Open the three-line menu to inspect the secondary statuses.
4. Watch for the automatic GPS integrity incident. The tested local build produced a 35% incident, confirming that a score below 60% can trigger a popup. The exact score can vary. No vehicle connection is needed.

The D drive build was exercised in Brave. System audio capture confirmed the preview chime. The simulation confirmed the synchronized blink and automatic incident popup. Mock event tests covered zero, low, full and missing confidence, duplicate suppression, anomaly audio without a popup, the two-second timer, burst handling and blocked playback retries. Autoplay rejection was simulated. Browser permissions and device mute still apply.

The feature branch was built separately with the same five frontend changes. The live simulation used the local build based on main. The branch build was compile-tested separately. Generated builds, screenshots and session data are excluded from the commit.
