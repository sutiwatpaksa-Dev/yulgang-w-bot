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
}
