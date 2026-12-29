"""Side-by-side crop for local inspection (writes to out/, which is git-ignored):
python scripts/view.py <name> <x0> <y0> <size> [fused|imgonly] [out.png]"""
import sys
import numpy as np
from PIL import Image
from avt import classify as C

name = sys.argv[1]
x0, y0, sz = int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
which = sys.argv[5] if len(sys.argv) > 5 else "fused"
ph = np.array(Image.open(f"out/{name}_photo_1m.jpg"))[y0:y0 + sz, x0:x0 + sz]
idx = np.load(f"data/{name}.{which}.npy")[y0:y0 + sz, x0:x0 + sz]
pal = np.array([c for _, c in C.MATERIALS], np.uint8)
mat = pal[idx]
k = max(1, 700 // sz)
im = np.concatenate([ph, mat], 1)
Image.fromarray(im).resize((im.shape[1] * k, im.shape[0] * k), Image.NEAREST).save(sys.argv[6] if len(sys.argv) > 6 else "out/view.png")
