# CLAUDE.md

Developer guide for **Ring the Bull**, an electronic scorer for the pub game where a metal ring on a string is swung onto a metal hook. A Raspberry Pi Pico W (MicroPython) senses grab / release / hook contact / re-catch, keeps score, and shows status on a NeoPixel strip.

## Repository layout

| Path | What it is |
|---|---|
| `records.py` | Atomic best-score/streak checkpoints; no per-sample writes. |
| `web_server.py` | Optional Pico web scoreboard; nonblocking polling. |
| `main.py` | The entire Pico firmware: single file, runs a single event loop at import time (no `if __name__` guard, no functions to import). |
| `test_neopixel.py` | Standalone strip test (cycles R/G/B/off on GP28). Not part of the game. |
| `index.html`, `sw.js`, `manifest.json`, `icons/`, `vendor/`, `deploy.sh`, `scripts/`, `images/` | Separate phone **web score-keeper** (PWA, deployed to S3/CloudFront). Unrelated to the Pico firmware; don't mix the two when editing. |

## Firmware architecture (`main.py`)

Top to bottom: hardware setup → constants (`CONFIGURATION` section) → state constants → module-level globals → sensor functions → reset handling → pixel drawing → dashboard → `while True` main loop.

- Sensors: `read_touch()` (RC charge time in µs, `None` on 20 ms timeout), `read_hook()` (True if GP15 pulled to ground).
- Reset: `update_reset_gesture(now, contact)` (returns True when it triggered `reset_game()`), `reset_game()`.
- Display: `update_pixels(now)` (game), `update_attract(now)` + `scale_color()` (attract), `draw_dashboard(now, attracting)` (serial).
- All game state is module-level globals; functions mutate them via `global`. Keep that style.
- All timing uses `time.ticks_ms()` / `time.ticks_diff()` (wrap-safe). Never compare ticks directly.

Main loop order each iteration: `read_hook()` → hook/unhook debounce → `read_touch()` (only when not in contact and not `hooked`) → state machine → onboard LED → attract-vs-game pixels → dashboard → `sleep_ms(SAMPLE_INTERVAL_MS)`.

Note `read_touch()` itself blocks ~10 ms (discharge delay), so the real loop period is ~30+ ms, not 20.

## Pins

| GPIO | Physical | Purpose |
|---|---|---|
| GP14 | 19 | Cap-sense drive (via 1 MΩ to GP15) |
| GP15 | 20 | Cap-sense input / hook continuity; wired to the **ring** |
| GP28 | 34 | NeoPixel DIN |
| GND | e.g. 38 | Common ground; the **hook** connects to GND |
| VBUS | 40 | 5 V from USB; powers the NeoPixel strip |
| `"LED"` | onboard | 5 quick blinks at boot (firmware ready); then lit whenever `read_hook()` sees ring-to-hook contact (raw, not debounced), a quick check that the ring wire and hook ground are good |

GPIO number ≠ physical pin number. Double-check orientation when wiring.

## Sensing principles

**Capacitive grab** (`read_touch`): drive GP14 and GP15 low for 10 ms to discharge, make GP15 a floating input, drive GP14 high, time until GP15 reads high through the 1 MΩ. A held ring adds body capacitance → longer time. Logged on the installed wiring (`diag_capacitance.py`): untouched 52–117 µs, held ~1,100–6,000 µs (transitions briefly dip to ~200). `GRAB_THRESHOLD = 500`, `RELEASE_THRESHOLD = 300` (hysteresis). The original prototype values (80/70) sat inside the untouched range of the long wire run. The value is a relative timing, not farads.

**Hook contact** (`read_hook`): GP14 → input, GP15 → input with pull-up, 200 µs settle, LOW = ring touching grounded hook; then pins are restored for cap-sensing. The hook needs no switch or modification.

## State machine

States: `READY`, `HELD`, `IN_FLIGHT`, `LANDED`, `WAIT_RESET`, `WAIT_RELEASE`, `COMPLETE`.
Sessions are continuous: resolved throw 21 archives only the first-21 record/share
card. No COMPLETE transition, counter reset, or rollover occurs. Physical taps do
not restart. Only phone POST /reset restarts counters; undo is separately allowed.
Totals are cumulative; history retains the last 128 results plus a first-21 record
history. /status history_start gives the offset. The UI renders the last 21 slots
with actual numbers. Undo subtracts from cumulative totals, preserves the first-21
record after later throws, and restores the prior archive when undoing throw 21.

- `READY` → `HELD`: cap ≥ `GRAB_THRESHOLD` for `GRAB_DEBOUNCE_MS`.
- `HELD` → `IN_FLIGHT`: cap ≤ `RELEASE_THRESHOLD` for `RELEASE_DEBOUNCE_MS`; `throws += 1`.
- `IN_FLIGHT`:
  - `hooked` → hit, `LANDED` (**hook is checked first and wins over regrab**).
  - after `MIN_FLIGHT_MS` and `HOOK_REGRAB_GUARD_MS` since the last hook contact, cap ≥ grab for `GRAB_DEBOUNCE_MS` → miss, back to `HELD` ("MISS - REGRABBED").
  - `THROW_TIMEOUT_MS` → miss, `WAIT_RESET`.
- `LANDED` → `WAIT_RESET` when ring is unhooked.
- `WAIT_RESET` → `HELD`: after `POST_THROW_LOCKOUT_MS` (measured from `throw_started`), grab detected.
- `WAIT_RELEASE`: entered only by `reset_game()`; → `READY` once ring is released (not in contact, not hooked, cap ≤ release threshold for `RELEASE_DEBOUNCE_MS`).

## Timing constants (all in the CONFIGURATION block)

| Constant | Value | Purpose |
|---|---|---|
| `GRAB_DEBOUNCE_MS` | 150 | Confirm grab / regrab (via `grab_confirmed()`: ≥ `GRAB_MIN_HITS` = 3 highs within the window, dropouts up to `GRAB_GLITCH_MS` = 250 bridged, because a held ring reads in bursts) |
| `RELEASE_DEBOUNCE_MS` | 450 | Confirm release (throw); a held ring reads low for up to ~200 ms between bursts, so this must exceed that |
| `HOOK_DEBOUNCE_MS` | 300 | Contact must persist to count as hooked |
| `UNHOOK_DEBOUNCE_MS` | 100 | Confirm hook removal |
| `HOOK_REGRAB_GUARD_MS` | 600 | In flight, ignore a regrab within this long of any hook contact (a ring bouncing on the hook reads high between contacts and looks like a grab) |
| `MIN_FLIGHT_MS` | 250 | Ignore regrab right after release |
| `THROW_TIMEOUT_MS` | 3000 | Fallback miss if nothing happens |
| `POST_THROW_LOCKOUT_MS` | 250 | Ignore grabs just after a timeout miss |
| `RESET_TAPS` / `RESET_WINDOW_MS` | 3 / 2000 | Triple-tap reset gesture |
| `RESET_CONTACT_MS` / `RESET_RELEASE_MS` | 150 / 150 | Min contact / separation per tap |
| `ATTRACT_IDLE_MS` | 300000 | Idle time before attract mode |
| `ATTRACT_INTERVAL_MS` | 180 | Attract step rate |
| `SAMPLE_INTERVAL_MS` | 20 | Loop sleep |
| `DISPLAY_INTERVAL_MS` | 200 | Dashboard refresh (~5 Hz) |
| `PIXEL_INTERVAL_MS` | 50 | Game pixel refresh |
| `BLINK_INTERVAL_MS` | 250 | Blink half-period |

## NeoPixels

`PIXEL_COUNT = 100` in firmware (physical install is ~22 pixels), `BRIGHTNESS = 0.07` applied by `color()`. The strip is a score line: pixel *i* = throw *i+1*, locked green (hit) / red (miss), wrapping modulo `SCORE_PIXELS` (22). There is no separate state pixel. The next free location (`len(history)`) shows live status: **purple** with brightness = live `read_touch()` on a log scale (`CAP_PIXEL_MIN_US` 50 → `CAP_PIXEL_MAX_US` 5000, floor `CAP_PIXEL_FLOOR`; uses its own `PURPLE_BRIGHTNESS` = 0.15, independent of `BRIGHTNESS`); **blue** while `IN_FLIGHT`; **blinking white** while `hooked` / `LANDED` until the ring is grabbed again. Dark when capacitance can't be read and the ring isn't hooked.

**Attract mode**: uses the first `ATTRACT_PIXELS` (22). One pixel sweeps 0→21 with ±1 and ±2 dim neighbours (`ATTRACT_MAIN` 0.07, `ATTRACT_NEIGHBOR` 0.018, `ATTRACT_OUTER` 0.006), colour cycling red → white → blue. Active only in `READY` / `WAIT_RELEASE` / `WAIT_RESET` and after `ATTRACT_IDLE_MS` without activity. `last_activity` is pre-set to `now - ATTRACT_IDLE_MS` at boot and in `reset_game()` so attract starts immediately. The ±2 pixels at 0.6% quantize to ~1/255 and may be invisible.

## Restart

Restart is phone-only via POST /reset (UI confirmation). The legacy reset-gesture
helper/constants are not called by the game loop. Triple hook contacts never clear
scores. Low-level reset_game still clears sensing trackers and waits for release;
web resets use flash=False. Do not re-enable physical reset without user request.

## Running and debugging

- Deploy: copy `records.py`, `web_server.py`, and `main.py` to the Pico (e.g. `mpremote cp records.py :records.py`, `mpremote cp web_server.py :web_server.py`, and `mpremote cp main.py :main.py` then `mpremote reset`, or Thonny). It then runs on boot.
- Try without installing: `mpremote run main.py`.
- Strip check: `mpremote run test_neopixel.py`.
- Debug log: `LOG_ENABLED` writes `game_log.csv` on the Pico (`ms,state,cap_us,contact,hooked,event`, buffered, appended across boots and never erased, flushed every 1 s, idle rows thinned to 1/s, nothing logged while the ring isn't wired (timeout with no contact), stops when < 150 KB flash is free). Pull with `mpremote cp :game_log.csv .`. Set False for normal use.
- Dashboard: connect a real serial terminal (`mpremote connect /dev/ttyACM0`, `screen /dev/ttyACM0 115200`, minicom). It uses ANSI clear/home (`\033[H\033[2J`), so IDE consoles without ANSI support will look garbled. It shows state, µs reading (or GROUNDED/TIMEOUT), hook/hooked, counts, throw time left, reset taps, last event.
- Targeted tests live in `tests/`: host mocks exercise the unchanged state machine, HTTP, and record storage; `pico_games.py` checks synthetic sequences with isolated records on-device. Physical sensing still requires hardware checks.
- To tune thresholds, watch the live µs reading with the ring untouched vs. held on the real installation.

## Safety and power

- Don't power a long strip from the Pico's 3V3(OUT). The strip's 5 V comes from the Pico's **VBUS** (pin 40), i.e. USB power, with common ground to the Pico GND.
- Data goes into DIN, not DOUT. A 330–470 Ω series resistor on data is recommended; a 74AHCT125-style level shifter may be needed for 5 V strips.
- Because the strip draws from USB via VBUS, total strip current is limited by the USB supply and the Pico's VBUS path; keep `BRIGHTNESS` low and don't raise `PIXEL_COUNT` casually. The USB supply rating isn't documented; don't assert specifics in docs.
- Keep `BRIGHTNESS` low; the 100-pixel config at full white is a big load.
- The ring/hook wires are only ever connected to GP15/GND through the sensing circuit; don't connect either to a higher voltage.

## Modifying code: preserve working behaviour

This is installed and working. When changing it:

- Don't alter thresholds, debounce times, the hook-over-regrab priority, or pin assignments without a hardware reason and a way to test on the device.
- Keep `read_touch()`/`read_hook()` pin restore order intact; they share GP14/GP15 and each leaves pins ready for the other.
- Keep `read_touch()` skipped while in contact or hooked (the ring is grounded; reading would be meaningless).
- Avoid long blocking calls in the loop (reset flash is the only deliberate one); blocking delays hurt debounce accuracy.
- Keep attract changes separate from game-display changes; the `attracting` condition gates which one draws.
- Update README and this file when constants or behaviour change.

## On-device web server

Implemented in `web_server.py`, with a read-only `web_status()` snapshot and one
`web.poll()` call at the end of each normal game iteration. Uses `select.poll(0)`,
nonblocking sockets, bounded client I/O, and optional gitignored `wifi_config.py`
(`WIFI_SSID`, `WIFI_PASSWORD`); otherwise reuses an existing station connection.
DHCP/IP configuration is left alone. POST undo/reset use `web_action()`, with
undo disabled during flight and both actions awaiting release. Records checkpoint
only changed values at completion/reset/undo in safe states. Undo retains the
prior-games baseline so current-game records can be retracted. Weekly streaks
are deferred without a synchronized clock. See README for deployment, endpoints, limits,
and hardware-only checks. Keep networking separate from sensing and game logic.
The S3 phone app remains separately deployed. Do not add network waits to the loop.

## Known limitations

Fixed thresholds (no auto-calibration); wire movement/nearby grounded objects shift readings; the 3 s timeout can score a miss while the ring still swings; current scores are RAM-only (records persist); single player; hook contact must last ≥300 ms to count; `PIXEL_COUNT` (100) exceeds the physical strip (~22).


## OTA application boundary

`ota/launcher.py` installs as root main.py; app main.py stays the game source in
this repo and is released into ota_a/ota_b with web_server.py and records.py.
Root ota_recovery.py and ota_client.py are USB-installed, excluded from releases.
Never add credentials, settings, records, logs, recovery, or arbitrary paths to
release manifests. Preserve current behavior when OTA files/config are absent.
Updater work is cooperative at the loop bottom, gated by ota_safe(); any physical
activity pauses it. No DNS or blocking network work. HMAC-authenticated manifests,
SHA-256+size file validation, and authenticated POST commands are distinct checks.
Trusted LAN HTTP is not encrypted. Release server must not serve ota_config.json.
Trial confirmation is offline, loop-progress based, safe-state only; watchdog is
fed only after a complete iteration. Fault injection lives in tests/test_ota.py.
USB installer is pinned to ring board e66428c51fa06e28 (never the thermostat).
Do not blindly overwrite root main.py with the application once OTA is installed.


OTA commissioned 2026-11-09 on ring e66428c51fa06e28 (MicroPython 1.29.0).
Initial confirmed version was 2026.11.09.4; root launcher/recovery/client installed,
slots initialized. Authenticated Wi-Fi install/activation/trial confirmation and
real watchdog-stall rollback were verified; known good manifest restored. Bench
mode is explicit because sensors are disconnected; auto-exits on valid sensing.
Do not mistake WAIT RELEASE + null raw on this bench for a broken upgrade.
Original files are hash-verified in device_backups/ring-1794278043 (private/ignored).
Only readings.csv was removed from Pico with user approval; records (15/7), game
log and credentials preserved. Publisher runs on host 192.168.1.145:8765, started
with tools/ota_release.py serve; not a persistent system service. Physical throws
and real power-cut validation remain unverified. Host suite: 45 tests plus browser
checks. Use tools/ota_maintenance.py for USB repair; never blindly upload root main.


Approved fanfare is now integrated in web_server.PAGE: the preview's exact 15-hit
note data and brass/timpani engine, matched by browser tests. Successful-hit count
selects the phrase; every resolved hit/miss has eight timpani beats (the finale keeps
its special roll). Misses and hits above 15 have drums only. Sound is browser-only, ON by default,
with test controls; no voice services, recorded assets or Pico audio hardware.
score_boot/score_event/score_sound notify only resolved throws; undo/reset/rollover
never emit. Per-boot dedupe prevents stale/load/reconnect/hidden/action replay.
Diagnostics use six fixed grid fields so Grabbed/Hook do not move with numbers.

New ota_idle() separates confirmed game activity from individual raw spikes while
staging. ota_safe() stays strict for commands/activation and pending grab candidates.
Verified releases wait ready until safe; confirmed play still pauses. Keep all
sensor/debounce/reset/LED code unchanged. Legacy 4 needs a small signed bridge
(tools/ota_guard_bridge.py), then normal full OTA. Bridge trial expansion preserves
the previous slot, verifies source/output hashes, and copies into an independent
slot before confirmation; never make one confirmed slot depend on the other.


Fanfare shipped via Wi-Fi on 2026-11-09: current confirmed application version
2026.11.09.6, after confirmed 2026.11.09.6-bridge. No USB access was used. The
compatibility loader expanded verified previous-slot code into an independent
trial slot before confirmation; the normal full release then replaced the other
slot. Both transfers preserved 15/7 records and the last completed 15/21 card.
Legacy raw-spike pauses were real; keep staging/activation gates separate. Live
bench_mode is false (sensors connected); physical scoring was not artificially
triggered for deployment verification. User must reload scoreboard and Enable Sound.
Host tests: 50 plus scoreboard/approved-preview browser suites. Private keys,
releases and device backups remain ignored.

Continuous-mode change supersedes earlier 21-shot rollover descriptions. The later explicit policy override allows authenticated deployment at any time,
including within a continuous session; do not reintroduce the earlier gate.
Trial confirmation is a one-time metadata write outside flight, independent of
that empty-session update gate, so continuous play cannot prevent confirmation.
Current in-progress session remains RAM-only on ordinary cold reboot, as before.


Latest user override (2026-11-10): authenticated application deployment is ALWAYS
allowed, regardless of hook, grab, in-flight or continuous-session state. ota_idle
and ota_safe intentionally return True; do not reintroduce sensor/game gates.
Authentication, signature/hash checks, staging/trial/rollback stay mandatory.
Checkpoint counts only resolved throws; interrupted in-flight throw is flagged
and retried after boot rather than creating a phantom throw/miss. Sound defaults
ON; browsers may require a first interaction to resume the AudioContext. Automatic
unlock must never undo an explicit mute. Continuous sessions only restart from the
phone, retain bounded recent history and first-21 records, and do not roll at 21.

Verified deployed version 2026.11.10.4 (2026-11-10): continuous mode, 128-result
bounded history, first-21 records/share card, phone-only restart, revised resonant
timpani and eight regular drum hits on every resolved throw. Hits add longer notes;
misses/above-15 hits are percussion only. Drum entrance is next beat (.5 s after a
single note, 1 s after a two-note change). Finale retains its roll. Sound ON by
default with browser gesture unlock; mute must remain respected. Always-allowed
OTA policy is now installed, not merely queued. One legacy round was discarded
with user authorization before installation; persistent records/share card kept.
52 host tests and both browser suites passed, plus live Pico browser checks.


2026-11-12 user decision: REMOVE sound entirely; reliability takes priority.
Quiet UI has no AudioContext, sound controls or score-audio events. Keep continuous
scoring, diagnostics, records and authenticated always-allowed OTA. BOOTSEL now
clears current game without blocking flashes and enters attract; poll only between
complete sensor samples. 60 ms press/release debounce, one reset per hold. Missing
or failing rp2.bootsel_button disables the optional button, not scoring. Records
and last completed card are retained. Physical triple-tap reset remains disabled.
Physical button and false-miss playability must be checked by the user; desktop
and HTTP tests alone do not establish those. See HANDOFF.md for regression history.

2026-11-15 current behavior supersedes historical phone-only/audio descriptions:
BOOTSEL and phone reset both work; sound remains removed. BOOTSEL attract exits
on confirmed grab or debounced hook removal, arming HELD without an extra throw.
A debounced hook while HELD arms a throw and resolves via IN_FLIGHT next loop,
covering hits faster than the 450 ms release debounce. Idle hooked rings do not
score. User confirmed physical play on 2026.11.14.2-unhook-start is working well.
