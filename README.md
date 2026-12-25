# MerrickBro Sysmon

A fullscreen system monitor in the MerrickBro Terminal style, made for a 1920x1080 side monitor.
Clock, FPS with a frame graph, the top RAM user and fastest RAM riser, CPU and GPU load / temperature / clock / fan / power, RAM, network and drives.

![MerrickBro Sysmon on a real PC](previews/main.png)

Click a panel for its detail view:

| | |
| --- | --- |
| ![CPU detail](previews/cpu.png) | ![GPU detail](previews/gpu.png) |
| ![RAM detail with memory map](previews/ram.png) | ![Network detail](previews/net.png) |
| ![Drive detail](previews/drive.png) | ![Alert log](previews/alerts.png) |
| ![Settings profiles](previews/profiles.png) | |

## --== Recorder (J) ==--

Press **J** on the desktop dashboard or choose **Recorder** in the Tab menu.

- **Incidents** keeps the latest 20 clips in memory. Each covers up to 15 seconds before and 15 seconds after a frame of at least 70 ms, throttling starting, or a drop of at least half from 45 FPS or higher in the same app. Overlapping triggers share a clip. Frame spikes need Frame Time on. Select a clip, drag on a graph, or play the samples. The red line marks the trigger. Export JSON writes the current clip to Downloads, including program names. Closing Sysmon clears the in-memory clips.
- **History** plays back averaged samples from 10 minutes through 7 days. Throttle percentages show the share of samples flagged in each interval. Old history has gaps for new metrics. **G** also shows seconds with system throttling while a game was presenting frames.
- **Performance** shows the last 120 collector timings, frame-time percentiles for the followed app, sensor availability and sustained memory growth. A busy CPU thread or GPU is a hint, not proof of a bottleneck. The rough power estimate adds 40 W to CPU and GPU sensor readings for other components. It excludes PSU losses and may double count integrated graphics. Windows process allocations span adapters and may count memory more than once. GPU usage comes from the selected card.
- **Layout** saves panel order and relative widths per performance preset, with a separate custom slot. Drag within rows or use arrows. Widths share spare space after minimums. Scrolling and phone layouts keep their automatic sizing. Use Restore Default to clear the current preset.

## --== How it works ==--

- `monitor.py` collects stats every 500 ms by default and serves the page in `ui/` on `http://127.0.0.1:8790`.
- The readers live in `parts/`: `core` (settings, paths, version), `hardware` (LibreHardwareMonitor, disk and GPU counters), `network`, `programs` (process table, names, per-program CPU, IO and RAM), `fps` and `apps` (OBS, Parsec). `monitor.py` keeps the collector, history, settings, server and window.
- CPU load, RAM, network and drives come from `psutil` and always work.
- Temperatures, clocks, fans, power and GPU stats come from **LibreHardwareMonitor**'s built-in web server (bundled in the release zip).
- FPS comes from **PresentMon** (bundled in the release zip). It follows the focused window; when that window draws nothing (or Sysmon itself is focused) it keeps the last focused app, else the busiest one. Click the app name under the FPS number to pin it to any app that is drawing frames (or back to AUTO); a pinned app shows 0 while idle and goes back to auto 10 s after it stops.
- The window is a borderless fullscreen `pywebview` window on the monitor set in `config.json`.

## --== Install ==--

Download `Sysmon Installer.exe` from the [latest release](https://github.com/MerrickBro/Sysmon/releases/latest) and run it. It installs Sysmon, adds it to the Start menu and to Windows' installed apps (uninstall from there, or from Sysmon's settings), and can add a desktop shortcut and start Sysmon when you sign in. The installer is not code-signed, so Windows SmartScreen may ask once: `More info`, then `Run anyway`.

Or without installing:

1. Download `Sysmon-windows.zip` from the same release.
2. Extract it anywhere.
3. Run `Sysmon.exe`.

Nothing else to install. No Python, and LibreHardwareMonitor and PresentMon come in the zip (`tools/`).

- **Admin prompt.** Sysmon asks Windows for admin rights on every start, from the exe and from `start.bat` alike. Without them the title bar shows `[ ! NOT ADMIN ]`; click it to relaunch with admin rights. FPS, per-program network use and the sensors need them. Say no (or start with `--no-admin`) and it still runs with what works without them. `autostart.bat` adds a logon task that starts it with admin rights and no prompt.
- **Sensor driver question.** Temperatures, fans and power need the PawnIO driver, which LibreHardwareMonitor uses to read the hardware. If it is missing, the title bar shows `[ ! NO SENSOR DRIVER ]` and Sysmon asks once whether to install it. `INSTALL` downloads the official PawnIO installer, checks its signature and runs it; `NOT NOW` keeps everything else working and the tag stays clickable.
- **LibreHardwareMonitor.** If one already answers on `lhm_url`, Sysmon uses it. Otherwise it starts the bundled copy hidden in the tray with the web server on, and closes it again on exit. Turn that off with `lhm_auto`. If LHM crashes or stops answering for 30 s, Sysmon restarts it; after 3 restarts in 10 minutes it waits and the title bar shows `[ ! LHM KEEPS STOPPING ]`.
- **Settings and history** live in `%LOCALAPPDATA%\MerrickBro\Sysmon`, so a new version in a new folder keeps them.
- **Updates.** The title bar shows the version and `[ UPDATE vX.Y.Z ]` when a newer one is out. `auto_update` installs new releases by itself. `[ CHECK FOR UPDATES ]` at the bottom of the settings screen asks GitHub right away, and in the exe turns into `[ INSTALL vX.Y.Z ]` when a newer release is out.

Every update to `main` publishes a new release automatically. Versions read `vFEATURE.FIX` after the first number: a new feature raises the middle number (`v2.1.0`), a fix raises the last (`v2.1.1`). The middle number lives in the `VERSION` file; the build counts the fixes since it last changed.

**Uninstall.** Press `[ UNINSTALL ]` at the bottom of the settings screen, or run `Uninstall.bat` (or `Sysmon.exe --uninstall`). It asks first, then closes Sysmon and removes its logon task, desktop shortcut and program files. Two more questions, both defaulting to No: delete your settings and history, and remove the PawnIO driver (other hardware tools use it too). Files of your own in the folder are left alone. `--uninstall --yes [--purge] [--pawnio]` runs it without questions.

The bundled tools keep their own licenses, listed in `tools/THIRD-PARTY.txt`.

## --== Run from source ==--

1. Install Python 3.10 or newer from python.org (tick "Add to PATH").
2. Run `setup.bat` once.
3. Sensors: put a [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases) folder in `tools/LibreHardwareMonitor/` and Sysmon starts it for you, or run your own with `Options > Remote Web Server > Run` (port 8085).
4. FPS: download the PresentMon console exe from [PresentMon releases](https://github.com/GameTechDev/PresentMon/releases), rename it to `PresentMon.exe` and put it in `tools/`.
5. Run `start.bat` (as admin for FPS and sensors). `build.bat` builds the exe yourself.

## --== Keys ==--

- `Ctrl+Alt+M`: move to the next monitor from anywhere, even when Sysmon is not focused. The choice is saved to `config.json`. Change it with `hotkey` in the config.
- `Ctrl+Alt+P`: step to the next profile from anywhere (MINIMAL up to MAXIMUM, then your CUSTOM mix if you have one). The choice is saved. Change it with `profile_hotkey`.
- `M`: same, while Sysmon is focused.
- `move.bat`: same, from a script or a Stream Deck button.
- `I`: show which display it is on. Inside a part pop-out it opens that part's specs instead.
- `V`: versions pop-out (also a click on the version in the title bar). Lists every release with its changes. `[ SWITCH ]` installs that build and restarts; it shows for v2.11.0 and newer, since those can switch back. Switching to an older build pauses `auto_update` until you switch to the newest or press the update tag.
- `Ctrl+Alt+O`: show or hide the in-game overlay from inside a game, when `overlay` is on. Change it with `overlay_hotkey`.
- `W`: mini window, a thin always-on-top strip with FPS, CPU, GPU, RAM and ping. Drag it to move it; double-click it (or `Esc`) to open Sysmon again. Also Mini window in the tray menu.
- `S`: settings screen (also the gear symbol in the title bar or Settings in the tray menu). Changes are saved to `config.json`; ones marked `*` apply after **SAVE + RESTART**. Press `/` (or click the find box above the tabs) and type to find a setting: tabs without a match dim, the rest show how many match, and every match shows in one list you can change right there. `Esc` clears the find first. Each tab has `[ RESET THIS TAB ]` at the bottom: the first click says what would change, a second click within 5 s puts the tab back to its defaults, and nothing is kept until **SAVE**. The monitor and the OBS password stay as they are.
- `Tab` or MENU in the title bar: every screen in one list, with a find box for screens and settings.
- `?`: the key list (also the question mark symbol in the title bar), with the hotkeys you set. `Esc` or `?` closes it.
- `C`: in a specs pop-out, copy every part to the clipboard as plain text to paste in a chat or forum post (also `[ C ] COPY ALL SPECS`). It has the CPU, board and BIOS, graphics card with VRAM and driver, RAM, main display, every drive, every network adapter and Windows, with no MAC or IP addresses.
- `Esc`: close (the key list, then the specs pop-out, then the part pop-out).

## --== Panels ==--

- Title bar: settings, alerts and Parsec are symbols (a cog, warning sign, two screens). Hover one for its name and key.
- Settings tabs each have a small symbol beside the name: a person for PROFILE, a screen for DISPLAY, a gauge for SPEED, a wave for MOTION, a window for PROGRAMS, a thermometer for TEMPERATURES, a warning sign for ALERTS, a plug for SOURCES and a tag for LABELS.
- Color themes: Settings > Display > COLOR THEME picks BLUE (the default), AMBER, GREEN, WHITE, RED, PURPLE, PINK, CYAN or CUSTOM. The screen changes as you pick, and CANCEL puts it back. Saving keeps it, graphs and pop-outs included, without a restart.
- Small windows: when the window is smaller than the normal layout, panels go two a row and the screen scrolls (Settings > DISPLAY > SMALL WINDOWS, or SHRINK TO FIT for the old way).
- Phone view: with PHONE VIEW OVER WI-FI on, a phone on the same Wi-Fi scans the QR code in Settings > DISPLAY, types the 4-digit code and sees the panels stacked one per row. It can look, not change anything. Off until you turn it on.
- Custom theme: pick a MAIN COLOR and an ACCENT COLOR under the theme row and Sysmon builds the rest of the palette (panels, frames, dim text, glow) from them. Very dark picks are lifted so text stays readable, and warning colors move away from your main color so they still stand out.
- Scroll bars: thin square bars in the theme color, matching the Discord terminal theme; they brighten when you hover the list.
- Fill the window: the panels stretch to fit wide and tall screens (up to 32:9 wide or 4:3 tall) instead of leaving black bars. Settings > Display > FILL THE WHOLE WINDOW turns it off for the fixed 16:9 layout.
- Peak marks: the CPU and GPU dials keep one amber tick lit at the highest load of the last minute, so a short spike stays visible after it passes. Settings > Motion > PEAK MARK ON CPU / GPU DIALS turns it off.
- Boot screen: a big SYSMON logo, a memory test counting up to the real RAM, then a line for each real part (CPU, GPU, RAM, drives, network, sensors, FPS counter, OBS) typed out with OK, or LATE / MISSING in amber for a source that has not answered. Any key or click skips it. It ends by folding into a bright line that opens onto the panels, like an old TV switching on.
- Start-up show: after the boot screen the panels flicker on one by one, then the CPU and GPU dials sweep to full and settle on the real reading, like a car dashboard.
- Pop-outs open from a thin bright line and fold back into one when closed; their graphs draw in from left to right behind a glowing scan line, also when you change the range.
- Liquid RAM: the RAM panel fills like a tank to the memory load. The level springs to new readings, the surface sloshes and tilts when memory moves, and a few bubbles rise, more as it fills.
- Warp stars: stars stream out from the middle of the screen behind the panels, which turn slightly see-through, faster as your FPS climbs. Three styles: soft streaks, drifting dust, or streaks only near the edges.
- Neon bloom: once a bar or dial passes half, the front of its lit part starts to glow, growing smoothly to full glow at 100%. Panels, frames and numbers never glow.
- Key flash: pressing S, A, P or V (or clicking the label) flashes that label in the title bar.
- Theme fade: switching color themes crossfades over half a second instead of snapping.
- Each of these has its own switch under Settings > Motion, and all of them stay off when animation is set to 0 FPS.
- Click the FPS panel for a graph per app drawing frames (top 5, with average and 1% low), plus the followed one. Per-app FPS is kept in history, so every range works.
- Auto FPS source: a game you have focused, then any game, then the focused app, then OBS. Spotify, Discord, browsers, launchers, OBS and similar apps only count as games if nothing else is drawing frames. It switches only after the better choice holds for 2 seconds, and a game keeps its place through up to 5 seconds of no frames, such as a loading screen. FPS is timed from when each frame was presented, not when PresentMon reports it, so it stays steady when reports come in bursts. Click the app name to pin one instead.
- Click CPU, GPU, RAM, NET or a drive for a full-screen detail view with graphs (min / max, opening on the last minute) and every LHM sensor for that part. Click or `Esc` to go back.
- CPU, GPU, RAM and NET views list up to 80 programs in a scrolling list, each with a number and a percentage (memory and share of RAM, CPU and memory, GPU load and VRAM, down / up and share of traffic) and its process count. Programs are shown by their Windows description, as in Task Manager (`AUDIODG` reads `WINDOWS AUDIO DEVICE GRAPH ISOLATION`); hover a row for the file name. Program memory is the private working set, the same number as Task Manager's Memory column, so memory shared between an app's processes is not counted more than once. Click a program twice to kill it; the list holds its order while the mouse is over it or a kill is armed.
- While OBS records without streaming, the clock panel's third OBS row shows SPACE: how long until the recording drive fills at the rate the file grew over the last minute. It turns amber under 30 minutes and pink under 10, when it also joins the alert bar. The OBS view adds RECORDING GROWS (GB an hour) and SPACE LASTS, and BITRATE follows the recording when not live.
- On NVIDIA cards the GPU view adds ENCODER and DECODER load (from `nvidia-smi dmon`), so a recording stutter can be traced to NVENC or to the game.
- RAM view lists SLOW GROWERS above the programs: anything whose memory climbed steadily over the last hour (sampled once a minute, at least 48 MB and 15% up, rising in five of six stretches), with how much it gained and its rate per hour. Needs 20 minutes of running first and starts over when Sysmon restarts.
- BYE BYE BLOAT, beside SLOW GROWERS in the RAM view, lists Windows extras that are running (Widgets, Phone Link, Copilot, Cortana, Clipchamp, Game Bar, Xbox app, Teams, the new Outlook, Dev Home, Edge, OneDrive) with a short line on what each is. Tick what to end; KEEP THEM FROM COMING BACK also switches off their background and startup switches for your user (no admin, nothing uninstalled), and LET BACK undoes it. Game Bar and the Xbox app start unticked and warn that some games need them.
- WINDOWS 11 (key `B`) is a screen of switches and apps. SWITCHES turns off Copilot, Recall, Click to Do, AI in Paint and Notepad, Start menu recommendations, lock screen tips, offers, Bing in Start search, search highlights, optional usage data, the ad ID and activity history; UNDO SWITCHES puts back what Sysmon changed. UNINSTALL removes preinstalled Store apps for your account (Clipchamp, News, Weather, Solitaire, Feedback Hub, Dev Home, To Do, Microsoft 365 Copilot, the new Outlook, Copilot, Teams, Phone Link, Xbox app, Game Bar) and asks twice. Sysmon asks Windows for a restore point first. Removed apps can be installed again from the Microsoft Store. OPEN WIN11DEBLOAT starts the bundled [Win11Debloat](https://github.com/Raphire/Win11Debloat) script in its own window for everything else it offers.
- EXTRA SERVICES, in the same list and behind STOP EXTRAS on the WINDOWS SERVICES heading, covers Windows services most PCs can run without: Xbox Live, usage data (Connected User Experience), SysMain, offline maps, geolocation, error reporting, Fax, Retail Demo, Remote Registry, Media Player sharing, Windows Search and the Print Spooler, the NVIDIA containers, Bluetooth, smart cards, network discovery, VPN and about thirty more, plus Dell TechHub and Dell SupportAssist on Dell PCs. FROM YOUR PROGRAMS adds the running services that installed programs brought along (updaters, launchers); antivirus and Edge are left out. Only the ones that are running show. Anything you may depend on starts unticked and says what stops. Stopping needs admin. KEEP THEM FROM COMING BACK sets a service to never start and remembers how it started before; LET BACK restores that.
- The ? beside a bloat, service or startup row opens a card in Sysmon: the file, its maker and whether Windows trusts its signature, how it starts, what it uses right now (memory, CPU, disk, measured over half a second), what a startup item costs while Windows starts, and a short description fetched from the web (Microsoft's page for the listed programs, DuckDuckGo's instant answer or Wikipedia for anything else, shown only when it is about that program). OPEN IN BROWSER shows the full page.
- RANKINGS (key `K`, off until you turn on HARDWARE RANKINGS on the PROGRAMS tab) places your CPU and GPU against [Blender Open Data](https://opendata.blender.org/), the public CC0 list of Blender benchmark runs: rank among all models, the share of benchmarked parts that are slower, the two neighbours and where the part sits in the spread. The score is rendering speed, not game FPS. DRIVE places the Windows drive by its type (HDD, SATA SSD, NVMe), or by its measured write speed once QUICK TEST has run. BUILD is one rating out of 100 for the whole PC (CPU 35%, GPU 35%, RAM 15%, drive 15%) and names the part that holds it back. QUICK TEST takes about five seconds: compression on one thread and on all of them, a memory copy, and a 256 MB file written to the Sysmon data folder and removed again; results are kept in `bench.json` there. RAM has no public list, so it is placed on fixed scales: size from 4 to 128 GB and speed within its DDR generation. The list ships inside Sysmon and works offline. UPDATE LIST fetches a newer copy from the Sysmon repository, and the GEEKBENCH, PASSMARK and 3DMARK buttons open that part in your browser. Nothing else on the screen goes online.
- HEALTH (key `H`) shows slow changes over twelve weeks: idle temperature, drive life, boot time and memory at rest. Each card says whether its figure is steady or drifting. Boot times come from the Windows Diagnostics-Performance log, so past starts show at once; the other lines fill in as days are recorded.
- Cooling check: degrees above a 25°C room per watt, measured only under real load (CPU from 40 W, GPU from 60 W). Lower is better. The CPU view graphs it and both views compare today with the last 7 and 30 days, kept per day in history.json for about a year, so a repaste or new cooler shows up as a drop. A warmer or cooler room moves the figure a little.
- Drive views list the programs reading and writing right now under the health figures. Windows reports this per program, not per drive, so the list covers all drives and also counts pipes between programs. Sysmon leaves itself out, because its own figure is almost all pipes from its helpers.
- RAM view has a memory map: each block is a slice of RAM, colored by program. Hover a program to light up its blocks. Blocks flash at random, more often the busier their program is (its CPU use and how fast its memory is changing); suspended programs stay still.
- The FPS pop-out lists the last six sessions of the followed game (or the last one played) with average FPS and 1% low, and how the latest compares with the five before it. ALL opens every session. It needs `game_history` on.
- Drive views graph used space, zoomed in so small changes show. A drive that has grown by at least 1 GB over the last hours shows the space left and the time until it is full on its row, and FULL IN in its view, at that rate, worked out from up to 6 hours of samples once a minute after at least an hour. It shows only when that is under 14 days, amber under 3 days and pink under 1.
- Running start.bat (or Sysmon.exe) again closes the copy that is already running and starts fresh.
- The window has no taskbar button. Its icon sits in the tray (hidden icons): double-click to show, right-click for Next monitor or Quit.
- CPU shows a bar per thread and the top CPU user. NET pings your router (the `.1` of your subnet) and 1.1.1.1; the dashed amber line on its graph is ping. The NET popout lists programs by download and upload, read from the Windows kernel network trace (needs Sysmon running as admin, same as FPS).
- Each part popout has a `[ I ] SPECS` button (or press `I`) that opens a specs popout on top of it, with everything Windows reports for that part, read when Sysmon starts and refreshed at most every 10 minutes. Long pages scroll with the wheel or the scroll bar. The part popout stays dimmed behind it; `Esc`, `[ ESC ]` or a click beside it goes back. Rows Windows leaves blank are hidden, and a few (Secure Boot, TPM) only show when Sysmon runs as admin:
  - CPU: name, cores and threads (and enabled cores if some are off), base clock, socket, maker, architecture, family / model / stepping, virtualization, L1 / L2 / L3 cache, then the PC maker and model, board and revision, BIOS version, date and maker, SMBIOS version, UEFI or legacy boot, Secure Boot, TPM version, and Windows edition, version with full build, architecture and install date.
  - GPU: name, VRAM, maker, driver version and date (NVIDIA cards also show NVIDIA's own driver number), chip, PCI vendor and device ID, the main display's resolution, refresh rate, max refresh and color depth, a table of every connected screen with its name, maker, size in inches and year made, and a table of every graphics adapter Windows lists with its driver.
  - RAM: installed size, type (DDR4, DDR5), running speed next to its rated speed, slots used out of slots on the board, voltage, the most the board supports, ECC, and a table of sticks with slot, size, maker, part number, speed and rank.
  - Drive: model, NVMe / SATA / USB and SSD / HDD, sold capacity, spindle speed for hard drives, firmware, Windows' health status, GPT or MBR, partition count, boot / system drive, sector sizes, other letters on the same drive, then the volume label, file system, size, used and free space, and a table of every drive letter with its health and the open one marked.
  - NET: adapter, link speed, duplex, MTU, maker, type, driver version, date and provider, IPv4 address and subnet, gateway, DNS, whether the address is automatic, DHCP server, DNS domain, and for Wi-Fi the network name, signal, Wi-Fi standard, band, channel, rates and security, plus a table of every network connection with the live one marked. MAC and IPv6 addresses stay off the screen.
  - FPS: the graphics card, the main display's resolution, refresh rate, max refresh and color depth, and the table of connected screens.
- The specs popout sits on the right with a column on its left: a framed point cloud hologram of the part on top and four big live numbers under it (VRAM, temperature, clock and fan for the graphics card, for example). The hologram of the part turns slowly: a graphics card whose fans spin with the real fan speed, a processor with its pins, the memory sticks you have with a light bar that ripples with RAM load, an M.2, SATA SSD or hard drive (the platter spins), an ethernet jack or Wi-Fi antennas that blink and send out waves faster with traffic, or a monitor. With `holo_heat` on, its color glides from ice blue at idle through pale white to orange and red as the part nears its hot mark (load for memory and drives, traffic for the network); off, it keeps the theme color and only warms at the hot spots. It only draws while the specs popout is open. Turn it off with `hologram` and the numbers stay.
- A drive popout shows that drive's health from LHM's SMART data: life left, temperature, power-on hours, power cycles and total data written / read. Drives are matched to letters by physical drive number.
- The drive popout also shows a STATUS (GOOD, CAUTION or BAD, from Windows drive health, uncorrected errors and life left), a SPEED TEST button (writes and reads a 1 GB file, then deletes it; needs 3 GB free), and a FILES view of which program reads or writes which file on that drive (needs admin; runs only while the view is open).
- Popout graphs can show the last 1, 10 or 30 minutes, 1, 6, 12 or 24 hours, or 7 days: press `R` or click the range in the header. They open on the range you picked last, and it is saved to `detail_range` so it stays after a restart. Sysmon keeps 5-second averages for an hour, 30-second averages for a day and 5-minute averages for a week in `history.json` (saved every 5 minutes and on exit). After a restart the 1M and 10M graphs fill in from that history, and time when Sysmon was closed shows as a faint dotted line.
- Hover a popout graph to read every graph at that moment: a dashed line, a dot and the value on each graph, with the time and how long ago on the first one.
- Press `A` or click the warning symbol in the title bar (or the red alert tag) for the alert log: every time CPU/GPU temp, RAM, a full drive or throttling crossed its limit, with the peak, how long it lasted and what was running. Kept in `history.json`, last 300 events.
- OBS: turn on OBS's WebSocket server (Tools > WebSocket Server Settings), then put its password in Settings > Sources. While OBS is open, the clock panel swaps BOARD/TEMP for LIVE/REC time, frames LAGGED from rendering (R) and encoding (E), and network DROPPED frames. Counts are since going live or recording, otherwise since OBS started; they turn amber at 0.5% and pink at 2%. Click them for graphs, bitrate, congestion and OBS CPU.
- Motion: drive R/W labels flicker like HDD lights with real reads and writes, fan icons spin in step with their RPM (scaled so it reads), a soft cursor sweeps the main graphs, and a faint grid over the screen drifts faster and brightens with CPU/GPU load.
- Parsec: press `P` or click the two-screens symbol in the title bar, log in once (the password goes straight to Parsec and is not saved; only the session is kept in `parsec_session.json`, which is gitignored). Put the names to watch in Settings > Sources > PARSEC WATCH (`name` or `name#id`; saved only in your local `config.json`). Every 30 s Sysmon reads the computers shared with you; when a watched person's computer is online the symbol lights up with `NAME ON` beside it and a toast pops up. This uses Parsec's unofficial API, so it may break if Parsec changes it.
- A panel pulses red and the title bar shows `[ ALERT ]` when it passes a limit in `alerts`: CPU 90°C, GPU 85°C, RAM 90%, a drive 97% full.

## --== PROCS ==--

- Click a program name, then click it again within 3 seconds to kill every process with that name. Windows system processes like `svchost` are protected.
- When a program's window stops responding (Windows' "Not Responding"), the top bar shows `[ ! DISCORD FROZEN 12S ]` in amber and the program turns amber in every list. Suspended programs in the PROCS list show there too (red in the lists). Both are logged (`NOT RESPONDING`, `RESPONDING AGAIN`).
- Sysmon's own processes (pythonw or Sysmon.exe, its WebView2 window, nvidia-smi and PresentMon) are grouped as one program named `MERSYSMON` in every list, so its real total use is easy to spot. Other apps' WebView2 processes stay under `MSEDGEWEBVIEW2`. Killing it from the list (click twice) closes Sysmon cleanly, the same as Quit in the tray menu. The RAM panel's bottom row shows its share of the PC's CPU, its memory and the average time per update, and turns amber at 10% CPU or 300 ms. Its nvidia-smi and PresentMon are closed when Sysmon exits, and any left behind by a crash are cleaned up on the next start.
- Killing programs that run as admin needs Sysmon to run as admin, which `autostart.bat` sets up.
- Names turn red when the program is suspended (every process of it is paused, like a sleeping Store app).
- Show only one program: right-click a program and pick SHOW ONLY THIS PROGRAM, or use the ALL PROGRAMS picker beside a pop-out's title. The pop-out draws that program bright with the whole PC dim behind it, shows `ONLY <NAME> X` to clear it, and tags cards that can only show the whole PC with WHOLE PC ONLY.

## --== Config ==--

The settings screen opens on a PROFILE tab with six presets from lightest to heaviest: MINIMAL, LOW, LIGHT, BALANCED (the defaults), HIGH and MAXIMUM. A profile sets reading speed, animation FPS, FPS counter speed, program icons and the motion switches; changing any of those yourself shows CUSTOM, and clicking CUSTOM brings your own mix back. Under the list are four sliders, SCAN SPEED, GRAPH FPS, FPS COUNTER SPEED and VISUALS, for the same settings; right is always faster and busier.

Settings live in `config.json` in one shared folder, `%LOCALAPPDATA%\MerrickBro\Sysmon`, together with `history.json` and `parsec_session.json`. `Sysmon.exe` and a copy run from source both use that folder, so switching between them (or unzipping a new release anywhere) keeps your settings and history. The first start copies any of those files that sit next to the app into the shared folder; the originals are left alone and no longer read. The settings screen shows the folder at the bottom. Set the `SYSMON_DATA` environment variable to use another folder. `PresentMon.exe` is also found there. To edit by hand, copy `config.example.json` to `config.json` in that folder. On Linux and macOS the files stay next to the app.


| Key | What it does |
| --- | --- |
| `monitor` | Windows display number, as shown in Settings > Display > Identify. `list-monitors.bat` prints them. |
| `fullscreen` | Borderless fullscreen on that monitor. |
| `on_top` | Keep above other windows. |
| `refresh_ms` | How often readings update (default 500). Network speed and drive activity (ACT, R, W) always update once a second and FASTEST RISE once every 3 seconds, to match their units. |
| `anim_fps` | Frame rate for the smooth graph and gauge motion (default 25, `0` = off). |
| `fps_ms` | How often the FPS number updates, separate from the other readings (default 125). The FPS graph still moves with `refresh_ms`. |
| `smoke` | Pixel smoke rising off panels that run hot or full: CPU/GPU between `temp_warn` and `temp_hot` (with embers and a faint heat haze), RAM in the last 10% before `alerts.ram`, drives by activity (ACT from 50% up, full strength at 95%) (default on). |
| `sparks` | A bright spark bursts out of a panel's top left corner when its load (CPU, GPU, RAM or a drive's ACT) climbs more than 50 points within 2 seconds, at most once every 4 seconds per panel (default on). |
| `roll_numbers` | Temps, clocks, fan speeds, RAM % and network rates count toward each new reading instead of jumping. Costs some CPU in the window (default off). |
| `breathe` | Panel frames breathe amber past their warn level and pink past hot: CPU/GPU by `temp_warn`/`temp_hot`, RAM at 75/90%, storage at 90% / `alerts.disk_full` (default on). |
| `spring_gauges` | CPU and GPU dials swing to the new load and settle with a little overshoot (default on). |
| `debug_log` | Verbose sysmon.log: every reading once a minute plus UI clicks (default off). |
| `memory_trace` | Diagnostic, needs a restart: opens the window's debugger on 127.0.0.1:9229 and logs which allocators hold the page's memory, 2 minutes after start and then every 10 minutes (default off). Turn it off again when done. |
| `auto_profile`, `auto_profile_to`, `auto_profile_on` | Off by default. When on, Sysmon drops to a lighter profile (`minimal`, `low` or `light`) after a game has been running or the CPU has been throttling for 5 seconds, and goes back to your own settings 30 seconds after that ends. `auto_profile_on` picks the trigger: `both`, `game` or `throttle`. It only ever makes settings lighter, and nothing is written to `config.json`. |
| `lhm_auto` | When no LibreHardwareMonitor answers on `lhm_url`, start the copy in `tools/LibreHardwareMonitor/` hidden, with its web server on, and close it on exit. Default on. |
| `update_check` | A while after start and then every 6 hours, asks GitHub for the newest release. The title bar shows the running version, and `[ UPDATE vX.Y.Z ]` when a newer one is out (click it for how to get it). Nothing is downloaded. Default on. |
| `auto_update` | Release build only (`Sysmon.exe` from the Releases page): a minute after start and then every 6 hours, checks GitHub for a newer release, downloads it, checks its SHA-256 against the release, swaps the exe and restarts. `config.json`, history and logs are never touched. Default off. When running from source, use `git pull`. |
| `typewriter` | TOP USER, FASTEST RISE and the FPS app name type themselves out when they change (default on). |
| `haze`, `packet_flow`, `drive_leds`, `fan_spin`, `grid_drift` | Separate switches for the heat haze over hot panels, the packets streaming past the NET arrows, the drive R/W lights, the spinning fan icons and the drifting background grid (default on, except `haze` and `grid_drift`). |
| `icons` | Program icons beside TOP USER and FASTEST RISE and in the hover card (default on). |
| `kind_symbols` | The type symbol in front of each program in the popout lists, and its legend (default on). |
| `group_helpers` | Count helper processes under the app that launched them, as Task Manager does (default on). Off lists every exe under its own name. |
| `split_services`, `service_min_mb` | Split Host Process into its Windows services; a service gets its own row once it uses `service_min_mb` (default on, 8). Off shows one protected Host Process row. |
| `hover_card`, `hover_ms` | The details card when hovering a program, and how long to hover before it opens (default on, 250). |
| `about_web` | The ? card fetches a short description from the web when it opens (default on). Off keeps the card to what this PC knows. |
| `rankings` | The RANKINGS screen on key `K` (default off). |
| `health_log` | Keeps one record a day in `health.json` in the data folder: CPU and GPU temperature and memory in use while the PC has sat idle for a minute, drive life and hours, and how long Windows took to start. Key `H` shows twelve weeks of it (default on). |
| `alert_health` | Raises a HEALTH alert, at most once a week per figure, when idle temperature is up 3°C, boot time up 5 seconds or idle memory up 1 GB over the recorded weeks (default off). |
| `rest_unwatched` | While no page, phone, mini window or overlay is showing readings (the window is asleep, for example), take a reading every 2 seconds instead of every `refresh_ms`. Alerts and history carry on (default on). |
| `rest_hidden` | Readings for the NET, STORAGE and GPU-users panels come every fourth time while that panel is off the main screen and not open in the pop-out (default on). |
| `graph_scale` | How the "X of Y" popout graphs are drawn (RAM IN USE, PAGE FILE, COMMIT, drive USED SPACE). `full` (default) runs from 0 to the real maximum, so the height of the line matches the X/Y number. `zoom` shows a narrow window around the recent values so small changes stand out. |
| `graph_style` | How graphs are drawn: `line` (default), `bars` or `blocks`. |
| `detail_range` | Graph range a popout starts on: `1m`, `10m`, `30m`, `1h`, `6h`, `12h`, `24h` or `7d` (default `1m`). Picking a range with `R` saves it here. |
| `show_specs` | The `[ I ] SPECS` button, `[ C ] COPY ALL SPECS` and specs popout in each part popout (default on). |
| `hologram` | A rotating point cloud hologram of the part in a framed box left of the specs popout, drawn on the GPU (default on). |
| `holo_heat` | The hologram's color follows the part's temperature, ice blue to orange, easing smoothly (default on). |
| `liquid_ram` | The RAM panel fills like a sloshing tank to the memory load (default on). Off when animation FPS is 0. |
| `warp_stars` | Stars streaming behind the panels, faster with higher FPS (default off). Off when animation FPS is 0. |
| `warp_style` | `soft` (short dim streaks), `dust` (drifting dots) or `edge` (streaks only near the edges). Default `dust`. |
| `snow`, `snow_when` | Snowflakes fall over the screen and pile up on the panel tops; panels over 50 °C melt their pile and drip, faster as they near the hot mark (default on). `snow_when` is `december` (default) or `always`. Off when animation FPS is 0. |
| `tilt` | Panels lean up to 6° toward the mouse with a soft sheen where it points, and settle flat when the mouse rests (default off). Off when animation FPS is 0. |
| `crt_tube`, `crt_strength` | An old CRT tube over the whole screen: rounded dark glass edges, a red and blue color fringe on text, deeper scanlines and a faint flicker. `crt_strength` is 10 to 100 (default 60). Off by default in every profile, as it costs some GPU. |
| `away_mode`, `away_min` | When the PC has had no key or mouse input for `away_min` minutes (default 10), the panels fade into a big clock with a slowly turning graphics card hologram. Any mouse move or key wakes it. Never while a game is running (default on). |
| `neon_bloom` | The leading lit segments of any bar or dial over 50% glow, more as it nears 100%. Off when animation FPS is 0 (default on). |
| `fps_source`, `fps_switch_s` | What the FPS counter follows on AUTO. `games` picks focused game, then any game, then the focused app, then OBS, and switches once a better pick has held for `fps_switch_s` seconds (default 2). `focus` follows the last focused window that is presenting frames and keeps it while focus sits on something that presents none. |
| `parsec_s` | Seconds between Parsec friend checks (default 30, minimum 10). |
| `show_throttle`, `show_frozen` | Show the THROTTLING label and the FROZEN tag in the top bar (default on). Throttling still goes to the alert log, and both still go to sysmon.log. |
| `alerts.commit` | Committed memory as a % of the commit limit (RAM plus page files) that raises a COMMIT LIMIT alert (default 90, `0` = off). When the limit is reached Windows refuses new memory and programs crash, even if RAM is not full. The RAM popout shows it as COMMITTED. |
| `alert_toasts` | Show a Windows notification when an alert starts: one per alert, and not again for the same alert for 10 minutes (default off). It comes from the tray icon, so it needs `tray` on. |
| `frame_time` | In the FPS pop-out, the followed app gets a wide card and a FRAME TIME graph under it: every frame of the last minute, with each hitch marked, plus 1% low, 0.1% low and a stutter count measured from the frames themselves (default on). |
| `cores_card` | A CORES card at the bottom of the CPU pop-out: load per thread, and temperature per core on CPUs that report one (Intel does; most Ryzen chips report a single temperature) (default on). |
| `game_history` | Keeps a record of every game session on this PC only (`games.json` in the data folder): time played, average FPS, 1% low, time under 30 FPS and GPU peak. Press `G` for the GAMES screen, with 7 day, 30 day and 1 year totals; click a game for its sessions (default on). |
| `batteries` | Shows the laptop battery and Bluetooth devices that report a battery level, in the NET pop-out and as a title bar tag when one is at 30% or less. Bluetooth levels are read every 5 minutes (default on). `alerts.battery_low` raises BATTERY LOW at that % (default 15, `0` = off). |
| `net_every`, `storage_every`, `gpu_every` | Settings > Speed. Sample network traffic, drives and GPU processes every 1–20 scans. At 1, GPU processes use the regular 3-second cache. Hidden panels may update less often. |
| `panel_layouts` | Desktop panel order and width weights by preset. Edit in J > Layout. |
| `panels` | Which panels the main screen shows: `clock`, `fps`, `procs`, `cpu`, `gpu`, `ram`, `net`, `storage`. The ones left grow to fill their row, and an empty row gives its space to the others. Settings > LAYOUT has a small map to click and four presets. The small-screen and phone layouts always show every panel. |
| `alert_fan` | Raises a FAN STOPPED alert when a fan that was spinning reads 0 RPM for 20 seconds while the CPU or GPU is at 70°C or more, so fans that rest at idle do not set it off. Every fan LibreHardwareMonitor reports is listed on the FANS screen (key `F`, or click a FAN row on the main screen) and in the CPU pop-out. The alert only reads fans (default off). Fan control is separate and locked: UNLOCK FAN CONTROL asks first, and once you agree each fan gets a curve to drag (it follows the CPU, the GPU or the hotter of the two), `-` and `+` for a fixed speed, and BACK TO BOARD. Case fans also get OFF; CPU, pump and GPU fans never go under 30%. Sysmon gives every fan back to the board when it closes, when you lock it again, or when the CPU or GPU reaches 85°C (75°C while a fan is off). Some fans keep turning slowly at 0%. If Sysmon is killed, a fan keeps its last speed until Sysmon next starts (it undoes it then) or the PC restarts. What you set is your responsibility. |
| `alert_offline` | Raises a CONNECTION LOST alert when no internet ping target has answered for 4 seconds; the alert log shows how long it lasted (default on). The router is left out, so a dead modem still counts. |
| `alert_ip` | Raises PUBLIC IP CHANGED when your internet address changes (default off). When on, Sysmon asks `1.1.1.1` for your address every 10 minutes. The address shows only in the Windows notification; it is never written to the log or sent to Discord. |
| `alert_new_net` | Raises NEW PROGRAM ONLINE the first time a program uses the network (default off, needs admin for the per-program network view). The first run only learns what is already online. Names are kept in `net_seen.json` in the data folder. |
| `alert_run` | A program to run when an alert starts (.exe, .bat, .cmd or .ps1), same 10 minute rule as notifications. It gets `SYSMON_ALERT`, `SYSMON_VALUE`, `SYSMON_UNIT`, `SYSMON_APP` and `SYSMON_LINE` in its environment. Empty means off. |
| `alert_discord` | A Discord channel webhook link. When an alert starts, Sysmon posts only the alert line, like `GPU THROTTLE // 80°C // GAME`. Settings has a SEND TEST button. Empty means off. |
| `alerts.ping_loss` | Packet loss % over the last minute that raises a PING LOSS alert for that target (default 25, `0` = off). |
| `cpu_limit` | CPU temperature limit for the THROTTLING label (default 0 = auto: 95°C Tctl on AMD, 100°C on Intel). The GPU label uses nvidia-smi throttle reasons (thermal or hardware slowdown; power limit only shows in the GPU popout). |
| `tray` | `true` = tray icon only, no taskbar button. |
| `tray_temps` | Two more tray icons that show the CPU and GPU temps as numbers, warmer colours as they heat (default off). Needs `tray` on. |
| `sleep_hidden` | Frees the screen's memory while nobody can see it. When the Sysmon window has been minimized or fully covered by other windows for `sleep_after_s` seconds (default 30), its page is swapped for a tiny black one; it comes back within about 2 seconds of being seen again, without the start sequence. Readings, history, alerts, game history, the tray icon and the in-game overlay carry on. The short graphs on the main screen start empty after a wake (default off). |
| `small_screen` | How Sysmon fits a window smaller than its normal layout. `scroll` (default) puts two panels a row and the screen scrolls. `shrink` scales the whole screen down to fit. |
| `phone_view` | Look at Sysmon from a phone or another device on your own Wi-Fi (default off). Settings > DISPLAY shows a QR code, the address and a 4-digit code; only devices that type the code can see it. The phone can look, not change anything, and nothing goes to the internet. NEW CODE changes the code but phones already in stay in; DISCONNECT drops one. Windows may ask once to let Sysmon through its firewall. |
| `phone_port` | Port for the phone view (default 8791). |
| `overlay` | In-game overlay: a few lines of readings in a corner of the game's screen, with a soft shadow and no box (default off on every profile). It never takes clicks or focus. Works in borderless and windowed games; games in exclusive fullscreen draw over it. It draws on your PC only and uses no network. |
| `overlay_show` | `game` shows it while a game is in front (the hotkey hides it for that game), `hotkey` shows it only when you press the hotkey. |
| `overlay_hotkey` | Shows or hides the overlay from inside the game (default `ctrl+alt+o`). Needs a restart. |
| `overlay_corner` | `tl`, `tr`, `bl` or `br` (default `tl`, top left). |
| `overlay_size` | Text size in percent, 75 to 150 (default 100). |
| `overlay_items` | Which readings it shows, from `fps`, `cpu`, `gpu`, `ram`, `ping` (default the first four). |
| `ram_label` | Text beside RAM, like `DDR4-3800`. Blank shows the size. |
| `board_label` | Override the motherboard name. |
| `fan_curves` | Fan curves saved from the FANS screen (key F), each with the temperature it follows and 2 to 8 points. They run only while fan control is unlocked. |
| `cpu_fan` | Exact LHM fan name for the CPU fan, like `Fan #2`. |
| `nic` | Network adapter name. Blank picks the busiest one. |
| `drives` | Drives to show, like `["C:\\", "D:\\"]`. Blank shows up to 4. |
| `temp_warn`, `temp_hot` | Where temperature bars turn amber and pink. |
| `theme`, `theme_main`, `theme_accent` | Color theme: `blue` (default), `amber`, `green`, `white`, `red`, `purple`, `pink`, `cyan` or `custom`. The other two are the hex colors `custom` is built from. |
| `fill_window` | Stretch the layout over the whole window (default on). Off keeps 16:9 with bars. |
| `peak_ticks`, `dial_sweep`, `power_on`, `pop_open`, `draw_in`, `key_flash`, `theme_fade` | Separate switches for the peak mark on the dials, the dial sweep and panel power-on at start, pop-outs opening from a line, graphs drawing in, the title bar label flash and the theme crossfade (all default on). |
| `lhm_url` | Address of LibreHardwareMonitor's web server (default `http://localhost:8085/data.json`). |
| `presentmon` | File name of the PresentMon exe (default `PresentMon.exe`). Needs a restart. |
| `ping_hosts` | Addresses the NET panel pings (default `gateway` and `1.1.1.1`). `gateway` is the `.1` address of your own network. Needs a restart. |
| `obs_url`, `obs_password` | OBS WebSocket address (default `ws://127.0.0.1:4455`) and its password. |
| `parsec_watch` | Parsec friends to announce when their computer comes on, as `name` or `name#id`. |
| `port` | Port the page is served on (default 8790). Needs a restart, and `move.bat` expects 8790. |

Drives show used space plus live activity (`ACT`, like Task Manager's active time) and read/write speed.

Run `list-sensors.bat` to see every sensor name LHM reports, for `cpu_fan` and friends.

## --== Other scripts ==--

- `shortcut.bat`: puts a Sysmon shortcut with the icon on your desktop.
- `demo.bat`: fake data, to check the look.
- `autostart.bat`: adds a logon task that runs the monitor with admin rights (run it as admin).
- `python monitor.py --browser`: open in the browser instead of a window.
- `python monitor.py --monitor 2`: override the monitor number once.

## --== Troubleshooting ==--

`sysmon.log` in the Sysmon folder is the place to look when something is off. It logs the version and a startup summary (admin, LHM link and hardware, PresentMon, network trace, nvidia-smi, adapter, drive letter to physical drive to SMART match, CPU and GPU temps), every change of LHM link, PresentMon, FPS source, adapter, network trace and throttling, alert start and end, monitor moves and hotkey errors, errors with a traceback (at most once a minute each), slow snapshots, and a health line every 10 minutes (snapshot time, temps, FPS, Sysmon's own memory, CPU and threads). It also logs IP, GPU, drive list, lost pings, CPU temp going missing, admin, OBS connect/live/record start and end (with lagged and dropped counts), Parsec status, host count and arrivals, settings saves, kills, FPS pins, page (JS) errors and server errors. Slow snapshots and the health line break the time down by section (lhm, scan, hw, procs, net, disks). The page gets its readings over one WebSocket (`/api/live`, same-origin only) rather than a request per reading, because WebView2 keeps bookkeeping for every request and the window's memory grew by several MB a minute; `--poll` switches back to requests. 90 s after start and then every 10 minutes, a MERSYSMON MEMORY line splits its memory by process (working set / private working set, WebView2 by role: browser, renderer, gpu-process, network and so on). Turn on `debug_log` (Settings > Speed > DEBUG LOG) for a full reading dump once a minute and a line for each popout, range and picker click. It rolls over to `sysmon.old.log` at 2 MB.

## --== Font ==--

The page uses the 3270 font if it is installed, then `ui/fonts/3270-Regular.woff2`, then the copy on merrickbro.org.
