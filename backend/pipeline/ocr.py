import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageSequence

from .errors import ProcessingError

Image.MAX_IMAGE_PIXELS = 100_000_000  # guard against decompression bombs
LOW_CONF = 60.0
LANG = "eng"


def _deskew(gray):
    """Rotate small skews back to level. Skips when the angle is tiny or implausible."""
    inv = cv2.bitwise_not(gray)
    coords = np.column_stack(np.where(inv > 128))
    if len(coords) < 500:
        return gray
    angle = cv2.minAreaRect(coords.astype(np.float32))[-1]
    angle = -(90 + angle) if angle < -45 else -angle
    if abs(angle) < 0.3 or abs(angle) > 15:
        return gray
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w // 2, h // 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REPLICATE)


def preprocess(img_bgr):
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    if min(gray.shape) < 1000:  # upscale small / low-DPI images
        gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    gray = cv2.fastNlMeansDenoising(gray, None, 15, 7, 21)
    gray = _deskew(gray)
    return cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                 cv2.THRESH_BINARY, 31, 15)


def ocr_array(img_bgr):
    """Return (text, mean_confidence 0-100). Tries a preprocessed pass and a plain pass,
    keeps the better one, because thresholding hurts clean scans."""
    best = ("", 0.0)
    for variant in (preprocess(img_bgr), cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)):
        d = pytesseract.image_to_data(variant, lang=LANG, config="--psm 6",
                                      output_type=pytesseract.Output.DICT, timeout=120)
        words, confs, last_line = [], [], None
        for t, c, key in zip(d["text"], d["conf"], zip(d["block_num"], d["par_num"], d["line_num"])):
            t = t.strip()
            if not t or float(c) < 0:
                continue
            if last_line is not None and key != last_line:
                words.append("\n")
            words.append(t)
            confs.append(float(c))
            last_line = key
        text = " ".join(words).replace(" \n ", "\n").strip()
        conf = sum(confs) / len(confs) if confs else 0.0
        if len(text) > len(best[0]) and conf >= best[1] * 0.8 or conf > best[1]:
            best = (text, conf)
        if best[1] >= 85:  # good enough, skip second pass
            break
    return best


def _pil_to_bgr(pil):
    return cv2.cvtColor(np.array(pil.convert("RGB")), cv2.COLOR_RGB2BGR)


def ocr_image_file(path):
    """Return [(page_no, text, method, conf, error)] for jpg/png/tiff (one entry per TIFF frame)."""
    try:
        img = Image.open(path)
        img.load()
    except Exception as e:
        raise ProcessingError("CORRUPTED", f"Cannot open image: {e}"[:300])
    out = []
    for i, frame in enumerate(ImageSequence.Iterator(img), 1):
        try:
            text, conf = ocr_array(_pil_to_bgr(frame))
            out.append((i, text, "ocr", conf, ""))
        except Exception as e:
            out.append((i, "", "error", None, str(e)[:300]))
    return out


def ocr_pdf_page(pdf_page):
    """OCR one PyMuPDF page rendered at 300 DPI."""
    pix = pdf_page.get_pixmap(dpi=300)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 4:
        arr = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
    elif pix.n == 1:
        arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    else:
        arr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    return ocr_array(arr)
