# Handoff (อัปเดต 2026-11-30 สิ้นวัน)

อ่านก่อน: `CLAUDE.md`, `worklog-2026-11-30.md`, `decisions.md`, `design.md`, `plan.md`, `game-progression.md`
ผู้ใช้: นายสุทิวัส junior dev ถนัด backend ตอบตรงประเด็น กระชับ ภาษาไทย ไม่เกริ่น ค้านตรงๆ ถ้าไอเดียไม่ดี; **ชอบให้ลงมือเร็ว ไม่ชอบรอนาน**

## สถานะ
- เฟส 1: design อนุมัติแล้ว โค้ดมีถึงงาน 5 + โหมดเควส (ดูตาราง worklog) · เทสต์ 652 ผ่าน
- Branch `claude/upbeat-allen-8zxqn7` ยังไม่ push · repo: `C:\Users\Blicktech\Desktop\YOGANG\yulgang-w-bot`
- ตัวละครทดสอบ ~Lv.15 ฝ่ายธรรมะ; อาจมีบอทโหมดเควสรันค้างอยู่ใน emulator (ตรวจ `ldconsole`/หน้าจอก่อนเริ่ม)

## วิธีรัน
```powershell
cd C:\Users\Blicktech\Desktop\YOGANG\yulgang-w-bot
.\.venv\Scripts\python.exe -m pytest -q          # เทสต์ทั้งหมด (~70 วิ)
```
- config โหมดเควสตัวอย่าง: `config/bot.quest.local.yaml` (ถูก ignore) — ดู `config/bot.example.yaml`
- ตัวรันทดลองอยู่ใน scratchpad ของ session (ไม่อยู่ใน repo) → **ยังไม่มี entry point ใน repo**: ต้องเขียน `python -m bot` (config → Driver → Detector → Policy → Executor → Brain.run) เป็นงานแรกๆ
- เฟรมเต็มจอสำหรับเทสต์: `tests/frames/*.png` (ไม่เข้า git; ถ้าไม่มีเทสต์เฟรมจริงจะ skip)

## ข้อเท็จจริงสำคัญ (ตรวจแล้ว)
- LDPlayer 9 ที่ `D:\LDPlayer\LDPlayer9`, adb `127.0.0.1:5555`, จอ 1600x900, เกม `com.efun.aerxjhw.sea.ld`
- **ห้าม** `svc wifi/data disable` (adb ค้าง) · PowerShell 5.1 ใส่ BOM กับ `Set-Content -Encoding utf8` (ทำ TOML/YAML พัง) · ห้าม `>` กับไบนารีใน PowerShell
- git ในเครื่องนี้ไม่มี identity → ใช้ `GIT_AUTHOR_*`/`GIT_COMMITTER_*` = `Claude <noreply@anthropic.com>` ต่อคำสั่ง
- ไม่มี Superpowers plugin (แนะนำให้ผู้ใช้ติดตั้งเอง) — ทำตามแนวทางเดียวกันด้วยมือ
- `.claude/settings.local.json` มีกฎอนุญาต `adb ... shell input swipe` ที่ผู้ใช้เพิ่มเอง (ผมแก้สิทธิ์ตัวเองไม่ได้) — ไม่ commit

## ลำดับงานถัดไป (แนะนำ)
1. เขียน entry point `python -m bot` + log ไฟล์ + สถิติต่อชั่วโมง (งาน 9) เพื่อรันได้นอก session
2. **กดรับอัตโนมัติ**: ใส่อุปกรณ์ทันที / อัปชื่อเสียง (ผู้ใช้ยืนยันว่าต้องทำ) — ต้องจับภาพหน้าที่มีปุ่มรับก่อน (ขอผู้ใช้บอกตอนจุดแดงขึ้น); ทำแทน MENU_SCREEN ที่กด Back อยู่ (วนลูปได้)
3. ตัวแก้จิ๊กซอว์ — ต้องมีหน้าจิ๊กซอว์เปิดค้างให้ลองลากทีละชิ้น (บอทหยุดที่ JIGSAW พร้อมภาพ)
4. งาน 4 (อ่านตัวเลข) → เช็ก DEF ก่อนท้าทายบอส, ค่า EXP/นาที สำหรับตรวจค้าง
5. งาน 7 (STALLED/กันตายวนละเอียด) → รันทดสอบยาว 30 นาที → 4 ชม.
6. MonsterMode/LevelMode (D12) → เข้าตลาดเมื่อเลเวลถึง → ออกแบบโมดูลขาย (D17: ขาย (ชื่อ, ราคา) ทุกชิ้นที่มี; ราคาต่อไอเท็ม; มีบอทตั้งราคาเท่ากันเยอะ)

## กฎที่ต้องจำ
- ห้าม commit: ภาพจากเกม, แอคเคาท์/รหัสผ่าน, `.claude/`, `config/*.local.yaml`
- ห้ามตัดสินใจแทนผู้ใช้: เลือกฝ่าย/การเลือกถาวร, ด่านตรวจบอท (CHALLENGE), ซื้อ/ขายจริง
- การตัดสินใจใหม่ → `decisions.md` (Decided/Proposed) · ก่อนบอกว่าเสร็จต้องรันตรวจจริงและรายงานตามจริง

---
## อัปเดต 2026-12-01 (อ่านส่วนนี้ก่อน; ทับส่วนเก่าที่ขัดกัน)
- **รันทุกอย่างใน WSL2** (Smart App Control บล็อก numpy/opencv บน Windows — D22): `wsl -d Ubuntu-24.04 -u root --cd /mnt/c/Users/Blicktech/Desktop/YOGANG/yulgang-w-bot -- /opt/ygvenv/bin/python -m pytest -q -p no:cacheprovider` (981 ผ่าน) · ตั้งค่า WSL ใหม่ด้วย `scripts/wsl_setup.sh` (ต้องลด MTU เป็น 1400)
- **มี entry point แล้ว:** `PYTHONPATH=. /opt/ygvenv/bin/python -m bot --config config/bot.run.local.yaml [--log-dir logs --capture-dir captures --stop-file PATH]` · exit 0=หยุดด้วยสัญญาณ/ไฟล์หยุด, 1=Halt, 2=driver ล้มเหลว, 3=config ผิด · log หมุนไฟล์ + สถิติรายชั่วโมง · ตรวจแล้วกับเกมจริง: cold start ผ่านเองได้ และ Ctrl-C หยุดสะอาด (`scripts/wsl_run_check.sh`)
- config สำหรับ WSL: `ldplayer_path: '/mnt/d/LDPlayer/LDPlayer9'` (ไฟล์ `config/*.local.yaml` ไม่เข้า git)
- **กู้หน้าโหลดล้มเหลว + หน่วงรีสตาร์ท** เสร็จแล้ว (D23)
- **รูปแบบทำงานกับ subagent (ผู้ใช้กำหนด):** ปัญหาที่ต้องออกแบบ → Opus (อ่านอย่างเดียว ให้สเปก) · ลงมือ/รวบรวมผล → Sonnet (TDD, ห้าม commit) · **ผู้ประสานงานต้องรันเทสต์ซ้ำเองและทดสอบกับเกมจริงก่อน commit** (เคยเจอ subagent ข้ามขั้นแดงก่อนเขียนโค้ด)
- เซิร์ฟเวอร์เกมปิดปรับปรุง 01/12/2026 14:30–17:00 (UTC+7); หลังอัปเดต UI/เทมเพลตอาจเปลี่ยน — รันเทสต์เฟรมจริงซ้ำ และเก็บหน้าล็อกอินตอนปิดปรับปรุง/หน้าแพตช์ (ยังไม่เคยเห็น)
- ค้างอยู่: ปุ่มลัด LDPlayer ยังบัง (D21) ทำให้เควสวิชาตัวเบาติด, กดรับอัตโนมัติ (ใส่อุปกรณ์/ชื่อเสียง), จิ๊กซอว์, โหมดมอน/เลเวล, โมดูลขาย (D17), ทดสอบรัน 30 นาที→4 ชม.
