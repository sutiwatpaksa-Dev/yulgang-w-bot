import cv2
import numpy as np
import pytest

from bot.vision.templates import TemplateLibrary, TemplateSpec


def text_patch():
    """White 'text' strokes on a dark plate, 120x30."""
    p = np.full((30, 120, 3), (20, 20, 20), np.uint8)
    cv2.rectangle(p, (6, 6), (40, 24), (255, 255, 255), -1)
    cv2.rectangle(p, (55, 6), (62, 24), (255, 255, 255), -1)
    cv2.rectangle(p, (80, 10), (110, 14), (255, 255, 255), -1)
    return p


def frame_with(bg, patch, x, y):
    f = np.empty((900, 1600, 3), np.uint8)
    f[:] = bg
    h, w = patch.shape[:2]
    # draw only the white strokes (a changing background shows through the "plate")
    mask = (patch.min(axis=2) > 200)
    region = f[y:y + h, x:x + w]
    region[mask] = (255, 255, 255)
    return f


def make_lib(tmp_path, spec):
    cv2.imencode(".png", text_patch())[1].tofile(str(tmp_path / "txt.png"))
    return TemplateLibrary(tmp_path, specs={"txt": spec})


def test_white_mask_matches_over_different_backgrounds(tmp_path):
    lib = make_lib(tmp_path, TemplateSpec(threshold=0.8, roi=(100, 100, 700, 400), pre="white"))
    for bg in [(40, 50, 40), (110, 90, 60), (70, 70, 120)]:
        m = lib.find(frame_with(bg, text_patch(), 300, 200), "txt")
        assert m is not None, bg
        assert (m.x, m.y) == (360, 215)  # full-frame coordinates, not ROI-relative


def test_roi_excludes_matches_outside_the_region(tmp_path):
    lib = make_lib(tmp_path, TemplateSpec(threshold=0.8, roi=(100, 100, 700, 400), pre="white"))
    assert lib.find(frame_with((40, 50, 40), text_patch(), 1000, 600), "txt") is None


def test_roi_larger_than_frame_is_clipped(tmp_path):
    lib = make_lib(tmp_path, TemplateSpec(threshold=0.8, roi=(0, 0, 5000, 5000), pre="white"))
    assert lib.find(frame_with((40, 50, 40), text_patch(), 300, 200), "txt") is not None


def test_unknown_preprocess_name_is_rejected_at_load(tmp_path):
    with pytest.raises(ValueError, match="preprocess"):
        make_lib(tmp_path, TemplateSpec(pre="sepia"))


def test_default_spec_keeps_old_behaviour(tmp_path):
    lib = make_lib(tmp_path, TemplateSpec())
    f = np.zeros((900, 1600, 3), np.uint8)
    f[200:230, 300:420] = text_patch()
    m = lib.find(f, "txt")
    assert m is not None and (m.x, m.y) == (360, 215)
