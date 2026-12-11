"""Checks the committed templates / bar calibration against real game frames.

Full-screen frames are NOT in git (they may contain player data). Put them in
tests/frames/<name>.png locally; without that folder these tests are skipped.
Labels below were assigned by eye while capturing (LDPlayer 9, 1600x900, 2026-11-30).
"""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.vision.bars import read_bar
from bot.vision.templates import TemplateLibrary

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ROOT / "tests" / "frames"
TEMPLATES = ROOT / "assets" / "templates"

pytestmark = pytest.mark.skipif(not FRAMES.is_dir(), reason="tests/frames not present locally")

# template -> (frames where it must be found, frames where it must NOT be found)
# frames that are neither listed are not checked (overlays/tints make them ambiguous)
TRUTH = {
    "revive_title": (
        {"dead1", "r5", "m2"},
        {"r2", "r3", "r4", "r6", "s3", "s4", "s5", "s6", "g3", "d1", "m1", "now", "now2"}),
    "announcement_title": (
        {"r2"},
        {"r3", "r4", "r5", "r6", "s3", "s4", "s5", "s6", "g3", "d1", "m1", "dead1", "now"}),
    "login_icons": (
        {"r2", "r3"},
        {"r4", "r5", "r6", "s3", "s4", "s5", "s6", "g3", "d1", "m1", "dead1", "now", "now2"}),
    "char_select_header": (
        {"r4"},
        {"r2", "r3", "r5", "r6", "s3", "s4", "s5", "s6", "g3", "d1", "m1", "dead1", "now"}),
    "quick_use_title": (
        {"r5", "r6", "s3", "s4", "s5", "s6", "d1"},
        {"r2", "r3", "r4", "g3", "dead1", "now", "now2"}),
    # D60 P2: the HUD "บอท" label (level mode opens the page from it); gap 0.81 vs <=0.49
    "hud_bot_icon": (
        {"boss_guide1", "squirrel_quest1", "th_quest_gem_row1", "th_quest_tracked_row_bounty1",
         "th_stall_icon1", "th_stall_quest1", "th_strong_btn1", "th_strong_popup1",
         "th_hud_bot_icon1", "th_hud_bot_icon_fight1", "th_hud_bot_icon_fight2"}, None),
    "skin_page_title": ({"th_skin_page1", "th_skin_page2"}, None),
    "map_globe": (
        {"m1", "g1", "w2"},
        {"r2", "r3", "r4", "r5", "r6", "s5", "s6", "g3", "d1", "dead1", "now", "now2"}),
    # drawn over a changing 3D scene -> matched on a colour mask (see TEMPLATE_SPECS)
    "cutscene_skip": (
        {"now", "now2", "pz1", "cut2"},
        {"r2", "r3", "r4", "r5", "r6", "s3", "s4", "s5", "s6", "g1", "g3", "m1", "w2", "d1",
         "dead1", "white", "auto1", "flat2"}),
    # D36 variants, one real frame each (see tests/test_newacct_screens.py for the score gaps)
    "cutscene_skip_b": (
        {"newacct_cutscene_elder1", "q1", "q4", "pz1", "now", "now2"}, None),
    "chapter_title_word": ({"newacct_chapter1_field1"}, None),
    "auto_mode_title": (
        {"auto1"},
        {"r2", "r3", "r4", "r5", "r6", "s3", "s4", "s5", "s6", "g1", "g3", "m1", "m2", "w2",
         "d1", "dead1", "white", "flat2", "now", "now2", "pz1", "cut2"}),
    # one-off screens: found only in their own frame, absent from every other local frame
    "quest_follow_button": ({"q0"}, None),
    "boss_challenge_row": ({"q2"}, None),
    "faction_choice": ({"mk1", "th_faction1", "th_faction_confirm1"}, None),
    "faction_fate_button": ({"mk1", "th_faction1", "th_faction_confirm1"}, None),
    "use_more_title": ({"th_usemore_dialog1"}, None),
    "reputation_title": ({"th_reputation1", "th_reputation_promote_blocked1", "th_reputation_farm_row1", "th_reputation_farm_row2"}, None),
    "rep_ready_button": ({"th_reputation1", "th_reputation_farm_row1"}, None),
    "rep_claim_button": ({"th_reputation1", "th_rankup_done1", "th_reputation_farm_row1"}, None),
    "rep_promote_button": ({"th_reputation1", "th_rankup_done1", "th_reputation_promote_blocked1", "th_reputation_farm_row1", "th_reputation_farm_row2"}, None),
    "mount_animal_rooster": ({"mount1", "th_usemore_mount1", "th_usemore_dialog1"}, None),
    "faction_confirm_button": ({"th_enhance_effect1", "th_qi_guide_dialog1", "th_qi_guide_dialog2", "th_qi_guide_dialog_r1", "th_qi_guide_dialog_r3", "th_char_name1", "th_bounty_leave_dialog1", "th_stall_needs_card1", "th_stall_needs_card2", "th_faction_confirm1", "th_usemore_dialog1", "s3", "newacct_name_dialog1", "reward_result2", "dungeon_result_pet1"}, None),
    "mount_choice_button": ({"mount1", "th_usemore_mount1", "th_usemore_dialog1"}, None),
    # English UI (box phones start in English): one real frame from LD fresh3, 2026-12-04
    "announcement_title_en": ({"en_notice1"}, None),
    "char_select_header_en": ({"en_charselect1", "en_charselect_cap1"}, None),
    "char_create_header_en": ({"en_charcreate1"}, None),
    "char_customize_header_en": ({"en_customize1", "en_namedlg1"}, None),  # the name dialog sits over it
    "char_name_title_en": ({"en_namedlg1"}, None),
    # the same orange "Confirm" art is also on the language-change dialog (same spot)
    "char_name_confirm_en": ({"en_namedlg1", "en_lang_confirm1"}, None),
    "char_next_button_en": ({"en_charcreate1", "en_customize1", "en_namedlg1"}, None),  # dimmed under the dialog
    # promo_ad1: a shop ad with the same kind of red X (the bot must close it, never tap Go)
    "event_popup_close": ({"event1", "quicklevel1", "promo_ad1", "th_levelgate_rows1"}, None),
    "tap_to_continue_text": ({"tap1"}, None),
    "tap_close_blank_text": ({"th_rankup_done1"}, None),
    "jigsaw_instruction": ({"jigsaw1"}, None),
    "quit_confirm_text": ({"quit1"}, None),
    # body text of the "กำลังโหลดทรัพยากร" load-error dialog (best non-hit 0.346, in event1)
    "load_fail_text": ({"loadfail1"}, None),
    # text of the pink guide bubble "แตะวิชายุทธ์" (white-text mask)
    "guide_skills_text": ({"s3", "skill0", "guide2", "quit1"}, None),
    # "เรามาเรียนรู้วิชาตัวเบากันเถอะ" (self 1.00, other fresh2 captures 0.73+, any other frame <= 0.22)
    "guide_more_text": ({"newacct_lv5_frogs1"}, None),
    "skills_page_title": ({"th_qi_guide_view1", "th_qi_guide_view2", "th_skills_class_row1", "newacct_skills_page2", "th_skills_both_dots1", "newacct_support_guide1",
                           "newacct_skills_page3"}, None),
    # the game's "บอท" page (level farming); its X also matches the promo-window X (state decides)
    # the offline-reward window carries the very same "บอท ?" title; OFFLINE_REWARD is listed
    # first in the detector's PRIORITY so it wins there (tests/test_reward.py)
    "bot_page_title": ({"levelfarm_botpage1", "offline_reward1"}, None),
    "skill_train_button": ({"newacct_skills_page2", "th_skills_both_dots1", "newacct_support_guide1",
                            "newacct_skills_page3"}, None),
    "guide_equip_text": ({"th_guide_equip1"}, None),
    "guide_support_text": ({"newacct_support_guide1", "th_skills_both_dots1", "newacct_skills_page2"}, None),
    # EXP-dungeon level gate (D24); each found only in its own frame(s), absent from all others
    # the pet / reward result dialogs (D32) carry the same "ยินดีด้วยได้รับ" title (0.87)
    "dungeon_result_title": ({"dungeon_result1", "dungeon_result_pet1", "reward_result2"}, None),
    "dungeon_page_title": ({"dungeon_page1"}, None),
    "dungeon_timer_label": ({"indungeon1", "indungeon2", "indungeon3", "indungeon4",
                             "dungeon_equip_variant1"}, None),
    "event_go_button": ({"quicklevel1", "event1", "th_levelgate_rows1"}, None),
    # character-select's arrow differs (0.67), no clash; the market pages share the back arrow
    "menu_back_arrow": ({"menu1", "th_char_create1", "th_char_customize1", "th_char_name1", "th_reputation_farm_row2", "th_enhance_effect1", "th_reputation_farm_row1", "th_enhance_list_top1", "th_enhance_list_scrolled1", "th_reputation_farm_row1", "th_enhance_list_top1", "th_enhance_list_scrolled1", "th_reputation_promote_blocked1", "th_gem_after1", "th_gem_page_empty1", "th_gem_picker1", "th_gem_selected1", "th_gem_slot2_done1", "th_gem_slot2_ready1", "th_enhance_after1", "th_enhance_maxed1", "th_enhance_page1", "th_boss_def191_391", "th_market_buy2", "th_market_sell2", "th_stall_needs_card1", "th_stall_needs_card2", "th_boss_def32_50", "th_char_page1", "th_char_page_harp", "th_char_page_archer", "th_char_page_ninja", "th_char_page_saber", "th_char_page_spear", "th_char_page_sword", "th_qi_guide_dialog1", "th_mail_page1", "th_qi_page1", "th_qi_page2", "th_qi_guide_dialog2", "th_qi_guide_dialog_r1", "th_qi_guide_dialog_r3", "th_qi_guide_view1", "th_qi_guide_view2", "th_qi_page_healer1", "th_skills_class_row1", "th_skills_both_dots1", "th_reputation1", "jigsaw1", "boss_page1", "market_buy1", "market_sell1",
                         "market_sell_form1", "market_sell_form2", "market_stall1",
                         "market_listed1",
                         # character-creation screens share the same back arrow
                         "newacct_char_create1", "newacct_archer_female1",
                         "en_charcreate1", "en_customize1", "en_namedlg1",
                         "newacct_customize1", "newacct_name_dialog1", "newacct_support_guide1",
                         "newacct_skills_page2", "newacct_skills_page3",
                         "boss_page_def32_51"}, None),
    # same art as the login background, so it is also present in the login frame
    "loading_gate_art": ({"load1", "r3", "fresh_login1", "en_loading1"}, None),
    "gem_title": ({"th_gem_after1", "th_gem_page_empty1", "th_gem_picker1", "th_gem_selected1", "th_gem_slot2_done1", "th_gem_slot2_ready1"}, None),
    "gem_picker_filter": ({"th_gem_picker1"}, None),
    "gem_plus_box": ({"th_gem_page_empty1", "th_gem_picker1"}, None),
    "gem_fuse_button": ({"th_gem_after1", "th_gem_page_empty1", "th_gem_picker1", "th_gem_selected1", "th_gem_slot2_done1", "th_gem_slot2_ready1"}, None),
    "enh_title": ({"th_enhance_after1", "th_enhance_maxed1", "th_enhance_page1", "th_enhance_list_top1", "th_enhance_list_scrolled1", "th_enhance_effect1"}, None),
    "enh_button": ({"th_enhance_page1", "th_enhance_after1", "th_enhance_list_top1", "th_enhance_list_scrolled1", "th_enhance_effect1"}, None),
    "enh_maxed": ({"th_enhance_maxed1"}, None),
    "qcat_socket_gem": ({"th_quest_gem_row1", "th_stall_icon1"}, None),
    "rep_goto_gem_row": ({"th_reputation_promote_blocked1"}, None),
    "rep_goto_farm_row": ({"th_reputation_farm_row1"}, None),
    "rep_goto_farm_row": ({"th_reputation_farm_row1"}, None),
    "enh_effect_title": ({"th_enhance_effect1"}, None),
    "enh_effect_confirm": ({"th_enhance_effect1"}, None),
    "rep_goto_farm_row2": ({"th_reputation_farm_row1", "th_reputation_farm_row2"}, None),
    "qcat_exp_dungeon": ({"auto_idle1", "boss_guide1", "field_lv20", "levelgate1", "squirrel_quest1", "th_quest_checks1", "th_strong_btn1", "th_strong_popup1"}, None),
    "loading_bar_cap": ({"load1", "en_loading1", "th_loading_splash1"}, None),
    # dropdown caret of the "bonus" box, top-left: opaque UI, present whenever the plain HUD shows
    "hud_caret": (
        {"r6", "s3", "s4", "s5", "s6", "g3", "d1"},
        {"r2", "r3", "r4", "now", "now2"}),
}

# frame -> (hp fraction, mp fraction)  from the HUD numbers shown in the frame
BARS = {
    "r6": (173 / 173, 128 / 128),
    "s5": (169 / 173, 120 / 120),
    "s6": (160 / 173, 120 / 120),
    "g3": (184 / 197, 144 / 144),
    "m1": (43 / 173, None),
    "g1": (197 / 197, None),
}


@pytest.fixture(scope="module")
def library():
    return TemplateLibrary(TEMPLATES)


@pytest.fixture(scope="module")
def frames():
    out = {}
    for p in FRAMES.glob("*.png"):
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        if img is not None:
            out[p.stem] = img
    return out


def _all_frames():
    return {p.stem for p in FRAMES.glob("*.png")} if FRAMES.is_dir() else set()


def _cases(index):
    for template, truth in TRUTH.items():
        names = truth[index]
        if names is None:  # "every other frame"
            names = _all_frames() - truth[0]
        for frame in sorted(names):
            yield pytest.param(template, frame, id=f"{template}-{frame}")


@pytest.mark.parametrize("template,frame", list(_cases(0)))
def test_template_found_where_expected(library, frames, template, frame):
    if frame not in frames:
        pytest.skip(f"frame {frame} missing")
    assert library.find(frames[frame], template) is not None


@pytest.mark.parametrize("template,frame", list(_cases(1)))
def test_template_not_found_where_absent(library, frames, template, frame):
    if frame not in frames:
        pytest.skip(f"frame {frame} missing")
    m = library.find(frames[frame], template)
    assert m is None, f"false positive score={m.score:.3f} at ({m.x},{m.y})"


@pytest.mark.parametrize("frame", sorted(BARS))
def test_hp_bar_matches_hud_numbers(frames, frame):
    if frame not in frames:
        pytest.skip(f"frame {frame} missing")
    assert read_bar(frames[frame], "hp") == pytest.approx(BARS[frame][0], abs=0.03)


@pytest.mark.parametrize("frame", [f for f, v in BARS.items() if v[1] is not None])
def test_mp_bar_matches_hud_numbers(frames, frame):
    if frame not in frames:
        pytest.skip(f"frame {frame} missing")
    assert read_bar(frames[frame], "mp") == pytest.approx(BARS[frame][1], abs=0.03)
