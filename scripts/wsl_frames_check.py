"""Dev check: print the detected state (and key matches) for chosen saved frames, plus the live
emulator frame. Run from WSL:  PYTHONPATH=. python scripts/wsl_frames_check.py <config> <frame...>"""
import sys
from pathlib import Path

import cv2
import numpy as np

from bot.config import load_config
from bot.driver.adb import AdbDriver
from bot.states.detector import Detector
from bot.vision.templates import TemplateLibrary

cfg = load_config(sys.argv[1])
det = Detector(TemplateLibrary("assets/templates"), cfg.package)
for name in sys.argv[2:]:
    img = cv2.imdecode(np.fromfile(str(Path("tests/frames") / f"{name}.png"), np.uint8),
                       cv2.IMREAD_COLOR)
    s = det.detect(img, cfg.package)
    print(f"{name:18s} -> {s.state.name:14s} matches={sorted(s.matches)}")
live = AdbDriver(cfg).screencap()
s = det.detect(live, cfg.package)
print(f"{'LIVE':18s} -> {s.state.name:14s} matches={sorted(s.matches)}")
