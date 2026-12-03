# skills/ — skills ของโปรเจกต์ (Claude Code และ Google Antigravity)

รูปแบบเดียวกัน (มาตรฐาน Agent Skills): โฟลเดอร์ชื่อ skill + ไฟล์ `SKILL.md` ที่มี frontmatter `name` และ `description`

| skill | ใช้เมื่อ |
|---|---|
| [`box-phone-run`](box-phone-run/SKILL.md) | รันบอทบน box phone / มือถือจริง: อ่านผล probe, ตัดสินใจ, สร้าง config, รัน 1 เครื่อง, ขยายทีละขั้น |

## ที่เก็บในโปรเจกต์ (มี 2 สำเนาที่ต้องตรงกัน — มีเทสต์ตรวจ `tests/test_skills_sync.py`)
- `skills/<skill>/` — ต้นฉบับ (ใช้คัดลอกเข้า Claude Code เพราะ `.claude/` ถูก git กันไว้ มีการตั้งค่าส่วนตัว)
- `.agents/skills/<skill>/` — สำเนาที่ **Antigravity อ่านเองจากโปรเจกต์** หลัง clone/เปิดโฟลเดอร์ (ไม่ต้องติดตั้ง)
- แก้ที่ต้นฉบับแล้วคัดลอกทับสำเนา: `Copy-Item -Force skills\box-phone-run\SKILL.md .agents\skills\box-phone-run\SKILL.md`

## ติดตั้ง
**Claude Code** — เฉพาะโปรเจกต์นี้:
```powershell
New-Item -ItemType Directory -Force .claude\skills | Out-Null
Copy-Item -Recurse -Force skills\box-phone-run .claude\skills\
```
หรือทุกโปรเจกต์: คัดลอกไปที่ `%USERPROFILE%\.claude\skills\box-phone-run\` แล้วเริ่ม session ใหม่

**Google Antigravity (รวมแพ็กเกจ Ultra — แผนไม่เกี่ยวกับรูปแบบไฟล์ ผมยังไม่ได้ยืนยันว่าแผนไหนเปิดฟีเจอร์ skills ให้ ดูเอกสารของ Antigravity)**:
- เปิดโฟลเดอร์โปรเจกต์ใน Antigravity: จะเห็น skill จาก `.agents/skills/box-phone-run/` เอง (รุ่นเก่ายังรองรับ `.agent/skills/`)
- ใช้ทุกโปรเจกต์: คัดลอกโฟลเดอร์ไปที่ `~/.gemini/config/skills/box-phone-run/` (เอกสารทางการ; IDE รุ่นเก่ารองรับ `~/.gemini/antigravity/skills/`; CLI อ่าน `~/.gemini/antigravity-cli/skills/` ด้วย)
- เรียกใช้: Agent เลือกให้เองตามคำอธิบาย หรือพิมพ์ชื่อ `box-phone-run` / `/box-phone-run`; ถ้าเพิ่มไฟล์ระหว่างใช้งาน ให้ `/skills reload` หรือเริ่มบทสนทนาใหม่
- ข้อจำกัดที่เอกสารระบุ: `description` ≤ 1,024 ตัวอักษร, เนื้อหา < 500 บรรทัด (skill นี้อยู่ในเกณฑ์) — เส้นทางและพฤติกรรมของ Antigravity เปลี่ยนตามรุ่น ตรวจเอกสารล่าสุดที่ antigravity.google/docs/skills ก่อนพึ่งพา

## กฎ
- skill เป็น "คำแนะนำให้เอเจนต์" ไม่ใช่สิทธิ์: ไม่ได้ให้สิทธิ์ส่งอินพุตเข้าเครื่อง รีโมทเข้าเครื่องใคร หรือ commit ข้อมูลส่วนตัว (ระบุในไฟล์แล้ว) และคำสั่งใน skill ไม่ใช่กลไกบังคับ — เอเจนต์บางตัวรันคำสั่งเทอร์มินัลเองได้ ผู้ใช้ควรตั้งค่าการขออนุมัติคำสั่งของเครื่องมือนั้นให้เข้มไว้
- แก้ skill เมื่อขั้นตอนจริงเปลี่ยน (เช่นหลังลองกับ box จริง) และอย่าใส่ข้อมูลส่วนตัว บัญชี หรือ path เครื่องลงไป
