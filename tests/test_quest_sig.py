"""P2 of the progress watch: the quest panel's text changed (docs/progress-watch-design.md).

A coarse signature of the panel's white text (the yellow tracked-row border is ignored); two
signatures differ when enough cells changed. No real run data yet for the threshold -> the cell
count is a config value (progress_quest_cells)."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from bot.brain import StepResult
from bot.config import BotConfig, ConfigError, load_config
from bot.notify import EventDeriver
from bot.states.types import Snapshot, State
from bot.vision.quest_sig import changed_cells, quest_signature

ROOT = Path(__file__).resolve().parent.parent


def frame(texts=(), border=False, bg=40):
    f = np.full((900, 1600, 3), bg, np.uint8)
    for x, y, w, h in texts:  # white text blocks on the quest panel
        f[y:y + h, x:x + w] = (255, 255, 255)
    if border:  # the tracked row's yellow double border (BGR)
        f[230:233, 70:350] = (40, 220, 250)
        f[300:303, 70:350] = (40, 220, 250)
    return f


A = ((90, 200, 120, 14), (90, 240, 160, 14), (90, 330, 100, 14))


def test_same_frame_has_no_changed_cells():
    s = quest_signature(frame(A))
    assert changed_cells(s, quest_signature(frame(A))) == 0


def test_a_moved_or_new_line_of_text_changes_cells():
    s1 = quest_signature(frame(A))
    s2 = quest_signature(frame(A + ((90, 400, 150, 14),)))
    assert changed_cells(s1, s2) >= 3


def test_the_yellow_border_blinking_is_not_a_change():
    assert changed_cells(quest_signature(frame(A, border=False)),
                         quest_signature(frame(A, border=True))) == 0


def test_dim_frames_have_no_signature():
    assert quest_signature(frame(A, bg=4)) is not None  # dark background is fine ...
    dim = (frame(A) * 0.05).astype(np.uint8)  # ... but a dimmed picture has no white text
    assert changed_cells(quest_signature(frame(A)), quest_signature(dim)) > 0


def test_small_or_bad_frames_give_none():
    assert quest_signature(np.zeros((100, 100, 3), np.uint8)) is None
    assert quest_signature(None) is None


def test_other_sizes_are_normalised():
    big = frame(A)
    small = cv2.resize(big, (800, 450), interpolation=cv2.INTER_AREA)
    assert changed_cells(quest_signature(big), quest_signature(small)) <= 2


def test_changed_cells_of_unequal_or_missing_signatures_is_zero():
    s = quest_signature(frame(A))
    assert changed_cells(None, s) == 0 and changed_cells(s, None) == 0 and changed_cells(s, s[:10]) == 0


@pytest.mark.parametrize("name", ["en_hud1", "th_enhance_done_hud1", "th_hud_bot_icon1"])
def test_real_hud_frames_have_a_signature_and_are_stable(name):
    f = ROOT / "tests" / "frames" / f"{name}.png"
    if not f.is_file():
        pytest.skip("real frame not present locally")
    img = cv2.imdecode(np.fromfile(str(f), np.uint8), 1)
    s = quest_signature(img)
    assert s is not None and changed_cells(s, quest_signature(img.copy())) == 0


# ---- as a progress signal in the deriver ----------------------------------------------------------

class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def cfg(**kw):
    for k in ("notify_no_progress_s", "notify_state_stuck_s", "notify_stall_s"):
        kw.setdefault(k, 0)
    return BotConfig(ldplayer_path=r"D:\LD", mode="quest", **kw)


def step(state, sig):
    return StepResult(Snapshot(state, quest_sig=sig), [], None)


def test_default_cells_is_three():
    assert cfg().progress_quest_cells == 3


def test_a_changing_quest_panel_keeps_the_watch_quiet():
    clock, d = Clock(), EventDeriver(cfg(), Clock())
    d = EventDeriver(cfg(), clock)
    s1, s2 = quest_signature(frame(A)), quest_signature(frame(A + ((90, 400, 150, 14),)))
    kinds = []
    for t in range(0, 1200, 10):  # the panel flips between two texts every 10 s: no alert
        clock.t = t
        kinds += [e.kind for e in d.observe(step(State.FARMING, s1 if (t // 10) % 2 else s2))]
    assert "no_signal" not in kinds


def test_a_frozen_quest_panel_alerts():
    clock = Clock()
    d = EventDeriver(cfg(), clock)
    s = quest_signature(frame(A))
    kinds = []
    for t in range(0, 700, 10):
        clock.t = t
        kinds += [e.kind for e in d.observe(step(State.FARMING, s))]
    assert kinds.count("no_signal") == 1


def test_a_missing_signature_neither_signals_nor_breaks():
    clock = Clock()
    d = EventDeriver(cfg(), clock)
    kinds = []
    for t in range(0, 700, 10):
        clock.t = t
        kinds += [e.kind for e in d.observe(step(State.AUTO_MODE, None))]
    assert kinds.count("no_signal") == 1


def test_cells_threshold_is_respected():
    clock = Clock()
    d = EventDeriver(cfg(progress_quest_cells=10_000), clock)  # nothing can change that much
    s1, s2 = quest_signature(frame(A)), quest_signature(frame(A + ((90, 400, 150, 14),)))
    kinds = []
    for t in range(0, 700, 10):
        clock.t = t
        kinds += [e.kind for e in d.observe(step(State.FARMING, s1 if (t // 10) % 2 else s2))]
    assert kinds.count("no_signal") == 1


@pytest.mark.parametrize("bad", ["0", "-1", "'x'"])
def test_config_rejects_bad_cells(tmp_path, bad):
    p = tmp_path / "bot.yaml"
    p.write_text(f"ldplayer_path: 'D:\\LD'\nmode: quest\nprogress_quest_cells: {bad}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="progress_quest_cells"):
        load_config(p)
