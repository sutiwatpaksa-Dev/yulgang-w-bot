"""Default tap points (reference resolution 1600x900, LDPlayer 9). Overridable via config `points`.

Measured by eye from real frames on 2026-11-30; confirm again if the game UI changes.
"""

DEFAULT_POINTS: dict[str, tuple[int, int]] = {
    "announcement_close": (1320, 135),   # X on the "ประกาศ" box
    "enter_game": (800, 710),            # "ตะลอนยุทธภพ" on the login screen
    "char_enter": (800, 828),            # same button on the character-select screen
    "quickuse_close": (1355, 424),       # X on the "ใช้ด่วน" popup
    "cutscene_skip": (1530, 55),         # "ข้าม >>" top-right
    "skip_confirm": (945, 618),          # "ยืนยัน" on "skip this guide?"
    "revive_in_place_free": (945, 470),  # revive in place without loss (5 gold)
    "revive_in_place": (945, 587),       # revive in place (500 silver, -1% EXP)
    "revive_spawn": (945, 703),          # return to spawn and revive (free, -1% EXP)
    "map_close": (1405, 75),             # X on the world-map window
    "minimap": (1470, 150),              # tap to open the world map
    "quest_panel": (200, 235),           # quest tracker (left): auto-path to / open the quest
    "quest_follow": (1350, 705),         # "ไล่ตาม" on the quest-detail window
    "quest_detail_close": (1510, 128),   # X on the quest-detail window
    "boss_accept": (1245, 620),          # "ท้าทาย" on the boss prompt
    "boss_cancel": (1245, 690),          # "ยกเลิก" on the boss prompt
    "tap_continue": (800, 450),          # centre of the screen on "แตะหน้าจอเพื่อดำเนินการต่อ"
    "skills_button": (1553, 572),        # lower half of the "วิชายุทธ์" icon: LDPlayer's key-mapping overlay (e.g. "R") covers the upper half
    "gear_icon": (1553, 668),         # lower half of the HUD "อุปกรณ์" icon (guide: "แตะเปิดหน้าอุปกรณ์"; key overlay covers the upper half)
    "char_button": (1553, 450),          # lower half of the HUD "ตัวละคร" icon (visible after "เพิ่มเติม" opened the menu)
    "more_button": (1552, 350),          # lower half of the HUD's "เพิ่มเติม" icon (guide: "เรามาเรียนรู้วิชาตัวเบากันเถอะ"); its menu then holds "วิชายุทธ์"
    "support_tab": (415, 202),            # "ซัพพอร์ต" tab of the skills page (guide: "เลือกซัพพอร์ต", arrow points at it)
    "quit_cancel": (653, 618),           # "เล่นต่อ" on "ยืนยันออกจากเกมหรือไม่?" (never the right one)
    "event_popup_close": (1455, 140),    # white X on promo/event banners (not their "ไป" button)
    "load_retry": (940, 618),            # "รับซ้ำ" (retry) on the load-error dialog; NEVER the "ออก" (exit) button
    "wake_tap": (800, 250),              # plain tap on the open field: leaves the idle "continuous mode"
    "lock_key": (799, 495),               # where the game's lock-screen key shows (same on 5 box phones, docs/box-lock-screen.md §6.1); dragged blind right after the wake tap
    "unlock_leave_tap": (200, 235),      # plain tap on the open field right after the lock screen was dragged away: leaves the continuous-mode page behind it
    "event_go": (1262, 355),             # orange "ไป" on the first row of the level-up activity popup
    "dungeon_challenge": (1312, 820),    # "ท้าทาย" on the EXP-dungeon page
    # NOTE (D32): deliberately NO point for the "ยินดีด้วยได้รับ" reward dialog's button ("ปิด" /
    # "ยืนยัน") nor for the offline window's "รับ": they are tapped only where their template matched.
    "dungeon_page_back": (45, 45),       # back arrow on the EXP-dungeon page
    # NOTE: there is deliberately NO point for the in-dungeon "ออก" (exit) button (~1480,60):
    # the bot must never tap it, or it leaves the dungeon.
    # Personal boss (D27). NOTE: there is deliberately NO point for the in-fight "ออก" (exit)
    # button (~1480,45): the bot must never tap it, or it abandons the fight.
    "boss_icon": (1259, 60),             # lower half of the "บอส" HUD icon (guide: "ลองท้าทายบอสผู้เล่นได้แล้ว!"); key-mapping overlays may cover the top
    "boss_enter": (1312, 830),           # "เข้า" on the personal-boss page
    "boss_page_back": (45, 45),          # back arrow on the personal-boss page
    "boss_result_exit": (800, 650),      # "ออก" on the "ชัยชนะ" result dialog (not the in-fight exit)
    # Auto-equip (D26): only the popup's X is a remembered point (fallback when the X template
    # is not matched). The "ใส่อุปกรณ์ทันที" button has NO point: it is always tapped where its
    # template matched.
    "equip_offer_close": (1380, 423),    # X on the "better equipment" popup
    "mount_choice": (800, 770),        # "เลือกมันเลยละกัน" (game's own pick) on the mount screen
}
