"""Read-only smoke test of the full stack from WSL: screencap -> detect -> print the state."""
import sys
import time

from bot.config import load_config
from bot.driver.adb import AdbDriver
from bot.states.detector import Detector
from bot.vision.templates import TemplateLibrary

cfg = load_config(sys.argv[1] if len(sys.argv) > 1 else "config/bot.wsl.local.yaml")
d = AdbDriver(cfg)
det = Detector(TemplateLibrary("assets/templates"), cfg.package)
t = time.time()
frame = d.screencap()
snap = det.detect(frame, d.current_app())
print("screen", d.screen_size(), "frame", frame.shape, "state", snap.state.name,
      "app", snap.app, "took %.1fs" % (time.time() - t))
