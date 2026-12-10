# ล็อกและการวินิจฉัย (logging & diagnostics)

เอกสารนี้อธิบายไฟล์ล็อกทุกชนิดของบอท, รูปแบบ `events.jsonl` (ล็อกแบบมีโครงสร้างของแต่ละรัน), วิธีอ่าน/วิเคราะห์,
คำสั่งแพ็กไฟล์ส่งให้คนช่วยดู (`bundle`), ขีดจำกัดการหมุนไฟล์, กฎความเป็นส่วนตัว และตารางแก้ปัญหา

> เหตุผลที่มี: วันที่ 2 ธ.ค. 2026 adb ผิดพลาดครั้งเดียวทำให้ล็อกบรรทัดเดียวใหญ่ 1.9 MB แล้วบอทตาย
> เราไม่มีบันทึกว่ารันนั้นทำอะไร จบเพราะอะไร และไดรเวอร์สุขภาพดีแค่ไหน — ชุดเครื่องมือนี้แก้ตรงนั้น

## 1. แผนที่ไฟล์ทั้งหมด

| ไฟล์ | ขีดจำกัด | ใครเขียน | เนื้อหา |
|---|---|---|---|
| `bot.log` (+ `.1` … `.5`) | 5 MB x 6 ไฟล์ | `bot/runner.py` | ล็อกข้อความปกติ (เปลี่ยนสถานะ, halt, สรุปตอนจบ) |
| `alerts.log` (+ `.1` … `.3`) | 1 MB x 4 ไฟล์ | `bot/notify.py` | หนึ่งบรรทัดต่อการแจ้งเตือน (halt, disconnected, stalled ...) |
| `status.json` | เขียนทับ (tmp แล้ว rename) | `bot/notify.py` | สถานะล่าสุด รีเฟรชทุก `notify_status_interval_s` และตอนมี alert / ตอนจบ (ฟิลด์ `char_class` = อาชีพที่อ่านจากหน้า "ตัวละคร" ของเกม, D58; `null` = ยังไม่อ่าน) |
| **`events.jsonl`** (+ `.1` … `.5`) | 5 MB x 6 ไฟล์ | `bot/runlog.py` | เหตุการณ์ของรันแบบ JSON Lines (ข้อ 3) |
| **`run-summary.json`** | เขียนทับ (tmp แล้ว rename) | `bot/runrecorder.py` | สรุปรัน อัปเดตทุก heartbeat และตอนจบ (ข้อ 4) |
| `captures/*.png` | ไม่หมุน (ลบเองได้) | `bot/states/executor.py` | ภาพหน้าจอจากเกมตอนเจอหน้าที่ไม่รู้จัก ฯลฯ **เป็นภาพจากเกม ห้ามส่งต่อ/commit** |
| `runtime/diag/diag-<เวลา UTC>.zip` | สร้างเมื่อสั่ง | `python -m bot.diag bundle` | ชุดไฟล์ส่งให้คนช่วยดู (ข้อ 6) |

ไฟล์ล็อกทั้งหมดอยู่ใน git-ignore แล้ว (`logs/`, `*.log`, `runtime/`, `events.jsonl*`, `run-summary.json`, `diag-*.zip`)

### ที่อยู่ของไฟล์

| กรณี | โฟลเดอร์ล็อก | โฟลเดอร์ captures |
|---|---|---|
| บอทตัวเดียว (`python -m bot`, ตัวเปิดแบบดับเบิลคลิก) | `logs/` (หรือ `--log-dir`) | `captures/` (หรือ `--capture-dir`) |
| อินสแตนซ์ของฟลีต/แผงควบคุม ตัวที่ `<i>` | `runtime/fleet/<i>/logs/` | `runtime/fleet/<i>/captures/` |
| ระดับฟลีต | `runtime/fleet/alerts.log`, `runtime/fleet/fleet_status.json` | - |
| แผงควบคุม (`python -m bot.control`) | ไม่มีล็อกของตัวเองในไฟล์ แผงอ่านไฟล์ของแต่ละอินสแตนซ์: `bot.log` (ท้ายไฟล์), `status.json`, `alerts.log`, `run-summary.json` และ PNG ล่าสุด | - |

ฟลีตรันบอทหนึ่งโปรเซสต่ออินสแตนซ์ แต่ละตัวมี `run id` ของตัวเอง และเขียนไฟล์ในโฟลเดอร์ของตัวเองเท่านั้น จึงไม่ชนกัน
(ทุกครั้งที่บอทเริ่มใหม่จะต่อท้าย `events.jsonl` เดิมด้วย run id ใหม่ — `analyze` เลือกรันล่าสุดให้เอง)

แผงควบคุมแสดงตัวเลขสรุปบนการ์ดของแต่ละอินสแตนซ์ ("รันล่าสุด": จำนวนครั้งที่เปลี่ยนสถานะ, ภาพที่บันทึก, heartbeat)
และมีฟิลด์ `summary` ใน `/api/state` (ว่างเป็น `null` เมื่อยังไม่มีไฟล์ หรือไฟล์อ่านไม่ได้) โดยพฤติกรรมเดิมของแผงไม่เปลี่ยน

## 2. คีย์ใน config

| คีย์ | ค่าเริ่มต้น | ความหมาย |
|---|---|---|
| `runlog_enabled` | `true` | `false` = ไม่เขียน `events.jsonl` และ `run-summary.json` (ล็อกอื่นยังอยู่) |
| `heartbeat_interval_s` | `60` | เขียนเหตุการณ์ `heartbeat` และอัปเดต `run-summary.json` ทุกกี่วินาที (> 0) |

ตัวอย่างอยู่ใน `config/bot.example.yaml` heartbeat ถูกเขียนจากลูปหลักของบอท ถ้าลูปค้าง (เช่น adb ค้าง) heartbeat จะ**หายไป**
ซึ่งเป็นสัญญาณที่ `analyze` ใช้ตรวจ ("heartbeat gap")

## 3. รูปแบบ `events.jsonl`

หนึ่งบรรทัด = หนึ่ง JSON object ทุกบรรทัดมีฟิลด์พื้นฐาน:

| ฟิลด์ | ความหมาย |
|---|---|
| `t` | เวลานาฬิกาจริง ISO-8601 มีมิลลิวินาทีและ timezone |
| `mono` | วินาทีนับจากเริ่มรัน (นาฬิกา monotonic ไม่กระโดดตามการปรับเวลา) |
| `run` | run id เช่น `20261203T101530Z-a1b2` (เวลา UTC + hex 4 ตัว) |
| `kind` | ชนิดเหตุการณ์ (ตารางล่าง) |

ค่าทุกตัวถูกทำให้ปลอดภัยก่อนเขียน: ข้อความตัดที่ 300 ตัวอักษร, bytes ไม่ถูกเขียน (ขึ้น `"<bytes N>"`),
dict/list ลึกไม่เกิน 4 ชั้นและไม่เกิน 50 รายการ, ชนิดที่ไม่ใช่ JSON กลายเป็น repr ที่ตัดสั้น, home directory ขึ้นเป็น `~`
ถ้าชื่อฟิลด์ชนกับฟิลด์พื้นฐาน (`t`, `mono`, `run`, `kind`) จะถูกเติมนำหน้า `f_` ถ้าบรรทัดใหญ่เกิน 32 KB จะเหลือเฉพาะฟิลด์พื้นฐาน + `"truncated": true`

### ชนิดเหตุการณ์ทั้งหมด

| kind | ฟิลด์เพิ่ม | เขียนเมื่อ |
|---|---|---|
| `run_start` | `mode`, `serial`, `package`, `commit` (git short hash หรือ null), `python`, `opencv`, `pid`, `config` (เฉพาะคีย์ไม่ลับ: mode, farm_monster, revive_mode, poll_interval_s, stall_seconds, death_window_s, max_deaths_in_window, hp_low_ratio, on_unknown, unknown_halt_s, unknown_back_s, unknown_restart_s, recovery_give_up_s, dungeon_max_s, adb_timeout_s, notify_stall_s, notify_no_progress_s, heartbeat_interval_s) | เริ่มรัน หลังโหลด config |
| `state` | `from` (null ครั้งแรก), `to`, `actions` (รายการข้อความสั้น), `dwell_s` (วินาทีที่อยู่สถานะก่อนหน้า) | ทุกครั้งที่สถานะเปลี่ยน |
| `capture` | `reason`, `file` (ชื่อไฟล์เท่านั้น ไม่มีโฟลเดอร์) | บอทบันทึกภาพหน้าจอ |
| `heartbeat` | `state`, `frames` (เฟรมตั้งแต่ heartbeat ก่อน), `uptime_s`, `loop_ms_avg`, `loop_ms_max` (เวลาต่อรอบ screencap+detect+decide+execute), `screencap_ms_avg`, `screencap_ms_max`, `driver` (ผลต่างของ `drv.stats` ตั้งแต่ครั้งก่อน เฉพาะที่เปลี่ยน), `adb_errors` (จำนวน adb_retry/adb_failure/screencap_retry ในช่วงนั้น), `free_ram_mb` (จาก `/proc/meminfo` MemAvailable; ไม่มีฟิลด์นี้ถ้าอ่านไม่ได้) | ทุก `heartbeat_interval_s` |
| `alert` | `alert` (ชนิด), `text` (ข้อความตายตัวเดียวกับ toast/status), `n`, `state` | ทุกการแจ้งเตือนที่ผ่านตัวกรองของ `notify` (ไม่ลงถ้าถูกกัน cooldown) |
| `halt` | `reason`, `state`, `driver_failure` (true = ไดรเวอร์ล้ม) | policy สั่ง halt หรือไดรเวอร์ล้ม (หนึ่งครั้งต่อรัน) |
| `run_end` | `exit_code`, `reason`, `run_s`, `stats` (ตัวนับสุดท้ายจาก `bot/stats.py`) | จบรัน (บรรทัดสุดท้ายเสมอ) |
| `adb_retry` | `step` (`plain`/`retry`/`restart_server`/`reboot` = ขั้นที่เพิ่งล้มเหลว), `cmd` (เช่น `shell input`, ไม่มีอาร์กิวเมนต์/path), `error` | adb ล้มแบบ connectivity และไดรเวอร์กำลังไต่บันได recovery |
| `screencap_salvaged` | - | screencap ออกด้วย exit code ไม่ใช่ 0 แต่ภาพ PNG สมบูรณ์ จึงใช้ภาพนั้น |
| `screencap_retry` | `attempt`, `reason` | screencap ล้มหนึ่งครั้งแล้วลองใหม่ |
| `adb_failure` | `cmd`, `error` | คำสั่ง adb ล้มจริงหลัง recovery ครบ (หรือเป็น error ธรรมดาที่ไม่ retry) |

`exit_code`: `0` หยุดตามสั่ง, `1` halt, `2` ไดรเวอร์ล้ม, `3` config ผิด, `-1` exception ที่ไม่คาดคิด (reason = `crash: <ชื่อชนิด>`),
`-2` โปรเซสปิดโดยไม่ได้บันทึกสถานะจบ

`drv.stats` (ตัวนับของไดรเวอร์): `calls`, `total_ms`, `max_ms` (ทุกคำสั่ง adb รวมเวลา recovery), `screencap_calls`,
`screencap_total_ms`, `screencap_max_ms`, `screencap_salvaged`, `screencap_retries`

### ตัวอย่างบรรทัด

```json
{"t": "2026-12-03T10:15:31.204+07:00", "mono": 0.012, "run": "20261203T031530Z-a1b2", "kind": "run_start", "mode": "level", "serial": "127.0.0.1:5555", "package": "com.efun.aerxjhw.sea.ld", "commit": "3f9c1ab", "python": "3.12.3", "opencv": "4.10.0", "pid": 4242, "config": {"mode": "level", "poll_interval_s": 1.5, "stall_seconds": 120.0, "hp_low_ratio": 0.3, "heartbeat_interval_s": 60.0}}
{"t": "2026-12-03T10:15:33.011+07:00", "mono": 1.8, "run": "20261203T031530Z-a1b2", "kind": "state", "from": "FARMING", "to": "DEAD", "actions": ["Tap(1208,328) bot_go_now", "Wait(2)"], "dwell_s": 312.4}
{"t": "2026-12-03T10:15:40.500+07:00", "mono": 9.3, "run": "20261203T031530Z-a1b2", "kind": "capture", "reason": "unknown_screen", "file": "20261203_101540_unknown_screen.png"}
{"t": "2026-12-03T10:16:31.300+07:00", "mono": 60.1, "run": "20261203T031530Z-a1b2", "kind": "heartbeat", "state": "FARMING", "frames": 38, "uptime_s": 60.1, "loop_ms_avg": 412.5, "loop_ms_max": 1630.2, "screencap_ms_avg": 210.8, "screencap_ms_max": 980.0, "driver": {"calls": 112, "total_ms": 22140.5, "max_ms": 1630.2}, "adb_errors": 0, "free_ram_mb": 2210}
{"t": "2026-12-03T10:20:02.000+07:00", "mono": 271.0, "run": "20261203T031530Z-a1b2", "kind": "alert", "alert": "stalled", "text": "EXP per minute is 0 (seconds below) state=FARMING n=605", "n": 605, "state": "FARMING"}
{"t": "2026-12-03T10:21:00.000+07:00", "mono": 329.0, "run": "20261203T031530Z-a1b2", "kind": "adb_retry", "step": "plain", "cmd": "exec-out screencap", "error": "stderr='error: device offline'"}
{"t": "2026-12-03T10:21:00.900+07:00", "mono": 329.9, "run": "20261203T031530Z-a1b2", "kind": "screencap_salvaged"}
{"t": "2026-12-03T10:21:01.100+07:00", "mono": 330.1, "run": "20261203T031530Z-a1b2", "kind": "screencap_retry", "attempt": 1, "reason": "adb command failed (1): stderr empty; stdout 1900000 bytes"}
{"t": "2026-12-03T10:25:00.000+07:00", "mono": 569.0, "run": "20261203T031530Z-a1b2", "kind": "adb_failure", "cmd": "shell input", "error": "unreachable after full recovery: stderr='error: device offline'"}
{"t": "2026-12-03T10:25:01.000+07:00", "mono": 570.0, "run": "20261203T031530Z-a1b2", "kind": "halt", "reason": "driver failure: adb unreachable after full recovery", "state": "FARMING", "driver_failure": true}
{"t": "2026-12-03T10:25:01.050+07:00", "mono": 570.1, "run": "20261203T031530Z-a1b2", "kind": "run_end", "exit_code": 2, "reason": "driver failure: adb unreachable after full recovery", "run_s": 570.1, "stats": {"deaths": 1, "popups": 0, "restarts": 0, "load_fails": 0, "guide_taps": 0, "halts": 0, "seconds": {"FARMING": 560.2}}}
```

(ตัวอย่างย่อฟิลด์ `driver` ใน heartbeat — ของจริงมีเฉพาะคีย์ที่เปลี่ยน)

## 4. `run-summary.json`

เขียนแบบ atomic (ไฟล์ชั่วคราวแล้ว rename) ตอนเริ่มรัน ทุก heartbeat และตอนจบ จึงอ่านได้เสมอ แม้บอทกำลังรันอยู่

| ฟิลด์ | ความหมาย |
|---|---|
| `run_id`, `started_at`, `ended_at` (null ขณะรัน), `updated_at`, `duration_s` | ตัวตนและเวลา |
| `exit_code` | null ขณะรัน; ค่าตามข้อ 3 เมื่อจบ |
| `last_state`, `halt_reason` | สถานะล่าสุด / เหตุผล halt |
| `seconds_per_state` | วินาทีต่อสถานะ (รวมสถานะปัจจุบันที่ยังอยู่) |
| `counters` | ตัวนับของ `bot/stats.py` (deaths, popups, restarts, ... และ `seconds`) |
| `driver_stats` | `drv.stats` ทั้งก้อน |
| `driver_events` | จำนวนเหตุการณ์ของไดรเวอร์ตามชนิด (adb_retry, ...) |
| `alerts` | จำนวน alert ตามชนิด |
| `captures`, `state_changes`, `heartbeats` | จำนวนนับ |

## 5. วิธีอ่านและวิเคราะห์

### `analyze` (แนะนำ)

```
python -m bot.diag analyze                      # logs/ ของบอทตัวเดียว
python -m bot.diag analyze --log-dir runtime/fleet/2/logs
python -m bot.diag analyze --run 20261203T031530Z-a1b2   # รันเก่ากว่าในไฟล์เดียวกัน
```

บนเครื่อง Windows ที่ numpy/cv2 ถูกบล็อก ให้รันผ่าน WSL เหมือนบอท (`wsl -d Ubuntu-24.04 --cd <repo> -- env PYTHONPATH=. /opt/ygvenv/bin/python -m bot.diag analyze`)
คำสั่งนี้ไม่ต้องใช้ numpy/cv2 จึงรันด้วย Python ธรรมดาได้เช่นกัน

รายงานมี: run id, เวลาเริ่ม/จบ/ระยะเวลา, exit code และเหตุผล, ตารางเวลาต่อสถานะ, จำนวนการเปลี่ยนสถานะและคู่ที่เกิดบ่อย,
สถิติไดรเวอร์ (adb_retry แยกตามขั้น, adb_failure, screencap_salvaged/retry), แนวโน้ม heartbeat (latency ครั้งแรก/ล่าสุด/สูงสุด, RAM),
จำนวน captures, alerts และรายการ **Suspicious** ที่ตรวจอัตโนมัติ:

| เกณฑ์ | ค่า |
|---|---|
| `adb_retry` มาก | >= 5 ครั้ง |
| บันไดกู้คืนไปถึง `restart_server`/`reboot`, มี `adb_failure`, มี `screencap_salvaged` | ใดก็ได้ |
| รอบลูปช้ากระโดด (`loop_ms_max`) | > 5000 ms |
| อยู่ใน UNKNOWN ติดต่อกัน | > 60 วินาที (หรือ UNKNOWN เกิน 20% ของรัน) |
| RAM ว่างต่ำ | < 600 MB |
| heartbeat ห่างกันเกิน | 3 x `heartbeat_interval_s` (ลูปค้าง?) |
| เปลี่ยนสถานะถี่ | > 20 ครั้ง/นาที |
| captures เยอะ | >= 10 |
| ไม่มี `run_end` | บอทยังรันอยู่ หรือถูกฆ่า/ล่ม |

Exit code: `0` พบข้อมูล, `1` ไม่พบข้อมูล

### กรองเหตุการณ์ด้วย PowerShell

```powershell
# เหตุการณ์ adb ทั้งหมด
Get-Content logs\events.jsonl | ForEach-Object { $_ | ConvertFrom-Json } |
  Where-Object { $_.kind -like 'adb_*' -or $_.kind -like 'screencap_*' } |
  Select-Object t, kind, step, error

# heartbeat ที่รอบลูปช้ากว่า 3 วินาที
Get-Content logs\events.jsonl | ForEach-Object { $_ | ConvertFrom-Json } |
  Where-Object { $_.kind -eq 'heartbeat' -and $_.loop_ms_max -gt 3000 } |
  Select-Object t, state, loop_ms_avg, loop_ms_max, free_ram_mb
```

### กรองเหตุการณ์ด้วย Python

```
python -c "import json,sys; [print(e['t'],e['kind'],e.get('step') or e.get('to') or '') for e in map(json.loads,open('logs/events.jsonl',encoding='utf-8')) if e['kind'].startswith(('adb_','screencap_','state'))]"
```

(บรรทัดที่ถูกตัดกลางคันเพราะไฟล์กำลังถูกเขียนอาจทำให้ `json.loads` ล้ม — `analyze` ข้ามบรรทัดแบบนี้ให้เอง)

## 6. ชุดไฟล์ส่งให้คนช่วยดู (`bundle`)

```
python -m bot.diag bundle                                   # logs/ -> runtime/diag/diag-<เวลา UTC>.zip
python -m bot.diag bundle --log-dir runtime/fleet/2/logs    # อินสแตนซ์ของฟลีต
python -m bot.diag bundle --out C:\temp\diag.zip --max-kb 256
python -m bot.diag bundle --with-captures                   # แนบ PNG ล่าสุดด้วย (ดูคำเตือนด้านล่าง)
```

ตัวเลือก: `--log-dir DIR` (ค่าเริ่มต้น `logs`), `--out FILE.zip`, `--max-kb N` (ค่าเริ่มต้น 512), `--with-captures`,
`--capture-dir DIR` (ค่าเริ่มต้น: โฟลเดอร์ `captures` ที่อยู่ข้างโฟลเดอร์ล็อก ซึ่งตรงทั้งบอทเดี่ยวและอินสแตนซ์ฟลีต)

ในซิปมี (เฉพาะรายการนี้ ไม่เก็บไฟล์อื่นในโฟลเดอร์ล็อก):

| ไฟล์ | เนื้อหา |
|---|---|
| `bot.log` | ท้ายไฟล์ไม่เกิน `--max-kb` KB (ตัดที่ขอบบรรทัด) |
| `events.jsonl` | ท้ายไฟล์ไม่เกิน 2 x `--max-kb` KB; ถ้ายังมีที่เหลือจะใส่ `events.jsonl.1` ที่ใหม่สุดทั้งไฟล์ |
| `alerts.log`, `status.json`, `run-summary.json` | ทั้งไฟล์ (จำกัด 256 KB) |
| `captures-index.txt` | ชื่อและขนาดของ PNG ใน captures เท่านั้น |
| `captures/*.png` | **เฉพาะเมื่อใช้ `--with-captures`** PNG ใหม่สุดไม่เกิน 20 ไฟล์ |
| `env.txt` | OS, เวอร์ชัน python/numpy/opencv, `adb version` (ถ้าหาเจอ), git commit, เวลา UTC |
| `README.txt` | อธิบายเนื้อหาในซิป |

ไฟล์ข้อความทุกไฟล์ถูกแทน home directory ของผู้ใช้ (และรูปแบบ `C:\Users\<ชื่อ>`, `/mnt/c/Users/<ชื่อ>`, `/home/<ชื่อ>`) ด้วย `~`
exit code: `0` สำเร็จ, `1` ไม่พบไฟล์ล็อกให้เก็บ

คำเตือน: PNG มาจากหน้าจอเกม อาจเห็นชื่อตัวละคร/แอคเคาท์ — ใช้ `--with-captures` เมื่อจำเป็น และส่งให้เฉพาะคนที่ไว้ใจ

## 7. ขีดจำกัดและการเก็บรักษา

- `events.jsonl`: 5 MB ต่อไฟล์ เก็บ 5 ไฟล์สำรอง (รวมสูงสุดราว 30 MB ต่ออินสแตนซ์) ไฟล์เก่าสุดถูกทิ้งเมื่อหมุนครบ
- `bot.log`: 5 MB x (1 + 5); `alerts.log`: 1 MB x (1 + 3)
- ไม่มีการลบ `captures/` และ `runtime/diag/*.zip` อัตโนมัติ ลบเองเมื่อไม่ใช้
- เหตุการณ์ปริมาณน้อย: หนึ่งบรรทัดต่อการเปลี่ยนสถานะ + หนึ่ง heartbeat ต่อนาที (ไม่มีบรรทัดต่อเฟรม) รอบการเขียนจึงเบามาก
- การเขียนล็อกไม่เคยทำให้บอทล้ม: ถ้าเขียนไม่ได้จะเตือนใน `bot.log` ครั้งเดียวแล้วบอททำงานต่อโดยไม่มี events

## 8. ความเป็นส่วนตัว

**ไม่เคยถูกบันทึกใน events.jsonl / run-summary.json / bundle**
- ภาพหน้าจอหรือข้อมูลภาพใดๆ (มีแค่ชื่อไฟล์ capture)
- รหัสผ่าน, ชื่อแอคเคาท์/อีเมล, เนื้อหา config (มีแค่คีย์ตัวเลข/โหมดที่ไม่ลับตามตาราง `run_start`)
- path ของ config, ldplayer, adb และ home directory (ถูกแทนด้วย `~`)
- ข้อความดิบจากหน้าจอ, bytes ของเอาต์พุต adb (ขึ้นเป็นจำนวน bytes), บรรทัดคำสั่ง adb เต็ม
- ข้อความ alert เป็นข้อความตายตัว + ชื่อสถานะ + ตัวเลข (เหมือน toast) ส่วนเหตุผล halt (`reason`) เป็นข้อความของ policy ซึ่งไม่มีข้อมูลแอคเคาท์

**ข้อควรทำ**
- ห้าม commit ล็อก, `events.jsonl`, `run-summary.json`, `captures*`, หรือ `diag-*.zip` (repo นี้เป็น public; ทั้งหมดอยู่ใน `.gitignore` แล้ว อย่าใช้ `git add -f`)
- bundle ส่งให้เฉพาะคนที่ช่วยแก้ปัญหา ตรวจ `env.txt` และ `README.txt` ก่อนส่งได้ (เป็นข้อความธรรมดา)
- ถ้าสร้างโฟลเดอร์ผลลัพธ์ใหม่นอก `runtime/`, `logs*/`, `captures*/` ต้องเพิ่มลง `.gitignore`

## 9. แก้ปัญหา: อาการ -> ดูอะไร

| อาการ | ดูที่ไหน | ตีความ |
|---|---|---|
| บอทตาย exit 2 / "driver failure" | `analyze` หัวข้อ Driver; `events.jsonl` กรอง `adb_*` และ `halt` (`driver_failure: true`) | ลำดับ `adb_retry` (plain -> retry -> restart_server -> reboot) แล้ว `adb_failure` บอกว่าล้มที่ขั้นไหน ถ้าถึง `reboot` แต่ไม่กลับมา ดูสถานะอีมูเลเตอร์ (`docs/launcher.md`) |
| adb สะดุดบ่อยแต่บอทไม่ตาย | `adb_retry`, `screencap_retry`, `screencap_salvaged` ใน heartbeat (`adb_errors`, `driver`) | สะดุดเป็นช่วงๆ มักเป็นเพราะ RAM ตึงหรืออีมูเลเตอร์หนัก เทียบกับ `free_ram_mb` |
| บอทค้าง / ไม่ขยับ | heartbeat ล่าสุดใน `events.jsonl` (ห่างเกิน 3 รอบ = ลูปค้าง); `status.json` `updated_at`; `run-summary.json` ที่ `updated_at` ไม่เดิน | ไม่มี `run_end` + heartbeat หยุด = โปรเซสค้างหรือถูกฆ่า ดู `loop_ms_max` ของ heartbeat สุดท้ายว่ามีรอบช้าก่อนค้างไหม |
| ฟาร์มแต่ไม่ได้ EXP (stalled) | `alert` ชนิด `stalled`/`no_progress`/`state_stuck`; `seconds_per_state` | ดูว่าเวลาไปอยู่สถานะไหน (UNKNOWN, DEAD, LOAD_FAILED) |
| บอท halt | `halt` + `state` ก่อนหน้า (event `state` ล่าสุด), `alerts.log`, PNG ใน captures ที่ชื่อเวลาใกล้เคียง (`capture`) | reason ของ policy บอกเงื่อนไข; ใช้ `captures-index.txt` หาภาพที่เกี่ยวข้อง |
| หลุดการเชื่อมต่อ / ปิดปรับปรุง | `alert` ชนิด `disconnected`, `maintenance`, `back_online` (`n` = วินาทีที่ออฟไลน์); `state` ที่ไป DISCONNECTED | ดูเวลาระหว่าง `disconnected` กับ `back_online` |
| RAM ต่ำ | `heartbeat.free_ram_mb`; `analyze` บรรทัด "free RAM"; แผงควบคุม (RAM ว่างของเครื่อง) | RAM ต่ำ + `adb_retry` เพิ่ม = ลดจำนวนอินสแตนซ์ |
| ไดรเวอร์กู้คืนเอง | `adb_retry` `step`, `screencap_salvaged`, `driver_events` ใน `run-summary.json` | `plain`/`retry` = ชั่วคราว; `restart_server`/`reboot` = หนักกว่าปกติ |
| รอบลูปช้า | `heartbeat.loop_ms_avg/max`, `screencap_ms_*` | screencap ช้า = adb/อีมูเลเตอร์; loop ช้าแต่ screencap เร็ว = ฝั่งตรวจภาพ/CPU |
| ไม่รู้ว่ารันหนึ่งจบเพราะอะไร | `analyze` (Exit code / Reason / Halt) หรือบรรทัด `run_end` สุดท้าย | `exit_code` -1 = exception, -2 = ไม่มีสถานะจบ |
| ต้องส่งข้อมูลให้คนช่วย | `python -m bot.diag bundle` (ข้อ 6) | แนบ `.zip` ที่ได้ |

## 10. สิ่งที่ยังไม่ครอบคลุม

- ไม่มี heartbeat จากเธรดแยก: ถ้าลูปหลักค้างอยู่ในคำสั่งเดียวนานๆ จะเห็นจากช่องว่างของ heartbeat เท่านั้น (ไม่มีบรรทัดว่า "กำลังค้าง")
- รอบลูปที่วัดคือเวลาของ `Brain.step()` (screencap, ตรวจภาพ, ตัดสินใจ, ลงมือ) ไม่รวม `poll_interval_s` ที่รอ
- ถ้า config ผิด (exit 3) ก่อนโหลดเสร็จ จะยังไม่มี `events.jsonl` (ดูข้อความที่ stderr)

## บันทึกตรวจสอบคำสั่งของแผงควบคุม (`panel-audit.jsonl`)
- ที่: `runtime/fleet/panel-audit.jsonl` (หมุนไฟล์เหมือน `events.jsonl`; ไม่เข้า git)
- ทุกคำสั่ง POST ที่เข้าแผง (เริ่ม/หยุด/เริ่มใหม่/หยุดทั้งหมด/ล้มการหยุดฉุกเฉิน) หนึ่งบรรทัด `kind: "command"` ฟิลด์: `outcome` = `accepted` (แผงรับ) / `refused` (แผงปฏิเสธ เช่น `low_ram`, `busy`) / `rejected` (เว็บเซิร์ฟเวอร์ตีกลับ: `token`, `host`, `origin`, `content-type`, `not_allowed`), `reason`, `action`, `index`, `mode`, `confirm_main`, `peer` (ที่อยู่ที่เรียก), `origin`, `ua` (User-Agent ตัดแล้ว) ไม่มีโทเคนและไม่มีเนื้อ body
- ใช้ตอบคำถาม "ใครสั่งเริ่มบอท": `rejected/token` มักเป็นปุ่มที่กดจากหน้าเก่าก่อนรีสตาร์ทแผง; `accepted ... start` ของ index 0 ต้องมี `confirm_main: true` เสมอ
- สาเหตุที่เพิ่ม: 2 ธ.ค. บอท main ถูกเริ่มหลังรีสตาร์ทแผงโดยไม่มีใครบอกได้ว่าใครสั่ง (ไม่พบเส้นทางเริ่มอัตโนมัติในโค้ด; ล็อกการรันของแผงแสดงว่าผู้ใช้เริ่ม/หยุดผ่านแผงหลายรอบในบ่ายนั้น)
