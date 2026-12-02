"""One-off: crop the "เรามาเรียนรู้วิชาตัวเบากันเถอะ" bubble text (light-body skill quest, new account)
from a real frame into assets/templates/guide_more_text.png. Run from the repo root."""
import cv2
import numpy as np

SRC = "tests/frames/newacct_lv5_frogs1.png"
OUT = "assets/templates/guide_more_text.png"
X0, Y0, X1, Y1 = 1162, 320, 1418, 352

img = cv2.imdecode(np.fromfile(SRC, np.uint8), cv2.IMREAD_COLOR)
crop = img[Y0:Y1, X0:X1]
cv2.imencode(".png", crop)[1].tofile(OUT)
print(OUT, crop.shape)
