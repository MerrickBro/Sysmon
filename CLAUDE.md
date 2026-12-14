# Sysmon

Windows system monitor: Python backend (`monitor.py` + `parts/`) serving a web UI (`ui/`) in a pywebview window, built to one `Sysmon.exe` with PyInstaller.

## Versions and releases

- `VERSION` holds major.minor. The patch number is the count of app commits since `VERSION` last changed, stamped in CI.
- A fix bumps the patch (leave `VERSION` alone). A feature bumps the minor (edit `VERSION`).
- Every push to `main` that touches the app publishes a release that auto-installs for users. Never push straight to `main`: open a pull request, wait for the Windows build and tests to pass, then squash-merge.
- Two feature PRs at once conflict on `VERSION`. Merge one, then rebase the next onto `main` and keep the higher number.
- Changes outside the build paths (`tools/`, `tests/`, `CLAUDE.md`, `previews/`) do not trigger a release.

## Before proposing a feature

- Read the setting rows in `ui/settings.js` (MOTION and DISPLAY list every visual effect) and `README.md` first. Scanlines, glow, heat haze, packet flow, grid drift, fan spin, drive lights, smoke and sparks already exist.
- Show visual ideas as mockups for the owner to pick before building.

## Code style

- Section headers `# --== NAME ==--` (JS/CSS `// --== NAME ==--`, `/* --== NAME ==-- */`), and one-line `# -= What it does =-` above each function.
- Keep comments to those headers. No multi-line comment blocks.
- UI text is upper case, in the 3270 terminal style.
- Colors come from the CSS variables in `ui/style.css` (theme palettes under `:root[data-theme]`). In canvas code use `color("--name")` or `tint("--glow-rgb", alpha)`, never a fixed `rgba(...)` of a theme color.

## Settings

A new setting needs: a default in `DEFAULT_CONFIG` (`parts/core.py`), the key in `EDITABLE` (and `UI_KEYS` if the page reads it, `CHOICES` for a pick list, `RESTART_KEYS` if it only applies after restart) in `monitor.py`, a row in `SETTINGS` in `ui/settings.js`, and a line in `config.example.json`.

## Testing

- `python tools/check.py` runs every test that works off Windows, plus a syntax check of the UI scripts.
- `python monitor.py --demo --server --no-admin` serves fake data at http://127.0.0.1:8790/ on any OS (add `?noboot`, `?theme=amber`).
- CI (`.github/workflows/build.yml`) runs the Windows-only tests, builds the exe and installer, and on pull requests saves screenshots of demo mode as the `previews` artifact. Check those before merging a visual change.
- `.github/workflows/shots.yml` runs on every app pull request: it shoots nine views of demo mode from `main` (before) and the branch (after) and pushes labelled before/after JPEGs to the `shots` branch under `pr-<number>/`. Read them with `git fetch origin shots:refs/remotes/origin/shots` and send the ones that changed with each tested change.
- Add each new test file to `build.yml` and to `TESTS` in `tools/check.py`.
