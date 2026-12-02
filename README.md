# Yulgang W BOT

บอทฟาร์มสำหรับเกม **Yulgang W** (มือถือ) ผ่าน Android emulator + adb เขียนด้วย Python 3.12
เป้าหมาย: 1 ตัว → 20 ตัว → 1,000+ ตัว รวมโมดูลขายของ และทดสอบข้อจำกัดของเกม (เช่น IP limit)

แพลตฟอร์ม: พัฒนาและรันบน **Windows** + **LDPlayer 9** (จอ 1600x900)

## สถานะ (2026-12-02)
เฟส 1 (บอทตัวเดียว) — **ยังไม่ผ่านเกณฑ์** (ฟาร์ม 4 ชม. ไม่ต้องดูแล) · ทิศทางล่าสุด: **ให้หลายบัญชีฟาร์มพร้อมกันก่อน** (เป้า ~30)
- ทำแล้ว: config, adb driver (timeout + กู้อัตโนมัติ), vision (เทมเพลต, ตัวอ่านตัวเลข EXP/DEF, ฟองนำทาง, จุดแดง, ป้ายแนะนำ), state machine, **โหมดเควสเต็มชุด** (ดันเจี้ยน EXP, บอสส่วนตัว, หน้าวรยุทธ์, ฟาร์มเลเวลผ่านหน้า "บอท"), กู้การเชื่อมต่อ/โปรโมต/รางวัล, ระบบแจ้งเตือน, **ฟลีตและแผงควบคุมหลายเครื่อง** (เว็บในเครื่อง), ตัวเปิดแบบดับเบิลคลิก
- เทสต์ราว 3,700 ตัว (เทสต์เทียบเฟรมเกมจริงรันเฉพาะเมื่อมี `tests/frames/` ในเครื่อง ไม่อยู่ใน git)
- ค้างอยู่: ทดสอบกองหลายเครื่องจริงเต็มรอบ, สร้างตัวละครอัตโนมัติ, ขั้นอุปกรณ์/ตีบวก, โมดูลขาย (เลื่อน), **ทางเลือก box phone** (ดู `docs/box-phone-option.md`)

## โครงสร้าง
```
bot/driver/   ห่อ adb/ldconsole (ไม่มีตรรกะเกม)
bot/vision/   เทมเพลต, อ่านแถบ HP/MP, ตรวจภาพเปลี่ยน, ฟองนำทาง
bot/states/   Detector (ภาพ→สถานะ) · Policy (สถานะ→การกระทำ) · Executor
bot/brain.py  ลูป screencap → detect → decide → execute
bot/fleet/    ฟลีต: จัดการหลายอินสแตนซ์ LDPlayer (`python -m bot.fleet`)
bot/control/  แผงควบคุมหลายเครื่อง (เว็บในเครื่อง `python -m bot.control`)
launcher/     ตัวเปิดแบบดับเบิลคลิก (.bat)
config/ configs/  ตัวอย่าง config (ไฟล์ *.local.yaml ถูก ignore)
assets/templates/  เทมเพลต UI ที่ตัดจากเกม
tests/        pytest
```

## เริ่มใช้งาน
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install numpy opencv-python pyyaml pytest
.\.venv\Scripts\python.exe -m pytest -q
```
คัดลอก `config/bot.example.yaml` เป็น `config/bot.local.yaml` แล้วแก้ path ของ LDPlayer
ข้อกำหนด emulator: เปิด ADB local connection, **ลบ key mapping ของ LDPlayer ให้เหลือปุ่มเดิน** (ดู D21)

## เอกสาร
- **[docs/README.md](docs/README.md) — สารบัญเอกสารทั้งหมด**
- [docs/handoff.md](docs/handoff.md) — สถานะล่าสุดและงานถัดไป (อ่านก่อน)
- [docs/control.md](docs/control.md) — แผงควบคุมหลายเครื่อง · [docs/launcher.md](docs/launcher.md) · [docs/fleet.md](docs/fleet.md)
- [docs/box-phone-option.md](docs/box-phone-option.md) — ทางเลือกใช้ box phone แทน emulator
- [docs/worklog-2026-11-30.md](docs/worklog-2026-11-30.md) — บันทึกการทำงานรายวัน
- [docs/design.md](docs/design.md) · [docs/plan.md](docs/plan.md) — ออกแบบและแผนเฟส 1
- [docs/decisions.md](docs/decisions.md) — บันทึกการตัดสินใจ D1–D39 และเหตุผล
- [docs/game-progression.md](docs/game-progression.md) — สิ่งที่พบจากเกมจริง (หน้าจอ, เควส, ปลดล็อก)
- [docs/requirements.md](docs/requirements.md) · [docs/scope.md](docs/scope.md) — ความต้องการและขอบเขต
- [CLAUDE.md](CLAUDE.md) — กฎการทำงานของ Claude Code ในโปรเจกต์

## ข้อควรระวัง
การรันบอท/หลายแอคเคาท์อาจผิดข้อกำหนดของเกมและทำให้แอคเคาท์ถูกแบน ใช้แอคเคาท์ทดสอบเท่านั้น
ห้าม commit ภาพหน้าจอเกม แอคเคาท์ หรือรหัสผ่าน
