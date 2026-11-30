# Decision log

สถานะ: **Decided** = ผู้ใช้ตกลงแล้ว, **Proposed** = ข้อเสนอของ Claude รอยืนยัน

## D1 — ทำทีละเฟส เริ่มจากบอทตัวเดียว (Decided)
ผู้ใช้: "ขั้นแรกน่าจะต้องทำตัวเดียวให้ได้ก่อน"
เหตุผล: ได้ตัวที่ใช้งานได้ก่อน และเรียนรู้พฤติกรรมเกมก่อนขยาย

## D2 — เรื่องขายของไว้ทีหลัง (Decided)
ผู้ใช้: ขอฟาร์ม 20–100 ตัวให้ได้ก่อน

## D3 — IP limit ตรวจด้วยการทดลองแบบเพิ่มทีละขั้น (Proposed)
ทดสอบ 1/3/5/10/20 ตัวต่อ IP แล้วดูผล ไม่คาดเดา

## D4 — วิธีควบคุมเกม: อ่านจอ + ส่ง input (Proposed — รอรู้แพลตฟอร์ม)
ตัวเลือกที่พิจารณา:
- A อ่านจอ + คลิก/คีย์ — เริ่มเร็ว, เสี่ยงตรวจจับต่ำสุด, กินเครื่องเมื่อขยาย
- B อ่านหน่วยความจำ — แม่น แต่ต้อง reverse engineering และเสี่ยง anti-cheat
- C คุยกับเซิร์ฟเวอร์ตรงๆ — เบาสุด แต่ยากและเสี่ยงสุด
เลือก A สำหรับตัวแรก; ทบทวนอีกครั้งในเฟส 2–3 ตามผลวัดทรัพยากร

## D5 — แยก driver (ควบคุมเกม) ออกจาก logic ฟาร์ม (Proposed)
เพื่อรันหลายอินสแตนซ์และสลับวิธีควบคุมได้โดยไม่เขียนตรรกะใหม่

## D6 — ภาษาและเครื่องมือ: Python (Proposed)
เหตุผล: OpenCV/OCR/adb ecosystem ครบ เขียนเร็ว; ต้องอัปเป็น Python 3.12 (เครื่องมี 3.9)

## D7 — เกมเป็นมือถือ → ใช้ Android emulator + adb (Decided: ใช้ emulator / Proposed: ตัวที่ใช้)
ผู้ใช้: เป็นเกมมือถือ ต้องใช้ emulator
- เฟส 1 บน Mac นี้: Android Studio Emulator (arm64) + adb/scrcpy (ฟรี, เร็วบน M-series, สคริปต์ควบคุมได้ดี)
  ทางเลือก: BlueStacks Air (ใช้ง่ายกว่าแต่ควบคุมด้วยสคริปต์ได้น้อย)
- เฟส 2-3 (20-100 ตัว): Mac ไม่พอ → ต้องย้ายไปเครื่อง Windows/เซิร์ฟเวอร์ที่ใช้ emulator แบบ multi-instance
  (เช่น LDPlayer/MuMu/BlueStacks) — เลือกตอนเริ่มเฟส 2 หลังวัดทรัพยากรต่อตัวจริง
- driver (D5) ต้องห่อ adb ไว้ เพื่อย้าย emulator ได้โดยตรรกะฟาร์มไม่เปลี่ยน

### ผลทดสอบ LDPlayer 9 บน Windows (2026-11-30) — ผ่านทั้ง 3 ข้อของ D9
- LDPlayer 9.5.48.0 ติดตั้งที่ `D:\LDPlayer\LDPlayer9` (ค่านี้ไปอยู่ใน config ไม่ฝังโค้ด)
- เกม Yulgang W (SEA) package `com.efun.aerxjhw.sea.ld`, activity `com.efun.lqs.android.MainActivity` เปิดใน emulator ได้ เรนเดอร์ปกติ
- อินสแตนซ์: Android 9, ABI x86_64, `wm size` = 1600x900 (ค่าจาก `ldconsole list2` เคยบอก 1280x720 ไม่ตรง → driver ต้องอ่าน `wm size` ตอนเริ่ม)
- adb: ใช้ `127.0.0.1:5555` ระบุด้วย `-s` เสมอ (adb เห็นเครื่องเดียวกันสองชื่อ: `emulator-5554` กับ `127.0.0.1:5555`)
- ต้องเปิด LDPlayer → Settings → Other settings → ADB debugging → Open local connection และรีสตาร์ท emulator ถึงจะเสถียร (ก่อนตั้งค่าเจอ offline / หายจากรายการ)
- `adb exec-out screencap -p` ได้ภาพเกมจริง (1600x900, ไม่ใช่จอดำ) และเกมไม่ตัด adb ขณะรัน
- บน PowerShell 5.1 ห้ามใช้ `>` กับข้อมูลไบนารี ให้ผ่าน `cmd /c` (ใน Python ใช้ subprocess อ่าน stdout เป็น bytes)
- สถานะ: **Decided** ใช้ LDPlayer 9 ในเฟส 1 (ผู้ใช้ยืนยัน 2026-11-30) ยังไม่ได้เทียบกับ MuMu 12 ทบทวนตอนเริ่มเฟส 2

## D8 — Repo เป็น private บน GitHub (Proposed→ทำแล้ว)
เหตุผล: โปรเจกต์บอทเกม ไม่ควรเปิดสาธารณะ; เปลี่ยนได้ทุกเมื่อ

## D9 — พัฒนาและรันบน Windows (Decided)
ผู้ใช้: ให้ระบุว่าพัฒนาบน Windows
เหตุผล: emulator ที่ใช้ฟาร์มหลายตัว (LDPlayer, MuMu, BlueStacks, Nox) อยู่บน Windows และมี multi-instance manager; Mac M-series ขยาย 20-100 ตัวไม่ได้
ผลต่อการตัดสินใจก่อนหน้า: D7 เปลี่ยนจาก "Android Studio Emulator บน Mac ในเฟส 1" เป็น "emulator บน Windows ตั้งแต่เฟส 1" — ตัวที่ใช้ยังเป็น Proposed (ดูผลทดสอบ 3 ข้อ: เกมรันได้ไหม / adb ต่อได้ไหม / มี CLI สร้างหลายอินสแตนซ์ไหม)
แนวทางทำงาน (Proposed): ลง Claude Code บนเครื่อง Windows, clone repo จาก GitHub แล้วพัฒนา/ทดสอบ/รัน emulator ในเครื่องเดียวกัน
