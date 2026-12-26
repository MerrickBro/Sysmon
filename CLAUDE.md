# Sysmon

Windows system monitor: Python backend (`monitor.py` + `parts/`) serving a web UI (`ui/`) in a pywebview window, built to one `Sysmon.exe` with PyInstaller.

## Versions and releases

- `VERSION` holds major.minor. The patch number is the count of app commits since `VERSION` last changed, stamped in CI.
- A fix bumps the patch (leave `VERSION` alone). A feature bumps the minor (edit `VERSION`).
- Every push to `main` that touches the app publishes a release that auto-installs for users. Never push straight to `main`: open a pull request, wait for the Windows build and tests to pass, then squash-merge.
- Two feature PRs at once conflict on `VERSION`. Merge one, then rebase the next onto `main` and keep the higher number.
- Changes outside the build paths (`tools/`, `tests/`, `CLAUDE.md`, `previews/`) do not trigger a release.

## Before proposing a feature

- Read the setting rows in `ui/settings.js` (MOTION and DISPLAY list every visual effect), `README.md`, `installer.iss` (start with Windows, shortcuts) and the `.bat` files first. Scanlines, glow, heat haze, packet flow, grid drift, fan spin, drive lights, smoke and sparks already exist.
- Show visual ideas as mockups for the owner to pick before building.

## Code style

- Section headers `# --== NAME ==--` (JS/CSS `// --== NAME ==--`, `/* --== NAME ==-- */`), and one-line `# -= What it does =-` above each function.
- Keep comments to those headers. No multi-line comment blocks.
- UI text is upper case, in the 3270 terminal style.
- Colors come from the CSS variables in `ui/style.css` (theme palettes under `:root[data-theme]`). In canvas code use `color("--name")` or `tint("--glow-rgb", alpha)`, never a fixed `rgba(...)` of a theme color.

## Settings

A new setting needs: a default in `DEFAULT_CONFIG` (`parts/core.py`), the key in `EDITABLE` (and `UI_KEYS` if the page reads it, `CHOICES` for a pick list, `LIMITS` for a number range, `RESTART_KEYS` if it only applies after restart) in `monitor.py`, a row in `SETTINGS` in `ui/settings.js`, a line in `config.example.json` and a row in the README settings table. A new visual toggle also goes into the profiles (below).

- JS reads a toggle as `cfg.x !== false`. Anything that must hide or settle when it turns off cannot rely on `frame()`, which stops when `anim_fps` is 0: do it in `applyCfg()` or where the reading arrives.
- Keys kept in `config.json` but not editable: `width`, `height`, `pawnio_skip`, `fan_control`, `fan_curves`, `profile_custom`, `profile_rev`, `hold_version`, `bloat_kept`, `svc_kept`, `win11_kept`.
- `load_config` does not check types, so a hand-edited string where a number belongs can fail at start.

## Profiles

- `PROFILE_KEYS` in `monitor.py` is 3 speeds (`refresh_ms`, `anim_fps`, `fps_ms`) then every visual toggle, lightest to heaviest. The VISUALS slider in settings turns on the first N, and reads its length from the server.
- `PROFILES` holds MINIMAL, LOW, LIGHT, BALANCED, HIGH, MAXIMUM. `DEFAULT_CONFIG` must equal BALANCED (tested).
- BALANCED is the first 21 toggles: it leaves off the heaviest ones (grid drift, haze, warp stars, tilt), then rolling numbers and CRT. `tools/cost.py` (run by `cost.yml`) measures what each effect costs; the runner draws in software, so trust bundles more than single effects.
- Changing a stock preset's values: keep the old values in the `looks` list of `upgrade_profiles` (as `OLD_BALANCED`), so people on the old preset move to the new one. Reordering `PROFILE_KEYS`: add the old order to `OLD_PROFILE_KEYS`, because `profile_custom` is stored by position.
- A new visual toggle: add it to `PROFILE_KEYS` in weight order and a value in all six rows, add the old key list to `OLD_PROFILE_KEYS` under the old rev and pick it in `upgrade_profiles`, bump `PROFILE_REV`, and extend the test in `tests/proc_scan.py`. `upgrade_profiles` then moves anyone on a stock preset to its new version once; custom mixes stay as they are, and a saved custom profile is widened with the new keys' defaults. `crt_tube` is last and off in every preset.
- `AutoProfile` drops to `auto_profile_to` while a game runs or the CPU throttles. It changes `CFG` in memory only (`AUTO.saved` holds the real values); saving settings or cycling a profile releases it first.
- MINIMAL sets `anim_fps` 0, so `frame()` never runs there. The dials update straight from `setGauge` in that case.

## App map

- `parts/core.py`: paths (`DATA_DIR` is `%LOCALAPPDATA%\MerrickBro\Sysmon`, or `SYSMON_DATA`), `app_version()`, `DEFAULT_CONFIG`, `CFG`, `STATE`, `TOKEN`, `log()`.
- `parts/hardware.py`: LibreHardwareMonitor host and parsing, admin, drive fill, disk activity and GPU users (PDH), GPU throttle reasons.
- `parts/programs.py`: process table, CPU/IO/RAM users, program names, frozen apps, icons, kill.
- `parts/network.py`: ping and per-program network (ETW, needs admin). `parts/fps.py`: PresentMon FPS (needs admin). `parts/apps.py`: OBS and Parsec. `parts/specs.py`: component specs via PowerShell.
- `monitor.py`: `Collector.collect()` builds one snapshot (`cpu`, `gpu`, `ram`, `procs`, `net`, `disks`, `kinds`, `titles`, `fps`...) into `STATE["stats"]`; `DemoCollector` fakes it. Then settings, profiles, history and alert log, auto update, versions, the HTTP server and the window.
- HTTP: `/api/live` is a WebSocket push (polling takes over after 5 s of silence). GETs: stats, fps, icon, info, history, alerts, specs, sensors, versions, settings, config. POSTs need the `X-Sysmon-Token` header. `POST /api/range` saves only `detail_range`; the rest go through `/api/settings`, which also releases the auto profile.
- `ui/index.html` loads classic scripts in order app, detail, holo, fx, fun, settings; they share globals, and cross-file calls are guarded with `typeof fn === "function"`.
- `ui/app.js`: config and colors (`color()`, `tint()`), gauges, graphs, `render(s)`, the socket, the `frame(t)` loop, themes, boot, keys. `ui/detail.js`: the pop-out and specs screen. `ui/fx.js`: smoke, sparks, haze, liquid RAM, warp stars. `ui/fun.js`: snow, tilt, CRT tube (`applyFun` from `applyCfg`) and away mode (`awayTick` each second, `awayFrame` takes over `frame` while away; uses `idle_s`, the PC-wide idle seconds that `add_app` adds on Windows outside demo). `ui/holo.js`: WebGL part hologram. `ui/settings.js`: settings page, profiles, the find box (`findSettings`) and reset a tab (`resetTab`, defaults from `settings_view()["defaults"]`).
- A new key goes in `onKey` (`app.js`) and in `KEY_LIST` beside it, which fills the `?` key list.
- A new screen also gets a tile in `MENU` (`app.js`), the screen behind the MENU button and Tab. Its find box lists the tiles and every row of `SETTINGS`; `menuGo` opens the pick (`MENU_SIDE` clicks a side-panel button of the RAM pop-out).
- Windows notifications (`alert_toast` in `monitor.py`) go out through the pystray tray icon, so they need `tray` on. Pop-out graph hover is `graphHover` and `hoverMark` in `detail.js`.
- Sparks fire only while the main screen is being drawn (`fxLive` in `fx.js`); particles left from before a gap are dropped.
- `frame(t)` runs at `anim_fps`. With the pop-out open it draws only the pop-out and hologram; while away only the away hologram and warp; otherwise graphs, packets, LEDs, smoke, liquid, warp, snow and tilt. Keep it free of allocation and DOM writes unless a value changed (`setText`/`setHTML`).

## Gotchas

- Demo mode still closes a real Sysmon on the same port and saves to the real `config.json`. Set `SYSMON_DATA` to a scratch folder when testing saves.
- Demo data throttles CPU and GPU when `t % 40 < 12`; the TEMPERATURE label then blinks THROTTLING, so it can be missing from a screenshot.
- `tests/themes.py` only catches two fixed `rgba` values in app, detail, fx and style.css. It misses hex colors and `holo.js`/`settings.js`, so check by eye.
- The patch number counts commits over the `SHIPPED` paths, listed in both `parts/core.py` and `build.yml`. Keep them in step.
- The logon task is `Sysmon`; it was `MerrickBro Monitor` up to v2.51.1, so the uninstaller, `installer.iss` and `autostart.bat` also remove that one. The window title stays `MerrickBro Sysmon`, because `FindWindowW` looks it up and a folder window can be called `Sysmon`.

## Known issues (Dec 2026 review)

- No motion (`anim_fps` 0): liquid RAM, warp stars, smoke, packet dots and LEDs freeze on screen instead of clearing; fan spin and breathing borders keep animating.
- Fixed colors the theme test misses: `app.js` (blue `--warn` in graphs), `fx.js` top, `detail.js` `MAP_COLORS`.
- Breathing glow position is measured only when its level changes, so it is off after a resize or a `fill_window` change.
- Parsec user and host names go into `innerHTML` unescaped (`app.js`, `detail.js`); use `esc()`.
- No Host header check: `GET /api/config` returns the token, and `GET /api/next-monitor` moves the window with no token.
- `lhm_url` changes reach readings at once but the LHM host keeps the old URL until restart; it is not in `RESTART_KEYS`.
- An `installer.iss`-only push builds but reuses the last tag, since the file is not in `SHIPPED`.
- Auto update skips the SHA-256 check when GitHub gives no digest, and swallows per-file install errors.
- POST handlers catch only ValueError, TypeError and OSError, so a malformed JSON body drops the connection.
- `cpu_limit` and `port` have no settings row.

## Testing

- `python tools/check.py` runs every test that works off Windows, plus a syntax check of the UI scripts. A new test file goes in its `TESTS` and in `build.yml`.
- `python monitor.py --demo --server --no-admin` serves fake data at http://127.0.0.1:8790/ on any OS (add `?noboot`, `?theme=amber`).
- CI (`.github/workflows/build.yml`) runs the Windows-only tests, builds the exe and installer, and on pull requests saves screenshots of demo mode as the `previews` artifact. Check those before merging a visual change.
- `.github/workflows/shots.yml` runs on every app pull request: it shoots 18 views (`tools/shots.py`) of demo mode from the pull request base (before; the latest release on manual runs) and the branch (after) and pushes labelled before/after JPEGs to the `shots` branch under `pr-<number>/`. Read them with `git fetch origin shots:refs/remotes/origin/shots` and send the ones that changed with each tested change.
- Add each new test file to `build.yml` and to `TESTS` in `tools/check.py`.
- Bye bye bloat: list and keep-away switches live in parts/bloat.py. Each entry needs what (short upper-case line) and url (Microsoft's own page). Keep-away writes HKCU values, plus a Microsoft machine policy where nothing else works (a `regs` path starting `HKLM\`, as Widgets needs; admin only), and stores undo records in CFG bloat_kept; demo mode keeps state in bloat.DEMO.
- Extra services: the list lives in parts/services.py (`EXTRA`) and must never name anything in `ServiceMap.CRITICAL` (tested). Put services that depend on another before it in `names`. `app_entries` adds running services whose exe is outside the Windows folder as `app:<name>` keys, always unticked; `HANDS_OFF` leaves out security software, Edge and Sysmon. `Scm` talks to the service manager; stop is a plain stop request, keep-away sets start type 4 and stores `[name, old start, delayed]` in CFG svc_kept for `let_back`. Tests swap `services.SCM[0]` for a fake: no test may stop or reconfigure a real service.
- The ? card (parts/about.py, `what_post` in monitor.py, `#what` in the page): `facts` answers at once from this PC, `more` measures cost for 0.6 s and fetches web text unless `about_web` is off, `open` hands the page to the browser. The sandbox cannot reach the web sources, so read the `LIVE WEB TEXT` lines in the Windows test log after changing `web_text`.
- Rankings (parts/ranks.py, `ranks_view`/`ranks_post` in monitor.py, `renderRanks` in detail.js): off by default. `ui/ranks.json` is built by `python tools/ranks.py` from the Blender Open Data snapshot (CC0) and must stay real data, never invented numbers. UPDATE LIST reads only `LIST_URL` in the Sysmon repository. PassMark, TechPowerUp and Geekbench data may not be copied; those sites are browser links only. RAM is placed on the fixed scales in `RAM_SPEEDS`, not against a list. BUILD mixes CPU, GPU, RAM and the Windows drive by `BUILD_WEIGHTS`. QUICK TEST (`parts/bench.py`) runs only on the button, keeps the last 30 results in `bench.json`, and in demo mode fakes a result in memory.
- Startup list: parts/startup.py reads the Run keys and Startup folders, impacts from Windows StartupInfo logs (admin only), and turns items on or off through the StartupApproved values Task Manager uses. Demo state lives in startup.DEMO_STATE.
- Efficiency mode and priority: programs.MODES keeps a mode per program name and reapplies it to new pids in ProcWatch.read until Sysmon restarts. Protected and svc: names are refused.
- Phone view (`PhoneHandler` in `monitor.py`, logins in `parts/phone.py`) is look-only: it serves a fixed list of GET paths behind a cookie and no POST but the code login. `phone_code` lives in `config.json` and `phones.json` (token hashes only) in the data dir. Keep it off by default and LAN only.
- Mini window (`ui/mini.*`, `set_mini` in `monitor.py`) is a second pywebview window; `W`, the tray item or `/api/mini` toggles it.
- In-game overlay: drawing and rules in `parts/overlay.py` (Pillow, testable anywhere), the Win32 layered window and `overlay_loop` in `monitor.py`. It is click-through and never takes focus; keep it off by default, out of `PROFILE_KEYS`, and off the network.
- Fan control (`parts/fans.py`, `fans_post` in `monitor.py`, `renderFans` in `detail.js`, key F) stays locked until the user agrees in the page (`fan_control`, never in `EDITABLE`, so no settings file or settings POST can turn it on). Keep the 30% floor on every fan `FanControl.can_stop` refuses (the CPU fan Sysmon reads, and names matching `KEEP`: CPU, pump, AIO, GPU, board coolers); only the rest may be set to 0. Keep the 85°C release (75°C while any fan is off), the release in `kill_helpers` and the leftover list `fans_set.json`. Fan curves (`follow`, CFG `fan_curves`, tests/fan_curve.py) go through the same lock, floor and release: up at once, down after a 3°C drop and 5 s, and after a hot release only once the PC is 15°C under the limit. A fixed speed or BACK TO BOARD drops the fan's curve. It cannot be tested on CI: no runner has fans.
- Windows 11 screen (`parts/win11.py`, `win11_post` in `monitor.py`, `renderWin11` in `detail.js`, key B): `SWITCHES` are registry values written through `bloat.put`, with undo records in CFG `win11_kept` (UNDO SWITCHES puts them back). `APPS` are Store packages removed for the current user with `Remove-AppxPackage`; never list Edge, WebView2, the Store, runtimes or anything Sysmon or Windows needs (tested). A restore point is asked for before each run and Windows may refuse it. Uninstalls need a second click. OPEN WIN11DEBLOAT starts `tools/Win11Debloat/Win11Debloat.ps1` (MIT, fetched unchanged from its latest release in `build.yml`) in its own console; Sysmon never drives it. Tests swap `win11.RUN[0]` and `bloat.put`: no test may uninstall an app or write these values on a real PC.
- Health trends (`parts/health.py`, `health_tick`/`health_boots`/`health_view` in `monitor.py`, `renderHealth` in `detail.js`): one record per day in `health.json`, idle figures only after 60 s idle (`IDLE_LOAD`), weekly averages over `WEEKS`, drift limits in `DRIFT`. Boot seconds are `MainPathBootTime` of event 100 read once by PowerShell after start. Demo fakes 12 weeks in memory and never saves.
- Who is watching (`WATCH`, `watched`, `rest`, `slow_panels` in `monitor.py`): the collector takes a reading every 2 s while no live page, phone, mini window, overlay or held fan needs one (`rest_unwatched`), and reads NET, STORAGE and GPU users every fourth time while that panel is hidden and not open in the pop-out (`rest_hidden`; the page reports the open pop-out through `POST /api/look`). Set `STATE["stats"]` only through `publish`, which also wakes the live feeds. `tools/perf.py` (run by `perf.yml` on app pull requests) prints before and after numbers from a Windows runner.
- Drive checks (`parts/drives.py`, `drive_view`/`drive_post` in `monitor.py`, `driveExtra`/`loadDrive` in `detail.js`): the drive pop-out asks `GET /api/drive?d=C:` every 2 s. STATUS is `verdict()` of Windows `Get-PhysicalDisk` health and uncorrected error counts (read by PowerShell every 30 min) with LHM life left. SPEED TEST (`POST /api/drive`, button only) writes then reads a 1 GB file unbuffered in the data folder on the data drive, else the drive root, needs 3 GB free, deletes the file and keeps the last result per drive in `drivetest.json`. FILES runs the Kernel-File ETW session `SysmonFiles` (admin) only while that view asks, and stops 15 s after the last ask.
- Focus watch (`parts/focus.py`, started with the window): when a Sysmon window comes to the front it logs one `FOCUS` line for the next 8 s, at most once a minute: Sysmon's own disk reads and page faults, what Windows paged back in (`\\Memory\\Pages Input/sec`), all disk reads and the top other readers.
- Sleep while hidden (`Sleeper`, `window_seen` in `monitor.py`, `ui/sleep.html`): off by default. Anything that needs the page (tray Show, settings, mini off) must go through `raise_window`, which wakes it first. Nothing the backend does may depend on the page being loaded.
