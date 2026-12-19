# -*- coding: utf-8 -*-
# Pure-python PNG: white bg, red square, blue circle, blocky text "VISION TEST 42"
import os, struct, zlib

FONT = {
 'V': ["10001","10001","10001","10001","10001","01010","00100"],
 'I': ["11111","00100","00100","00100","00100","00100","11111"],
 'S': ["01111","10000","10000","01110","00001","00001","11110"],
 'O': ["01110","10001","10001","10001","10001","10001","01110"],
 'N': ["10001","11001","10101","10011","10001","10001","10001"],
 'T': ["11111","00100","00100","00100","00100","00100","00100"],
 'E': ["11111","10000","10000","11110","10000","10000","11111"],
 '4': ["00010","00110","01010","10010","11111","00010","00010"],
 '2': ["01110","10001","00001","00010","00100","01000","11111"],
 ' ': ["00000"]*7,
}

W, H = 640, 400
px = [[(255,255,255)]*W for _ in range(H)]
# red square
for y in range(120, 321):
    for x in range(40, 261):
        px[y][x] = (220, 30, 30)
# blue circle
cx, cy, r = 450, 230, 120
for y in range(cy-r, cy+r+1):
    for x in range(cx-r, cx+r+1):
        if (x-cx)**2 + (y-cy)**2 <= r*r:
            px[y][x] = (30, 60, 220)
# text (5x7 font, scale 6)
text = "VISION TEST 42"
scale = 6
x0 = 30; y0 = 30
for ci, ch in enumerate(text):
    glyph = FONT.get(ch, FONT[' '])
    for gy, row in enumerate(glyph):
        for gx, bit in enumerate(row):
            if bit == '1':
                for sy in range(scale):
                    for sx in range(scale):
                        yy = y0 + gy*scale + sy; xx = x0 + ci*6*scale + gx*scale + sx
                        if 0 <= yy < H and 0 <= xx < W:
                            px[yy][xx] = (0, 0, 0)

raw = bytearray()
for y in range(H):
    raw.append(0)
    for x in range(W):
        raw.extend(px[y][x])

def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)

png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
home = os.environ.get("HOME", "/data/data/com.termux/files/home")
os.makedirs(home + "/.hermes/images", exist_ok=True)
out = home + "/.hermes/images/vision-test.png"
with open(out, "wb") as f:
    f.write(png)
print("saved", out, len(png))
