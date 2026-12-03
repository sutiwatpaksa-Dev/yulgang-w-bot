---
name: box-phone-run
description: Guide a person through running the Yulgang W farming bot on a box of real Android phones (adb over USB) instead of LDPlayer: read the read-only probe report, decide what to fix, generate the multi-device config, run one bot, check the logs, then scale in stages. Use when the user mentions a box phone / phone farm / real devices / adb_serial / box_probe, or pastes a box-probe report. Do not use for LDPlayer-only runs, or for anything that would send input to a device or access another person's computer.
---

# Running the bot on a box phone

You are helping with `yulgang-w-bot` (repo root = the folder holding `bot/`, `tools/`, `docs/`). Reply to the user in Thai, short and direct. Everything below is based on what exists in the repo; **nothing here has been verified on a real phone yet**, so trust real output over this file and say so when they differ.

This file follows the open Agent Skills layout (folder + `SKILL.md` with `name`/`description` frontmatter), so it works in Claude Code and in Google Antigravity (IDE / App / CLI). It is tool-agnostic: if your tool can run shell commands automatically, the hard rules below still apply — the only device-touching command you may run yourself is the read-only probe (`tools/box_probe.py`), and only on a PC the user owns, when the user asks. Paths below are relative to the repo root; test commands run inside WSL on the author's PC (`/opt/ygvenv/bin/python -m pytest`) because numpy/opencv cannot run on that Windows host — use your environment's Python with the repo's requirements elsewhere.

## Hard rules (never break these)
1. **Never send input to a device yourself.** No `adb shell input`, no taps/swipes/keys, no `wm size`, no installs, no reboots, no settings changes. You only read files and reports, write config/docs, and run tests. The bot (not you) sends input, and only when the user starts it. The one-time device changes in step 4 are done **by the human**.
2. **No remote access.** Do not ask for, set up or use remote desktop/SSH into anyone's computer. Whether to let someone connect is the user's decision. Preferred shape: the bot and configs stay on our side; the box PC only runs adb (or runs the bot locally with a copied config).
3. **Privacy.** Never commit or paste: screenshots/frames (`tests/frames`, `captures*`), accounts or passwords, `config/*.local.yaml`, `configs/*.local.yaml`, `runtime/`, logs, diag bundles. The repo is public. Device serials are not secrets but are the user's call to share.
4. Do not touch instance 0 (the main account) or instance 1 unless the user explicitly asks; the panel needs the exact opt-in phrase for 0 (see `configs/control.example.yaml`). Box devices use indices from 10.
5. Faction choice (Lv.8), jigsaw/anti-bot screens and other permanent choices are the user's; the bot halts and alerts there. Do not try to automate them.
6. Follow `CLAUDE.md`: design before building, TDD, run the tests yourself before saying something works, commit/push only when asked.

## Step 1 — get the probe report
The probe is stdlib-only and read-only (whitelisted adb forms, guarded by a test):
- On the box PC: `launcher\Probe-Box.bat --limit 3` first, then the whole box. Or `python tools/box_probe.py [--adb PATH] [--serial S ...] [--limit N] [--parallel K] [--shots N] [--out DIR]`.
- It writes `box-probe-<UTC>.json` and `.txt` (default folder `runtime/probe`). Ask the user to send **those two files only** (no screenshots, no accounts).
- Docs: `docs/box-runbook.md` (Thai, step by step), `docs/box-phone-option.md` (why, risks, open questions).

## Step 2 — read the verdicts
For each device the `.txt` ends with `VERDICT <serial>: PASS|WARN|FAIL|SKIP - reasons`.
- **FAIL**: `unauthorized` (accept the USB debugging prompt on the phone), `offline`, no valid screencap, or the game is not installed. A fresh phone without the game will FAIL for that alone: install it first.
- **WARN – not 16:9**: the bot's reference screen is 1600x900 (16:9). Print the human-run commands the report shows (`adb -s <S> shell wm size 1600x900`, `wm density 240`, and the undo `wm size reset` / `wm density reset`). **Try one phone by hand first**; it is unknown whether this phone model allows it, keeps it after a reboot, or renders the game correctly.
- **WARN – package/activity differs**: use the `package:` / `activity:` lines the report prints (the default `com.efun.aerxjhw.sea.ld` may be an LDPlayer-channel build).
- **WARN – hot / stay-awake off / slow screencap**: fix the cause before running (cooling, "stay awake while charging", USB hub), or reduce parallel devices.
- ABI is reported but never decides the verdict; confirm arm64 compatibility of the APK by installing, not by assuming.
If the report contradicts something in `docs/box-phone-option.md`, update that doc.

## Step 3 — generate the configs (after at least one PASS/acceptable WARN)
`python tools/box_make_config.py <probe.json> [--only-pass] [--max N] [--start-index 10] [--label-prefix box] [--adb-path PATH] [--force]`
- Writes `configs/control.local.yaml` (one instance per device with its `adb_serial`, indices from 10, never 0/1) and `config/bot.box.local.yaml` (adb_path, package, activity differences, `mode: quest`). Both are git-ignored. It refuses to overwrite without `--force`.
- Check the result with `python -m bot.control --config configs/control.local.yaml check` (inside WSL on our PC; `--config` goes before `check`).
- Bot config keys that matter for devices: `adb_serial` (replaces 127.0.0.1:<adb_port>), `adb_path` (needed when `ldplayer_path` is absent), `package`, `activity`. The driver never `adb connect`s a USB serial and never reboots a physical device through ldconsole; taps/swipes scale to the real frame size **for 16:9 screens only**.

## Step 4 — one device, by hand, then one bot
Human steps (you only explain them): set the display size on ONE phone, install/check the game, create a guest account by hand (character creation is manual for now; the faction is chosen by the user).
Then run ONE bot: either the panel (`launcher\Control-Panel.bat`, instance listed in `configs/control.local.yaml`) or directly `python -m bot --config config/bot.box.local.yaml --log-dir logs --capture-dir captures`. Let it run 30–60 minutes and read the evidence instead of guessing:
- `python -m bot.diag analyze --log-dir <logdir>` (state times, adb recoveries, screencap retries/salvages, heartbeats, a "suspicious" list).
- `python -m bot.diag bundle --log-dir <logdir>` makes a zip to send when something is wrong (no images unless `--with-captures`).
- Files: `bot.log`, `events.jsonl`, `run-summary.json`, `alerts.log`, `status.json`; full map in `docs/logging.md`.
Pass criteria: templates match the main screens, taps land on the right buttons (verify visually in a few captures), no repeated adb failures, device not overheating.

## Step 5 — scale in stages (stop at the first failure)
1 → 3 → 10 → 20 → 40 devices. Between stages look at `analyze` per device and the PC's CPU/USB. Abort conditions (details in `docs/box-runbook.md`): repeated adb failures on a device per hour, PC CPU above ~85% sustained, device temperature too high, USB resets. Panel RAM guards: start allowed at ≥1000 MB free, emergency stop below 800 MB (box PCs have different RAM; adjust in `configs/control.local.yaml`).

## Known gaps (tell the user honestly)
- Nothing here has run on a real phone: output formats of `wm size`, `dumpsys battery` etc. were written from AOSP formats, not observed.
- The command-line fleet (`bot/fleet`, `python -m bot.fleet`) is still LDPlayer-only; use the control panel for devices.
- 16:9 only. Non-16:9 screens need per-anchor layout work that does not exist.
- USB throughput of many simultaneous screencaps is unmeasured: the probe's parallel test is the first data.
- Account creation and the Lv.8 faction choice are manual.
- Why the main account once started "by itself" in the panel is explained by the audit trail: see `runtime/fleet/panel-audit.jsonl` (every command, accepted/refused/rejected, who asked).

## When to stop and ask the user
A device does something unexpected, a report contradicts the docs, the user asks to send input yourself, to remote into another PC, to commit logs/configs, or to touch the main account.
