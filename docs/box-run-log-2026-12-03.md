# Box phone run log summary (2026-12-03 14:39-16:32 +07)

Generated from `runtime/fleet/<index>/logs/events.jsonl`, `alerts.log` and `panel-audit.jsonl` (local, git-ignored). Only aggregated text is kept here: **no screenshots, no raw logs, no accounts**. All times are +07. Bot mode: `quest`. Game 1.0.21.0, screencap 1600x900 after `wm size 900x1600 / density 240`.

Registry of slots/serials: [box-registry.md](box-registry.md). Problems P1-P7 referenced below are defined there.

## Totals across the 7 instances

Halt reasons: 16x an unknown guide bubble stayed open: add its text template t; 5x an unrecognised screen stayed open: look at captures/ and ad; 2x a permanent choice screen is open: choose by hand, then rest; 1x level gate: EXP dungeon used up / popup loops — farm by hand; 1x the boss page's DEF numbers were unreadable for 5 polls: che

State time: FARMING 3954s, POPUP_QUICKUSE 789s, CUTSCENE 646s, MOUNT_CHOICE 476s, SKILLS_PAGE 384s, GUIDE_HINT 291s, IN_DUNGEON 229s, EQUIP_OFFER 202s, MENU_SCREEN 164s, JIGSAW 134s

## box01 (slot 40, index 10, `RFCN20FV5CF`)

| run start | duration | exit | end reason |
|---|---|---|---|
| 14:37:44 | 2m14s | 0 |  |
| 14:40:59 | 2m28s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 14:44:33 | 5m35s | 1 | a permanent choice screen is open: choose by hand, then restart the bot |
| 14:51:24 | 2m21s | 1 | an unrecognised screen stayed open: look at captures/ and add it |
| 14:57:02 | 16m10s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 15:14:23 | 3m23s | 1 | an unrecognised screen stayed open: look at captures/ and add it |
| 15:18:05 | 2m57s | 1 | level gate: EXP dungeon used up / popup loops — farm by hand |
| 15:23:18 | 26m01s | 1 | an unrecognised screen stayed open: look at captures/ and add it |
| 16:04:46 | 4m47s | 0 |  |
| 16:10:22 | 2m35s | 0 |  |
| 16:18:25 | 7m26s | 0 |  |
| 16:26:32 | 4m08s | 1 | the boss page's DEF numbers were unreadable for 5 polls: check by hand (only digits 1, 4,  |
| 16:33:56 | 2m17s | 1 | an unrecognised screen stayed open: look at captures/ and add it |
| 16:36:24 | 13m09s | 0 |  |

State time over all runs: FARMING 3052s, MOUNT_CHOICE 476s, CUTSCENE 311s, IN_DUNGEON 229s, SKILLS_PAGE 195s, MENU_SCREEN 159s, POPUP_QUICKUSE 144s, EQUIP_OFFER 96s

Halts:

- 14:43:27 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 14:50:09 state=CHOICE_REQUIRED: a permanent choice screen is open: choose by hand, then restart the bot
- 14:53:45 state=UNKNOWN: an unrecognised screen stayed open: look at captures/ and add it
- 15:13:13 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 15:17:46 state=UNKNOWN: an unrecognised screen stayed open: look at captures/ and add it
- 15:21:03 state=EVENT_POPUP: level gate: EXP dungeon used up / popup loops — farm by hand
- 15:49:19 state=UNKNOWN: an unrecognised screen stayed open: look at captures/ and add it
- 16:30:41 state=BOSS_PAGE: the boss page's DEF numbers were unreadable for 5 polls: check by hand (only digits 1, 4, 7, 8 have 
- 16:36:14 state=UNKNOWN: an unrecognised screen stayed open: look at captures/ and add it

Driver events: none; heartbeats 87; loop avg 3109 ms; screencap avg 1313 ms
Captures kept locally (not in git): 26 {'guide_unknown': 5, 'guide_unknown_stuck': 2, 'unknown': 10, 'jigsaw': 2, 'choice_required': 1, 'unknown_halt': 4, 'level_gate_stuck': 1, 'boss_def_unsure': 1}

## box41 (slot 41, index 41, `RFCN604SGKZ`)

| run start | duration | exit | end reason |
|---|---|---|---|
| 16:05:16 | 1m52s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:08:36 | 0m40s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:13:15 | 2m58s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:18:56 | 3m22s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:23:19 | 1m43s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:27:02 | 1m24s | 1 | an unrecognised screen stayed open: look at captures/ and add it |
| 16:29:57 | 2m16s | 0 |  |

State time over all runs: FARMING 221s, POPUP_QUICKUSE 177s, CUTSCENE 88s, GUIDE_HINT 50s, SKILLS_PAGE 30s, EQUIP_OFFER 27s, LOADING 15s, BOSS_PROMPT 9s

Halts:

- 16:07:09 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:09:16 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:16:13 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:22:18 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:25:03 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:28:27 state=UNKNOWN: an unrecognised screen stayed open: look at captures/ and add it

Driver events: none; heartbeats 10; loop avg 3349 ms; screencap avg 1309 ms
Captures kept locally (not in git): 15 {'unknown': 2, 'guide_unknown': 7, 'guide_unknown_stuck': 5, 'unknown_halt': 1}

## box42 (slot 42, index 42, `RFCN606XBYY`)

| run start | duration | exit | end reason |
|---|---|---|---|
| 16:05:47 | 1m37s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:09:18 | 0m09s | 0 |  |
| 16:14:25 | 2m28s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:19:26 | 2m54s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:22:43 | 0m35s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:23:49 | 2m02s | 0 |  |
| 16:27:32 | 4m42s | 0 |  |

State time over all runs: POPUP_QUICKUSE 238s, FARMING 126s, GUIDE_HINT 94s, CUTSCENE 71s, SKILLS_PAGE 30s, JIGSAW 28s, LOADING 20s, EQUIP_OFFER 20s

Halts:

- 16:07:24 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:16:53 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:22:20 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:23:18 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)

Driver events: none; heartbeats 10; loop avg 3332 ms; screencap avg 1164 ms
Captures kept locally (not in git): 15 {'guide_unknown': 8, 'guide_unknown_stuck': 4, 'unknown': 2, 'jigsaw': 1}

## box44 (slot 44, index 44, `RFCN80FSB0T`)

| run start | duration | exit | end reason |
|---|---|---|---|
| 16:06:17 | 3m09s | 0 |  |
| 16:15:25 | 2m31s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:19:56 | 2m40s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:24:19 | 1m31s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:28:02 | 4m11s | 0 |  |

State time over all runs: FARMING 261s, POPUP_QUICKUSE 191s, CUTSCENE 75s, SKILLS_PAGE 30s, JIGSAW 28s, EQUIP_OFFER 20s, LOADING 10s, GUIDE_HINT 8s

Halts:

- 16:17:57 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:22:36 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:25:50 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)

Driver events: none; heartbeats 12; loop avg 3364 ms; screencap avg 1279 ms
Captures kept locally (not in git): 9 {'guide_unknown': 4, 'guide_unknown_stuck': 3, 'unknown': 1, 'jigsaw': 1}

## box49 (slot 49, index 49, `RFCN103XACW`)

| run start | duration | exit | end reason |
|---|---|---|---|
| 16:06:47 | 2m53s | 0 |  |
| 16:20:26 | 0m54s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:22:09 | 3m43s | 0 |  |
| 16:28:33 | 1m24s | 1 | a permanent choice screen is open: choose by hand, then restart the bot |

State time over all runs: FARMING 200s, CUTSCENE 85s, SKILLS_PAGE 61s, POPUP_QUICKUSE 36s, JIGSAW 28s, GUIDE_HINT 28s, EQUIP_OFFER 21s, LOADING 15s

Halts:

- 16:21:20 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)
- 16:29:57 state=CHOICE_REQUIRED: a permanent choice screen is open: choose by hand, then restart the bot

Driver events: none; heartbeats 6; loop avg 3449 ms; screencap avg 1105 ms
Captures kept locally (not in git): 5 {'guide_unknown': 1, 'guide_unknown_stuck': 1, 'unknown': 1, 'jigsaw': 1, 'choice_required': 1}

## box53 (slot 53, index 53, `RFCN10338TB`)

| run start | duration | exit | end reason |
|---|---|---|---|
| 16:07:17 | 1m17s | 1 | an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/ |
| 16:25:04 | 0m49s | 0 |  |
| 16:29:03 | 3m11s | 0 |  |

State time over all runs: FARMING 59s, SKILLS_PAGE 35s, GUIDE_HINT 18s, BOSS_PROMPT 4s

Halts:

- 16:08:34 state=GUIDE_HINT: an unknown guide bubble stayed open: add its text template to GUIDE_TARGETS (see captures/)

Driver events: none; heartbeats 4; loop avg 3369 ms; screencap avg 1530 ms
Captures kept locally (not in git): 2 {'guide_unknown': 1, 'guide_unknown_stuck': 1}

## box56 (slot 56, index 56, `RFCN30AZ5VZ`)

| run start | duration | exit | end reason |
|---|---|---|---|
| 16:07:47 | 1m34s | 0 |  |
| 16:30:41 | 1m34s | 0 |  |

State time over all runs: FARMING 32s, EQUIP_OFFER 15s, CUTSCENE 14s, CHAPTER_TITLE 6s, LOADING 5s

Halts: none

Driver events: none; heartbeats 2; loop avg 3072 ms; screencap avg 1209 ms
Captures kept locally (not in git): 1 {'guide_unknown': 1}

## Panel commands (panel-audit.jsonl)

Counts (action, outcome, reason): ('start', 'accepted', None): 44; ('stop', 'accepted', None): 7; ('stop_all', 'accepted', None): 4; ('clear_abort', 'accepted', None): 2; ('start', 'refused', 'busy'): 1

Accepted start/stop timeline (shows which index the user started one by one):

- 14:37:44 start index 10 mode quest
- 14:39:57 stop index 10 mode None
- 14:40:57 start index 10 mode quest
- 14:44:33 start index 10 mode quest
- 14:51:21 start index 10 mode quest
- 14:57:00 start index 10 mode quest
- 15:14:21 start index 10 mode quest
- 15:18:05 start index 10 mode quest
- 15:23:16 start index 10 mode quest
- 16:04:44 start index 10 mode quest
- 16:04:45 start index 41 mode quest
- 16:04:48 start index 42 mode quest
- 16:04:49 start index 44 mode quest
- 16:04:53 start index 49 mode quest
- 16:04:54 start index 53 mode quest
- 16:04:57 start index 56 mode quest
- 16:07:48 start index 41 mode quest
- 16:08:15 start index 42 mode quest
- 16:09:20 stop index 56 mode None
- 16:09:26 stop index 44 mode None
- 16:09:27 stop index 42 mode None
- 16:09:32 stop index 10 mode None
- 16:10:20 start index 10 mode quest
- 16:12:54 stop index 10 mode None
- 16:13:13 start index 41 mode quest
- 16:14:24 start index 42 mode quest
- 16:15:24 start index 44 mode quest
- 16:18:25 start index 10 mode quest
- 16:18:27 start index 41 mode quest
- 16:18:29 start index 42 mode quest
- 16:18:34 start index 44 mode quest
- 16:18:45 start index 49 mode quest
- 16:22:08 start index 49 mode quest
- 16:22:42 start index 42 mode quest
- 16:23:17 start index 41 mode quest
- 16:23:41 start index 42 mode quest
- 16:24:03 start index 44 mode quest
- 16:24:27 start index 53 mode quest
- 16:25:37 start index 41 mode quest
- 16:26:31 start index 10 mode quest
- 16:26:38 start index 41 mode quest
- 16:26:40 start index 42 mode quest
- 16:26:43 start index 44 mode quest
- 16:26:45 start index 49 mode quest
- 16:26:48 start index 53 mode quest
- 16:27:22 start index 56 mode quest
- 16:29:08 start index 41 mode quest
- 16:30:46 start index 10 mode quest
- 16:33:55 start index 10 mode quest
- 16:36:24 start index 10 mode quest
- 16:49:32 stop index 10 mode None
