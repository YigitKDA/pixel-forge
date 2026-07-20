"""
Pixel Forge — görüntü işleme API'si
Vercel Python runtime, bu dosyayı /api altında otomatik algılar (FastAPI/ASGI).
Tüm piksel sanatı filtreleri OpenCV (cv2) ve NumPy ile uygulanır.
"""

import io
import numpy as np
import cv2
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

app = FastAPI()

CANVAS = 512  # sunucu tarafında çalışılan kare tuval boyutu (frontend canvas'ıyla eşleşir)

# ---- sabit paletler (BGR sırası — OpenCV formatı) ----
PALETTES = {
    "lcd-green": np.array([
        [15, 56, 15],
        [48, 98, 48],
        [15, 172, 139],
        [15, 188, 155],
    ], dtype=np.float32),
    "cga": np.array([
        [0, 0, 0],
        [255, 255, 85],
        [255, 85, 255],
        [255, 255, 255],
    ], dtype=np.float32),
}


def load_image_cover_square(data: bytes, size: int = CANVAS) -> np.ndarray:
    """Yüklenen görseli çözer, en-boy oranını koruyarak kare tuvale 'cover' şeklinde sığdırır."""
    arr = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Görsel çözülemedi")
    h, w = img.shape[:2]
    scale = size / min(h, w)
    new_w, new_h = int(round(w * scale)), int(round(h * scale))
    resized = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
    top = (new_h - size) // 2
    left = (new_w - size) // 2
    return resized[top:top + size, left:left + size]


def adjust_brightness_contrast(img: np.ndarray, brightness: int, contrast: int) -> np.ndarray:
    """brightness/contrast: -100..100 aralığından OpenCV alpha/beta değerlerine eşlenir."""
    alpha = 1.0 + (contrast / 100.0)          # kontrast çarpanı
    beta = brightness * 1.27                   # parlaklık ofseti (~ -127..127)
    return cv2.convertScaleAbs(img, alpha=alpha, beta=beta)


def adjust_saturation(img: np.ndarray, saturation: int) -> np.ndarray:
    """saturation: -100..100 -> HSV üzerinde S kanalı çarpanı."""
    if saturation == 0:
        return img
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(np.float32)
    factor = 1.0 + (saturation / 100.0)
    hsv[..., 1] = np.clip(hsv[..., 1] * factor, 0, 255)
    return cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)


def apply_sepia(img: np.ndarray) -> np.ndarray:
    kernel = np.array([
        [0.131, 0.534, 0.272],
        [0.168, 0.686, 0.349],
        [0.189, 0.769, 0.393],
    ])  # BGR sıralı sepya matrisi
    sepia = cv2.transform(img.astype(np.float32), kernel)
    return np.clip(sepia, 0, 255).astype(np.uint8)


def quantize_levels(img: np.ndarray, levels: int) -> np.ndarray:
    """Her kanalı 'levels' basamağa yuvarlar (renk azaltma)."""
    step = 256.0 / levels
    q = np.floor(img.astype(np.float32) / step) * step + step / 2.0
    return np.clip(q, 0, 255).astype(np.uint8)


def nearest_palette(img: np.ndarray, palette: np.ndarray) -> np.ndarray:
    """Her piksel için en yakın palet rengini bulur (öklid mesafesi)."""
    flat = img.reshape(-1, 3).astype(np.float32)
    dists = np.linalg.norm(flat[:, None, :] - palette[None, :, :], axis=2)
    idx = np.argmin(dists, axis=1)
    return palette[idx].reshape(img.shape).astype(np.uint8)


def floyd_steinberg(img: np.ndarray, palette: np.ndarray = None, levels: int = None) -> np.ndarray:
    """Klasik hata-yayılımlı dithering. Küçük (mozaik-öncesi) çözünürlükte çalıştırılır."""
    buf = img.astype(np.float32)
    h, w = buf.shape[:2]

    def to_target(pixel):
        if palette is not None:
            d = np.linalg.norm(palette - pixel, axis=1)
            return palette[np.argmin(d)]
        step = 256.0 / levels
        return np.clip(np.floor(pixel / step) * step + step / 2.0, 0, 255)

    for y in range(h):
        for x in range(w):
            old = buf[y, x].copy()
            new = to_target(old)
            buf[y, x] = new
            err = old - new
            if x + 1 < w:
                buf[y, x + 1] += err * 7 / 16
            if y + 1 < h:
                if x > 0:
                    buf[y + 1, x - 1] += err * 3 / 16
                buf[y + 1, x] += err * 5 / 16
                if x + 1 < w:
                    buf[y + 1, x + 1] += err * 1 / 16

    return np.clip(buf, 0, 255).astype(np.uint8)


def draw_grid(img: np.ndarray, block: int) -> np.ndarray:
    out = img.copy()
    h, w = out.shape[:2]
    color = (0, 0, 0)
    for x in range(0, w, block):
        cv2.line(out, (x, 0), (x, h), color, 1, lineType=cv2.LINE_4)
    for y in range(0, h, block):
        cv2.line(out, (0, y), (w, y), color, 1, lineType=cv2.LINE_4)
    return out


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/pixelate")
async def pixelate(
    image: UploadFile = File(...),
    block_size: int = Form(10),
    palette: str = Form("original"),
    levels: int = Form(6),
    dither: str = Form("false"),
    brightness: int = Form(0),
    contrast: int = Form(0),
    saturation: int = Form(0),
    grid: str = Form("false"),
):
    data = await image.read()
    if not data:
        raise HTTPException(status_code=400, detail="Boş görsel dosyası")
    try:
        img = load_image_cover_square(data, CANVAS)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    img = adjust_brightness_contrast(img, brightness, contrast)
    img = adjust_saturation(img, saturation)

    block_size = max(2, min(96, block_size))
    levels = max(2, min(256, levels))
    small_size = max(1, CANVAS // block_size)

    # mozaik: küçült (ortalama ile) — bloklama etkisi
    small = cv2.resize(img, (small_size, small_size), interpolation=cv2.INTER_AREA)

    do_dither = dither.lower() == "true"

    if palette == "grayscale":
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        small = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        if levels < 16:
            small = floyd_steinberg(small, levels=levels) if do_dither else quantize_levels(small, levels)

    elif palette == "sepia":
        small = apply_sepia(small)

    elif palette == "lcd-green":
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        small = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        pal = PALETTES["lcd-green"]
        small = floyd_steinberg(small, palette=pal) if do_dither else nearest_palette(small, pal)

    elif palette == "cga":
        pal = PALETTES["cga"]
        small = floyd_steinberg(small, palette=pal) if do_dither else nearest_palette(small, pal)

    elif palette == "reduced":
        small = floyd_steinberg(small, levels=levels) if do_dither else quantize_levels(small, levels)

    # "original" -> ek renk işlemi yok

    # geri büyüt: sert kenarlı piksel görünümü
    out = cv2.resize(small, (CANVAS, CANVAS), interpolation=cv2.INTER_NEAREST)

    if grid.lower() == "true":
        out = draw_grid(out, block_size)

    ok, buf = cv2.imencode(".png", out)
    if not ok:
        return Response(status_code=500, content=b"encode error")

    return Response(content=buf.tobytes(), media_type="image/png")
