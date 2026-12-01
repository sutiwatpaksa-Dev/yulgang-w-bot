# Yulgang W BOT

บอทฟาร์มสำหรับเกม **Yulgang W** (มือถือ) ผ่าน Android emulator + adb เขียนด้วย Python 3.12
เป้าหมาย: 1 ตัว → 20 ตัว → 1,000+ ตัว รวมโมดูลขายของ และทดสอบข้อจำกัดของเกม (เช่น IP limit)

แพลตฟอร์ม: พัฒนาและรันบน **Windows** + **LDPlayer 9** (จอ 1600x900)

## สถานะ (2026-11-30)
เฟส 1 (บอทตัวเดียว) — **กำลังพัฒนา ยังไม่ผ่านเกณฑ์** (ฟาร์ม 4 ชม. ไม่ต้องดูแล)
- ทำแล้ว: config, adb driver (timeout + กู้อัตโนมัติ), vision (เทมเพลต/สีแถบ HP-MP/ฟองนำทาง), state machine, **โหมดเควส** เบื้องต้น
- เทสต์ 850+ ตัว (เทสต์เทียบเฟรมเกมจริงรันเฉพาะเมื่อมี `tests/frames/` ในเครื่อง ไม่อยู่ใน git)
- ค้างอยู่: เควสวิชาตัวเบา (ติดปุ่มลัด LDPlayer แย่งการแตะ), กดรับอัตโนมัติ, จิ๊กซอว์, entry point `python -m bot`, โหมดมอน/เลเวล, โมดูลขาย

## โครงสร้าง
```
bot/driver/   ห่อ adb/ldconsole (ไม่มีตรรกะเกม)
bot/vision/   เทมเพลต, อ่านแถบ HP/MP, ตรวจภาพเปลี่ยน, ฟองนำทาง
bot/states/   Detector (ภาพ→สถานะ) · Policy (สถานะ→การกระทำ) · Executor
bot/brain.py  ลูป screencap → detect → decide → execute
config/       ตัวอย่าง config (ไฟล์ *.local.yaml ถูก ignore)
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
- [docs/handoff.md](docs/handoff.md) — สถานะล่าสุดและงานถัดไป (อ่านก่อน)
- [docs/worklog-2026-11-30.md](docs/worklog-2026-11-30.md) — บันทึกการทำงานรายวัน
- [docs/design.md](docs/design.md) · [docs/plan.md](docs/plan.md) — ออกแบบและแผนเฟส 1
- [docs/decisions.md](docs/decisions.md) — บันทึกการตัดสินใจ D1–D21 และเหตุผล
- [docs/game-progression.md](docs/game-progression.md) — สิ่งที่พบจากเกมจริง (หน้าจอ, เควส, ปลดล็อก)
- [docs/requirements.md](docs/requirements.md) · [docs/scope.md](docs/scope.md) — ความต้องการและขอบเขต
- [CLAUDE.md](CLAUDE.md) — กฎการทำงานของ Claude Code ในโปรเจกต์

## ข้อควรระวัง
การรันบอท/หลายแอคเคาท์อาจผิดข้อกำหนดของเกมและทำให้แอคเคาท์ถูกแบน ใช้แอคเคาท์ทดสอบเท่านั้น
ห้าม commit ภาพหน้าจอเกม แอคเคาท์ หรือรหัสผ่าน
