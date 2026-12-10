"""Template matching (D13): find known UI pieces (dialogs, buttons) in a frame.

Most templates are matched as plain images. Pieces drawn over the moving 3D scene (the
cutscene "skip" button, the dimmed "continuous mode" title) change background every time,
so those are matched on a colour mask of just their glyphs (`pre`), inside a search region
(`roi`) that also makes matching cheaper.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from bot.vision.frames import lift_dim, normalize_frame

DEFAULT_THRESHOLD = 0.85
WHITE_MASKS = ("white", "white_dim")  # glyph masks that need bright text: matched on a lifted dim frame


@dataclass(frozen=True)
class Match:
    x: int  # centre of the match, reference (1600x900) coordinates
    y: int
    score: float
    w: int = 0  # size of the matched object when known (guide bubble)
    h: int = 0


def _yellow(img: np.ndarray) -> np.ndarray:
    return cv2.inRange(cv2.cvtColor(img, cv2.COLOR_BGR2HSV), (15, 80, 150), (35, 255, 255))


def _white(img: np.ndarray) -> np.ndarray:
    return cv2.inRange(img, (200, 200, 200), (255, 255, 255))


def _white_dim(img: np.ndarray) -> np.ndarray:
    """Like `_white`, for text that is faded in (peaks ~190 instead of 200+)."""
    return cv2.inRange(img, (165, 165, 165), (255, 255, 255))


PREPROCESS = {"none": lambda img: img, "yellow": _yellow, "white": _white,
              "white_dim": _white_dim}


@dataclass(frozen=True)
class TemplateSpec:
    threshold: float = DEFAULT_THRESHOLD
    roi: tuple[int, int, int, int] | None = None  # (x0, y0, x1, y1) in reference coordinates
    pre: str = "none"  # key of PREPROCESS


# Chosen from real frames with a wide gap between hits and the best false positive
# (cutscene_skip: hits 0.98-1.00 vs <= 0.34; auto_mode_title: 1.00 vs <= 0.18).
TEMPLATE_SPECS: dict[str, TemplateSpec] = {
    "cutscene_skip": TemplateSpec(0.8, (1400, 0, 1600, 120), "yellow"),
    "auto_mode_title": TemplateSpec(0.8, (400, 340, 1200, 460), "white"),
    # the "ท้าทาย" row sits on the 3D scene -> white-text mask (self 1.00 vs others <= 0.40)
    "jigsaw_instruction": TemplateSpec(0.8, (350, 10, 1250, 110), "yellow"),
    "tap_to_continue_text": TemplateSpec(0.8, (400, 620, 1200, 760), "white"),
    # the bubble breathes (size/text shift): hits 0.69-1.00 vs <= 0.27 elsewhere
    "guide_skills_text": TemplateSpec(0.6, (1200, 480, 1500, 600), "white"),
    "guide_equip_text": TemplateSpec(0.7, (1180, 590, 1480, 690), "white"),
    "event_popup_close": TemplateSpec(0.8, (1300, 60, 1560, 220), "white"),
    "boss_challenge_row": TemplateSpec(0.8, (1100, 560, 1500, 730), "white"),
    # gold cap of the loading bar, bottom-left of every loading splash (the art rotates, so the art
    # is no cue): 0.98+ on loading frames, <= 0.71 elsewhere (load-error dialog 0.93 outranks it)
    "loading_bar_cap": TemplateSpec(0.95, (0, 860, 60, 900), "none"),
    # body text of the load-error dialog over the gate art (self 1.00 vs others <= 0.35)
    "load_fail_text": TemplateSpec(0.85, (560, 380, 1040, 470), "none"),
    # EXP-dungeon level gate (D24); thresholds picked from the real-frame gap, see
    # tests/test_vision_real_frames.py (each is found only in its own frames)
    "dungeon_result_title": TemplateSpec(0.8, (500, 250, 1100, 380), "none"),
    "dungeon_page_title": TemplateSpec(0.85, (1150, 110, 1480, 210), "none"),
    "dungeon_timer_label": TemplateSpec(0.8, (550, 0, 1050, 130), "white"),
    "event_go_button": TemplateSpec(0.8, (1170, 320, 1360, 390), "none"),
    # white "EXP" label of the EXP/min box (D25), which moves with the HUD mode: hits 0.71-1.00
    # vs <= 0.38 on every other frame (threshold sits in the middle of that gap)
    "exp_label": TemplateSpec(0.6, (600, 560, 1000, 690), "white"),
    # personal boss quest (D27) + the game's "better equipment" popup (D26); thresholds picked
    # from the real-frame gap (hit vs best non-hit over every frame in tests/frames), see
    # docs/decisions.md D27. boss_result_title/dungeon_result_title differ by text only.
    "boss_result_title": TemplateSpec(0.8, (600, 250, 1000, 380), "none"),
    "boss_fight_title": TemplateSpec(0.8, (20, 180, 370, 245), "white"),
    "boss_page_def_label": TemplateSpec(0.8, (1150, 215, 1480, 275), "none"),
    "guide_boss_text": TemplateSpec(0.6, (1080, 130, 1420, 215), "white"),
    # "เรามาเรียนรู้วิชาตัวเบากันเถอะ" (new-account light-body skill quest): the arrow beside the
    # bubble points at the HUD's "เพิ่มเติม" (More) icon, whose menu then shows "แตะวิชายุทธ์"
    "guide_more_text": TemplateSpec(0.6, (1100, 300, 1500, 380), "white"),
    # "เลือกซัพพอร์ต" on the skills page: the arrow beside it points at the "ซัพพอร์ต" tab
    "guide_support_text": TemplateSpec(0.6, (500, 150, 850, 250), "white"),
    # skills page ("วรยุทธ์" header) and its orange "ฝึกปรือ" button; thresholds from the real-frame
    # gap, see tests/test_vision_real_frames.py
    "skills_page_title": TemplateSpec(0.8, (60, 10, 300, 90), "none"),
    # the game's "บอท" page title (level farming); thresholds from the real-frame gap
    "bot_page_title": TemplateSpec(0.8, (700, 100, 950, 175), "none"),
    # the "สกิน" wardrobe page (opened by a skin item's "ใช้"): left by Back
    "skin_page_title": TemplateSpec(0.85, (60, 15, 280, 85), "none"),
    "char_page_title": TemplateSpec(0.85, (60, 15, 280, 85), "none"),  # D58: title of the "ตัวละคร" page
    "hud_bot_icon": TemplateSpec(0.7, (1060, 55, 1180, 100), "white"),  # HUD "บอท" label (not the cloud one, which sits far left)
    "skill_train_button": TemplateSpec(0.8, (1150, 760, 1480, 890), "none"),
    "equip_offer_button": TemplateSpec(0.8, (1000, 600, 1450, 800), "none"),
    "equip_offer_close": TemplateSpec(0.8, (1300, 350, 1450, 480), "white"),
    # D58: class name on the "ตัวละคร" page ("คลาส" row), one per class; plain grey match inside the row
    **{f"class_{c}": TemplateSpec(0.95, (1270, 177, 1450, 223), "none") for c in ("sword", "ninja", "spear", "harp", "saber", "healer", "archer")},
    # D28: thresholds from the real-frame gap, see docs/decisions.md D28
    "boss_challenge_row_dim": TemplateSpec(0.45, (1100, 560, 1500, 730), "white_dim"),
    "chapter_title_label": TemplateSpec(0.6, (500, 90, 1100, 160), "white"),
    # D36 (one real frame each, thresholds from the gap over every frame in tests/frames):
    # the chapter card drawn over the live field (word "บทที่" only; hit 1.00 vs <= 0.34) and the
    # skip button on a gold background where the yellow mask is polluted: white text core of
    # "ข้าม" (hits 1.00 on all 6 frames showing it vs <= 0.31; the in-fight "ออก" button <= 0.29)
    "chapter_title_word": TemplateSpec(0.6, (550, 310, 1050, 400), "white"),
    "cutscene_skip_b": TemplateSpec(0.7, (1400, 0, 1600, 120), "white"),
    "skin_reward_title": TemplateSpec(0.6, (850, 200, 1450, 290), "white"),
    "skin_reward_button": TemplateSpec(0.6, (600, 740, 1000, 880), "white"),
    # D29: close-X of promo/event windows (the only thing the bot may tap there) and the money
    # cues (US$ price / "ซื้อ") that only make it keep a picture. Thresholds: see D29.
    "promo_close_big": TemplateSpec(0.78, (1420, 50, 1580, 190), "none"),
    "promo_close_dialog": TemplateSpec(0.85, (1050, 60, 1560, 320), "none"),
    "promo_close_cloud": TemplateSpec(0.7, (1190, 120, 1360, 270), "white"),
    "promo_price_usd": TemplateSpec(0.7, (600, 700, 1200, 860), "none"),
    "promo_buy_button": TemplateSpec(0.75, (600, 560, 1000, 720), "none"),
    # D30: disconnect dialog. Title: hits 1.00 vs <= 0.27 elsewhere; "ยืนยัน" glyphs only (the
    # "(N)" countdown is not in the template): hits >= 0.998 vs 0.83 (s3, only looked up once the
    # title matched); "(-406)" maintenance strip: 1.00 vs <= 0.36. See tests/test_disconnect.py.
    "disconnect_title": TemplateSpec(0.8, (560, 225, 1040, 285), "white"),
    "disconnect_confirm": TemplateSpec(0.9, (840, 585, 1060, 655), "white"),
    "disconnect_maint_406": TemplateSpec(0.7, (560, 325, 1040, 370), "white_dim"),
    # D32: reward dialogs ("ยินดีด้วยได้รับ"): the glyphs of the dialog's own button ("ปิด" /
    # "ยืนยัน") and the offline-reward window (label + "รับ"). Glyph masks only, no numbers, no
    # button frame; thresholds from the real-frame gap, see tests/test_reward.py. The claim
    # button's roi stays left of x=950 (the paid "ไปเปิดใช้ >>" link is at ~1140).
    "reward_btn_close": TemplateSpec(0.8, (700, 540, 880, 700), "white"),
    "reward_btn_confirm": TemplateSpec(0.8, (700, 540, 880, 700), "white"),
    "offline_reward_label": TemplateSpec(0.8, (430, 240, 1180, 320), "white"),
    # green check on a claimable quest-panel row (D50): self 0.93-1.00
    # D55 category row text: 0.96+ on the 8 frames showing the row, <= 0.47 elsewhere
    # D56 enhance / gem pages: each cue 1.0 on its own frames, <= 0.61 on every other frame
    "gem_title": TemplateSpec(0.85, (60, 0, 300, 90), "none"),
    "gem_picker_filter": TemplateSpec(0.85, (780, 225, 1360, 320), "none"),
    "gem_plus_box": TemplateSpec(0.85, (940, 670, 1070, 800), "none"),
    "gem_fuse_button": TemplateSpec(0.85, (950, 790, 1200, 900), "none"),
    # "new effect" popup (glow pulses: 1.0 on the one frame, <= 0.48 elsewhere)
    "enh_effect_title": TemplateSpec(0.7, (450, 60, 1150, 200), "none"),
    "enh_effect_confirm": TemplateSpec(0.85, (600, 760, 1000, 880), "none"),
    "enh_title": TemplateSpec(0.85, (60, 0, 300, 90), "none"),
    # the "ตีบวก" button sits at x~1070 (older layout) or x~1228 (2026-12-10 patch added "ตีบวกออโต้" and
    # pushed it right): the region covers both, the template itself is unchanged (0.99 on the new page)
    "enh_button": TemplateSpec(0.85, (950, 790, 1400, 900), "none"),
    "enh_maxed": TemplateSpec(0.85, (950, 750, 1200, 850), "none"),
    "qcat_socket_gem": TemplateSpec(0.85, (0, 180, 380, 480), "none"),
    # D57 promotion requirement rows of the reputation page (looked up only there: the same "ไป"
    # button exists on other pages, e.g. the market at 0.96)
    "rep_goto_gem_row": TemplateSpec(0.85, (1050, 330, 1430, 520), "none"),
    # the condition text scrolls (marquee): the phrase "เลเวลหรือ" is in every state of it (0.76 vs <= 0.65)
    "rep_goto_farm_row2": TemplateSpec(0.72, (1050, 330, 1430, 520), "none"),
    "rep_goto_farm_row": TemplateSpec(0.85, (1050, 330, 1430, 520), "none"),
    "rep_goto_button": TemplateSpec(0.93, (1420, 330, 1570, 520), "none"),
    # "ตีบวกอุปกรณ์" of the condition row "ตีบวกอุปกรณ์ N ครั้ง" (rank III, box41 2026-12-10); the count is not in the template
    # "เสร็จสิ้นศึกจอมยุทธ์" of the condition row "เสร็จสิ้นศึกจอมยุทธ์ N ครั้ง" (rank III, box41 2026-12-10; the grey bar)
    "rep_goto_arena_row": TemplateSpec(0.85, (1050, 330, 1430, 520), "none"),
    # "ศึกจอมยุทธ์" page (box41 2026-12-10): header, and the "ท้าทาย" button of the LAST (lowest score) opponent
    "arena_title": TemplateSpec(0.90, (60, 20, 330, 80), "none"),
    # the green "ออก" of the battle result screen (the countdown above it is not in the template); "ลองอีกครั้ง" is never pressed
    "arena_exit_button": TemplateSpec(0.88, (1060, 760, 1340, 860), "none"),
    "arena_challenge_button": TemplateSpec(0.85, (1300, 640, 1580, 760), "none"),
    "rep_goto_enhance_row": TemplateSpec(0.85, (1050, 330, 1430, 520), "none"),
    # the game's own equipment card laid over the reputation page ("ตีบวกเดี๋ยวนี้", box41 2026-12-10): it hides the
    # third condition row, so its button is the way on (leads to the enhance page); 0.70: the game's tutorial ring glows over it (0.795), no other of 180 real frames passes 0.55
    "rep_card_enhance_button": TemplateSpec(0.70, (1100, 690, 1340, 780), "none"),
    "qcat_exp_dungeon": TemplateSpec(0.85, (0, 180, 380, 480), "none"),
    "quest_done_check": TemplateSpec(0.85, (0, 180, 380, 480), "none"),
    # "ปราณ" / "แข็งแกร่ง" flow (D51): self 1.00, others <= 0.73 (strong label 0.88-1.00 on every HUD)
    "bounty_title": TemplateSpec(0.85, (0, 0, 400, 100)),
    "bounty_accept_button": TemplateSpec(0.85, (80, 600, 1520, 720)),
    "bounty_go_button": TemplateSpec(0.85, (80, 600, 1520, 720)),
    "bounty_leave_text": TemplateSpec(0.85, (450, 380, 1150, 460)),
    "bounty_cancel_button": TemplateSpec(0.85, (500, 560, 800, 660)),
    "qi_page_title": TemplateSpec(0.85, (0, 0, 320, 100)),
    # D59 P1: the "เคล็ดลับ" box of "แนะนำจอมเทพ" (over the Qi page) and the other player's plan page
    "qi_guide_dialog_text": TemplateSpec(0.85, (450, 500, 1150, 600), "none"),
    "qi_guide_cancel": TemplateSpec(0.85, (500, 570, 800, 670), "none"),
    "qi_guide_view_tab": TemplateSpec(0.85, (20, 380, 200, 470), "none"),
    "strong_upgrade_row": TemplateSpec(0.85, (800, 440, 1300, 680)),
    "strong_button_label": TemplateSpec(0.85, (1000, 420, 1250, 620)),
    "qi_upgrade_button": TemplateSpec(0.85, (1100, 700, 1580, 880)),
    "offline_claim_button": TemplateSpec(0.8, (650, 680, 950, 780), "white"),
}


def _best(image: np.ndarray, template: np.ndarray, threshold: float,
          offset: tuple[int, int] = (0, 0)) -> Match | None:
    th, tw = template.shape[:2]
    if th > image.shape[0] or tw > image.shape[1]:
        return None
    result = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
    _, best, _, loc = cv2.minMaxLoc(result)
    if not np.isfinite(best) or best < threshold:
        return None
    return Match(offset[0] + loc[0] + tw // 2, offset[1] + loc[1] + th // 2, float(best))


def match_template(frame: np.ndarray, template: np.ndarray,
                   threshold: float = DEFAULT_THRESHOLD) -> Match | None:
    """Best match of `template` in `frame`, or None if below `threshold`."""
    return _best(normalize_frame(frame), template, threshold)


class TemplateLibrary:
    """Loads every `<name>.png` in a directory; look templates up by name."""

    def __init__(self, directory: str | Path, specs: dict[str, TemplateSpec] | None = None):
        self._specs = TEMPLATE_SPECS if specs is None else specs
        self._templates: dict[str, np.ndarray] = {}
        self._lifted: tuple | None = None  # (frame, lifted frame): one lift per frame, not per template
        for p in sorted(Path(directory).glob("*.png")):
            # np.fromfile + imdecode so non-ASCII Windows paths work
            img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError(f"cannot decode template: {p}")
            spec = self._spec(p.stem)
            self._templates[p.stem] = PREPROCESS[spec.pre](img)

    def _spec(self, name: str) -> TemplateSpec:
        spec = self._specs.get(name, TemplateSpec())
        if spec.pre not in PREPROCESS:
            raise ValueError(f"unknown preprocess {spec.pre!r} for template {name!r} "
                             f"(have {sorted(PREPROCESS)})")
        return spec

    def _lift(self, frame: np.ndarray) -> np.ndarray:
        """`lift_dim` of the frame, computed once per frame object (a detect() looks up ~100
        templates on the same ndarray; the reference kept here also rules out a recycled id)."""
        cached = self._lifted
        if cached is not None and cached[0] is frame:
            return cached[1]
        lifted = lift_dim(normalize_frame(frame))
        self._lifted = (frame, lifted)
        return lifted

    @property
    def names(self) -> list[str]:
        return sorted(self._templates)

    def find(self, frame: np.ndarray, name: str,
             threshold: float | None = None) -> Match | None:
        try:
            template = self._templates[name]
        except KeyError:
            raise KeyError(f"unknown template: {name!r} (have {self.names})") from None
        spec = self._spec(name)
        limit = spec.threshold if threshold is None else threshold
        if spec.pre in WHITE_MASKS:
            frame = self._lift(frame)
        frame = normalize_frame(frame)
        x0 = y0 = 0
        if spec.roi is not None:
            h, w = frame.shape[:2]
            x0, y0 = max(0, spec.roi[0]), max(0, spec.roi[1])
            x1, y1 = min(w, spec.roi[2]), min(h, spec.roi[3])
            frame = frame[y0:y1, x0:x1]
        return _best(PREPROCESS[spec.pre](frame), template, limit, (x0, y0))
