"""Junta los fotogramas PNG en un WebP animado sin dependencias externas (corre dentro de Blender).

Cada fotograma se compara con lo que ya se ve en pantalla y solo se guarda el rectangulo que cambio,
codificado como WebP con perdida por Blender; despues se empaquetan en el contenedor RIFF animado.

blender -b --factory-startup --python webp_anim.py -- --dir FRAMES --prefix night --n 80 --fps 20
        --out anim.webp --still quieto.webp --still-frame 33 [--quality 82] [--thresh 6]
"""
import argparse
import os
import struct
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
ap = argparse.ArgumentParser()
ap.add_argument("--dir", required=True)
ap.add_argument("--prefix", required=True)
ap.add_argument("--n", type=int, default=80)
ap.add_argument("--fps", type=int, default=20)
ap.add_argument("--out", required=True)
ap.add_argument("--still", required=True)
ap.add_argument("--still-frame", type=int, default=33)
ap.add_argument("--quality", type=int, default=82)
ap.add_argument("--thresh", type=int, default=6)
ap.add_argument("--pad", type=int, default=6)
ap.add_argument("--ext", default="png")
A = ap.parse_args(argv)

TMP = os.path.join(A.dir, "_webp_" + A.prefix)
os.makedirs(TMP, exist_ok=True)


def load(i):
    im = bpy.data.images.load(os.path.join(A.dir, f"{A.prefix}_{i:03d}.{A.ext}"))
    w, h = im.size
    px = np.empty(w * h * 4, dtype=np.float32)
    im.pixels.foreach_get(px)
    bpy.data.images.remove(im)
    return (px.reshape(h, w, 4)[::-1, :, :3] * 255 + 0.5).astype(np.uint8)   # de arriba abajo, RGB


def save_webp(arr, path, quality):
    h, w, _ = arr.shape
    im = bpy.data.images.new("tmp", w, h, alpha=False)
    rgba = np.concatenate([arr, np.full((h, w, 1), 255, np.uint8)], axis=2)[::-1]
    im.pixels.foreach_set((rgba.astype(np.float32) / 255).ravel())
    im.file_format = "WEBP"
    im.save(filepath=path, quality=quality)
    bpy.data.images.remove(im)


def webp_payload(path):
    """Chunks de imagen (ALPH, VP8 , VP8L) de un WebP estatico, con sus cabeceras."""
    data = open(path, "rb").read()
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP", path
    out, pos = b"", 12
    while pos + 8 <= len(data):
        fourcc, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        chunk = data[pos:pos + 8 + size + (size & 1)]
        if fourcc in (b"ALPH", b"VP8 ", b"VP8L"):
            out += chunk
        pos += 8 + size + (size & 1)
    assert out, f"sin datos de imagen en {path}"
    return out


def chunk(fourcc, payload):
    return fourcc + struct.pack("<I", len(payload)) + payload + (b"\0" if len(payload) & 1 else b"")


def u24(v):
    return struct.pack("<I", v)[:3]


frame_ms = round(1000 / A.fps)
canvas = load(0)
H, W, _ = canvas.shape
p0 = os.path.join(TMP, "f000.webp")
save_webp(canvas, p0, A.quality)
frames = [[0, 0, W, H, frame_ms, p0]]
for i in range(1, A.n):
    cur = load(i)
    diff = np.abs(cur.astype(np.int16) - canvas.astype(np.int16)).max(axis=2) > A.thresh
    if not diff.any():
        frames[-1][4] += frame_ms
        continue
    ys, xs = np.nonzero(diff)
    y0, y1 = max(0, ys.min() - A.pad), min(H, ys.max() + 1 + A.pad)
    x0, x1 = max(0, xs.min() - A.pad), min(W, xs.max() + 1 + A.pad)
    x0, y0 = x0 - x0 % 2, y0 - y0 % 2                    # el formato pide desplazamientos pares
    crop = cur[y0:y1, x0:x1]
    path = os.path.join(TMP, f"f{i:03d}.webp")
    save_webp(crop, path, A.quality)
    canvas[y0:y1, x0:x1] = crop
    frames.append([x0, y0, x1 - x0, y1 - y0, frame_ms, path])

body = chunk(b"VP8X", bytes([0x02, 0, 0, 0]) + u24(W - 1) + u24(H - 1))
body += chunk(b"ANIM", bytes([0, 0, 0, 255]) + struct.pack("<H", 0))      # fondo negro, bucle infinito
for x, y, w, h, dur, path in frames:
    hdr = u24(x // 2) + u24(y // 2) + u24(w - 1) + u24(h - 1) + u24(dur) + bytes([0x02])  # sin mezcla
    body += chunk(b"ANMF", hdr + webp_payload(path))
with open(A.out, "wb") as f:
    f.write(b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WEBP" + body)

save_webp(load(A.still_frame), A.still, A.quality)
areas = [w * h / (W * H) for _, _, w, h, _, _ in frames[1:]]
print(f"WEBP {A.out} {os.path.getsize(A.out) // 1024} KB, {len(frames)} fotogramas, "
      f"zona media cambiada {100 * sum(areas) / max(1, len(areas)):.1f}%")
print(f"STILL {A.still} {os.path.getsize(A.still) // 1024} KB")
