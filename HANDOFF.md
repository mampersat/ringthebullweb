# Physical play confirmed — 2026-11-15

User reports current installed 2026.11.14.2-unhook-start is running perfectly and
requested commit/push. This confirms physical play after the quiet rollback,
quick-hit correction and attract hook-removal start fixes below.

# Attract hook-removal start — 2026-11-14

User reported first throw only waking game after attract reset. WAIT_RELEASE
required a low reading before allowing a grab, ignoring ring held after removal.
Debounced hook removal while attracting now enters HELD directly, clears touch
candidates, and exits attract without counting a throw. Release/landing follows
normal scoring. Brief contact glitches do not start; idle hooked ring does not
score. 59 tests pass, including first hit without sacrificial throw. Release
2026.11.14.2-unhook-start deployed and trial-confirmed via OTA. Live scoreboard,
diagnostics and records/results preservation checks passed. Physical removal and
throw verification remains with user.

# Fast first-hit fix — 2026-11-14

User reported confirmed grab followed by hooking stayed at shot 1 with white
flash and no hit. HELD previously required 450 ms released capacitance before
arming IN_FLIGHT; hook contact suppresses capacitance, stranding quick hits in
HELD. A debounced hook from HELD now arms one throw, resolved through the existing
IN_FLIGHT hit branch next loop. Idle READY/WAIT_RELEASE hook does not score.
No thresholds or sensor reads changed. 58 desktop tests pass, including quick
first/second hits, no duplicate while hooked, and idle-hook no score. Release
2026.11.14.1-quick-hit deployed and trial-confirmed via OTA; live scoreboard,
diagnostics and records/results preservation checks passed.
Actual physical fast-throw verification remains with user.

# Attract latch and clearer diagnostics — 2026-11-12

Deployed and confirmed `2026.11.12.2-quiet` via authenticated OTA. BOOTSEL reset
now latches attract through hook/unhook activity until a confirmed grab. Phone
reset behavior unchanged. Debug shows prominent debounced HOOKED separately from
raw contact, a 10-second/50-sample graph, and last resolved throw reason/time/raw
reading. No sensing thresholds or scoring decisions changed. 55 desktop tests
and mobile/browser checks passed; live /status and /debug verified with actual
hook contact and debounced hooked both true. Physical button/throw verification
remains with user. False misses remain unresolved; ask whether they occur quickly
(regrab path) or around 3 seconds (timeout), and inspect retained last_resolution.

# Quiet release deployed — 2026-11-12

User resumed and explicitly requested BOOTSEL reset-to-attract and removal of
sound. Deployed and confirmed `2026.11.12.1-quiet` over OTA. Browser soundboard,
audio synthesis/initialization and per-score sound events removed. Standalone
preview server stopped. BOOTSEL is polled only after complete sensor readings,
60 ms debounce, once per hold; reset skips blocking flash, preserves records and
last completed card, and enters WAIT_RELEASE with immediate attract eligibility.
Continuous scoring/diagnostics/always-allowed authenticated OTA retained.

53 host tests and quiet scoreboard browser checks pass; RC/hook/grab-confirmation
functions match prior code. Physical button press and actual throwing reliability
still require user verification. Do NOT claim the false-miss cause was proven or
fixed merely because sound was removed. Original regression history follows.

# Resumed — 2026-11-12

User explicitly resumed work: add BOOTSEL reset/current-game-clear/attract, then
remove sound entirely because the regression is unacceptable. This supersedes the
sleep-only pause below for that scoped work. Preserve the report/history below;
removing sound is not proof the physical sensing regression is fixed. No unrelated
thermostat work or broad sensing refactor is authorized by this resumption.

# Paused by user — 2026-11-10

Do not deploy, reset, roll back, commit, push, or continue investigation until the
user resumes. User is going to sleep and explicitly requested remembering state
only. No overnight work is authorized.

## Priority on resume

User reports serious false misses correlated with drum/soundboard playback.
Their assessment: the pre-sound version played well; current changes are broken.
Treat this as a scoring reliability regression, not an audio-polish task. The
correlation is reported; its technical cause has NOT been established. Earlier
claims that browser-only audio could not affect scoring were insufficient.

User suggested naming the working pre-sound baseline **v1.0**, and the current
regressed implementation **v1.1**, then rolling back. These are proposed labels,
not releases already created. On resume, prioritize restoring reliable sensing
and scoring, potentially reverting all sound-related changes before debugging.

## Known release/repository state

- Last verified live firmware: `2026.11.10.4`, installed and trial-confirmed by
  authenticated Wi-Fi OTA. Includes continuous games past 21, phone-only restart,
  default-ON browser audio, longer fanfare notes, eight regular timpani beats on
  hits and misses, and game/hook-independent authenticated update permission.
- Device: Ring the Bull Pico W `e66428c51fa06e28`, normally
  `http://ringthebull.local/` / `192.168.1.143`. NOT the thermostat.
- Last confirmed pushed commit: `7fcd595` (first shipped fanfare and OTA staging
  fix, release `2026.11.09.6`). This already contains sound and is NOT the desired
  pre-sound baseline.
- Pre-sound baseline candidate: commit `f39fdc9`, local signed-release source
  files in `releases/2026.11.09.4/`. This predates the browser soundboard and
  contains diagnostics and OTA. Verify exact baseline with the user on resume.
- Later changes were staged. A command to verify staged hashes and commit
  "Keep games continuous and enable always-allowed OTA and sound" was interrupted.
  Its execution/commit completion is UNKNOWN; inspect Git before assuming either
  outcome. No later push was confirmed.
- Local `releases/manifest.json` most recently advertised `2026.11.10.4`.
- Current device fallback slot may also contain sound. Do NOT assume automatic
  rollback alone restores the pre-sound baseline.
- Private credentials/key: ignored `wifi_config.py`, `ota_config.json`. Keep them
  private. Preserve `records.json`, archives/logs, and existing recovery/updater.
- Original device backup: private/ignored
  `device_backups/ring-1794278043/`, all files hash-verified. Only `readings.csv`
  was deleted from the Pico with explicit approval; its backup remains.

## Verification limits / important clues

Host/browser tests passed, including simulated long sessions and browser-generated
sound. This did NOT establish physical sensing reliability during audio-enabled
play. User's real-game report supersedes those tests as playability evidence.

Earlier diagnostics observed intermittent high capacitance samples while READY,
causing legacy OTA pauses. A signed compatibility bridge installed a staging-gate
change. Later user explicitly authorized updates irrespective of hook/game state.
Do not mistake this authorization for permission to change anything tonight.

Browser requests, main-loop timing, logging/flash activity, Wi-Fi interaction and
sensor measurements may need examination after restoring the baseline. Do not
assume the sound renderer itself or any one factor is the confirmed cause.

## Desktop processes/artifacts

A local release server was started on `192.168.1.145:8765` with
`tools/ota_release.py serve`; it is not a system service. A separate musical
preview was served at `http://192.168.1.145:8766/` from
`/tmp/ring-sound-preview/`. Neither automatically installs releases.
Earlier deployment monitors were stopped/superseded; confirm process state on
resume rather than assuming a monitor is running. Do not restart any tonight.

Do not touch other devices or the separate AWS-hosted manual scorekeeper.
