"""Crop a guide-bubble text from a real frame into assets/templates/<name>.png.
Usage (repo root): python tools/make_guide_text_template.py SRC.png NAME X0 Y0 X1 Y1"""
import sys

import cv2
import numpy as np

src, name, x0, y0, x1, y1 = sys.argv[1], sys.argv[2], *map(int, sys.argv[3:7])
img = cv2.imdecode(np.fromfile(src, np.uint8), cv2.IMREAD_COLOR)
crop = img[y0:y1, x0:x1]
out = f"assets/templates/{name}.png"
cv2.imencode(".png", crop)[1].tofile(out)
print(out, crop.shape)
