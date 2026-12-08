# สารบัญเอกสาร (docs) — อัปเดต 2026-12-02

เริ่มที่ **[handoff.md](handoff.md)** (สถานะล่าสุดและงานถัดไป) แล้วเลือกตามที่ต้องการ

## ใช้งาน (สำหรับคนที่รันบอท)
| เอกสาร | ใช้ทำอะไร |
|---|---|
| [launcher.md](launcher.md) | ตัวเปิดบอทแบบดับเบิลคลิก (เมนู เริ่ม/หยุด/สถานะ) ไม่ต้องพิมพ์คำสั่ง |
| [control.md](control.md) | **แผงควบคุมหลายเครื่อง** (หน้าเว็บในเครื่อง): ตั้งค่า, เปิดใช้, ปุ่มแต่ละปุ่ม, บัญชีหลัก, แก้ปัญหา |
| [fleet.md](fleet.md) | ฟลีตแบบคำสั่ง (`python -m bot.fleet`): สร้างอินสแตนซ์ใหม่, สอบเทียบ, รันหลายตัว |
| [../skills/README.md](../skills/README.md) | **skill สำหรับ Claude Code** (`box-phone-run`: รันบนมือถือจริง/box) และวิธีติดตั้ง |
| [logging.md](logging.md) | **ล็อกและการวินิจฉัย**: แผนที่ไฟล์ล็อก, `events.jsonl`/`run-summary.json`, `python -m bot.diag analyze` / `bundle`, ความเป็นส่วนตัว, ตารางแก้ปัญหา |

## ออกแบบและการตัดสินใจ
| เอกสาร | เนื้อหา |
|---|---|
| [decisions.md](decisions.md) | บันทึกการตัดสินใจ D1–D39 พร้อมเหตุผล (Decided = ผู้ใช้ตกลง, Proposed = ข้อเสนอ) |
| [design.md](design.md) · [plan.md](plan.md) | ออกแบบและแผนเฟส 1 (บอทตัวเดียว) |
| [requirements.md](requirements.md) · [scope.md](scope.md) | ความต้องการและขอบเขต |
| [control-panel-design.md](control-panel-design.md) | ร่างออกแบบแผงควบคุม (อนุมัติแล้ว → D39) |
| [box-phone-option.md](box-phone-option.md) | **ทางเลือกใช้ box phone / มือถือจริงแทน emulator** (ข้อเสนอ ยังไม่ทดลอง) |
| [box-runbook.md](box-runbook.md) | **คู่มือทดลอง box phone ครั้งแรก** (สำหรับคนหน้าเครื่อง box): ตัวตรวจแบบอ่านอย่างเดียว `tools/box_probe.py`, อ่านผล PASS/WARN/FAIL, สร้าง config, แผนขยาย 1→3→10→20→40, เงื่อนไขหยุด |
| [box-registry.md](box-registry.md) | **ทะเบียน box phone**: ช่อง↔serial↔ตัวละคร, ปัญหา P1–P6, ผลขนาดจอ (ข้อเท็จจริงจากการทดสอบจริง) |
| [box-roadmap.md](box-roadmap.md) | แผนอนาคต box (Proposed): sleep, ภาษาไทย, สร้างตัวละคร, preflight |
| [box-run-log-2026-12-03.md](box-run-log-2026-12-03.md) | สรุปผลรันจริง 7 เครื่อง 3 ธ.ค. (สถานะ, สาเหตุหยุด, สถิติ driver) |
| [box-playbook.md](box-playbook.md) | แนวคิดที่สอนบอทให้ดูแลเครื่องเอง (จอหรี่, บันไดปลุก, ตัวเฝ้าความคืบหน้า, วงจรเรียนรู้ฟอง) (Proposed) |
| [box-fixes-2026-12-08.md](box-fixes-2026-12-08.md) | D61: ยกความสว่างเฟรมหรี่ + จำแนกฟองไกด์ด้วยรูปร่างตัวอักษร (ทำแล้ว ผ่านเทสต์) |
| [box-lock-screen.md](box-lock-screen.md) | หน้าจอล็อกของเกม "Drag Lock icon to unlock": ผลทดลองลากปลดล็อก, สเปกตรวจจับ, ข้อเสนอออกแบบ |
| [worklog-2026-12-08.md](worklog-2026-12-08.md) | **สมุดงาน 8 ธ.ค.: ทดสอบบน box phone, ปัญหาการรัน, แผนถัดไป** |

## ความรู้จากเกมจริง
| เอกสาร | เนื้อหา |
|---|---|
| [game-progression.md](game-progression.md) | หน้าจอ เควส ปลดล็อก สคริปต์ที่ตรวจแล้ว (สร้างตัวละคร, ตัวเบา, ตลาด, ฟาร์มเลเวลผ่านหน้า "บอท") |

## บันทึกการทำงาน
- [worklog-2026-11-30.md](worklog-2026-11-30.md) · [worklog-2026-12-01.md](worklog-2026-12-01.md) · [worklog-2026-12-03.md](worklog-2026-12-03.md)
- งานวันที่ 2 ธ.ค. สรุปอยู่ในหัวข้อ "สถานะล่าสุด 2026-12-02" ของ [handoff.md](handoff.md)

## กฎของโปรเจกต์
- [../CLAUDE.md](../CLAUDE.md) — กฎการทำงานของ Claude Code (ออกแบบก่อนเขียน, TDD, ตรวจก่อนบอกว่าเสร็จ)
- ห้าม commit: ภาพเกม/เฟรม (`tests/frames`, `captures*`), บัญชี/รหัสผ่าน, ไฟล์ตั้งค่าท้องถิ่น (`config/*.local.yaml`, `configs/*.local.yaml`), `runtime/`, ล็อก

## ลำดับอ่านที่แนะนำ
1. คนใหม่ในทีม: `handoff.md` → `launcher.md` → `control.md`
2. นักพัฒนา: `CLAUDE.md` → `decisions.md` → `design.md` → `game-progression.md`
3. ตัดสินใจเรื่องฮาร์ดแวร์/ขยายเครื่อง: `box-phone-option.md` + หัวข้อฮาร์ดแวร์ใน `handoff.md`
