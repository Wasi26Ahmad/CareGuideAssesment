from dataclasses import dataclass
from io import BytesIO
import cv2
import numpy as np
from PIL import Image, ImageSequence
import pytesseract


class OCRProcessingError(Exception):
    """Raised when an image cannot be decoded or OCR fails."""


@dataclass
class ImagePageOCR:
    page_number: int
    text: str
    confidence: float


def _deskew(gray: np.ndarray) -> np.ndarray:
    coords = np.column_stack(np.where(gray < 200))
    if len(coords) < 50:
        return gray
    angle = cv2.minAreaRect(coords)[-1]
    if angle < -45:
        angle = -(90 + angle)
    else:
        angle = -angle
    if abs(angle) < 0.5 or abs(angle) > 15:
        return gray
    h, w = gray.shape[:2]
    center = (w // 2, h // 2)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def _preprocess_standard(bgr: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if len(bgr.shape) == 3 else bgr
    h, w = gray.shape[:2]
    if max(h, w) < 1200:
        scale = 1200.0 / max(h, w)
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    denoised = cv2.fastNlMeansDenoising(gray, None, h=10, templateWindowSize=7, searchWindowSize=21)
    deskewed = _deskew(denoised)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    return clahe.apply(deskewed)


def _preprocess_threshold(bgr: np.ndarray) -> np.ndarray:
    enhanced = _preprocess_standard(bgr)
    return cv2.adaptiveThreshold(
        enhanced, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
    )


def _run_tesseract(img: np.ndarray, timeout_seconds: int = 30) -> tuple[str, float]:
    data = pytesseract.image_to_data(
        img,
        output_type=pytesseract.Output.DICT,
        config="--oem 3 --psm 6",
        timeout=timeout_seconds,
    )
    words: list[str] = []
    confs: list[float] = []
    for text, conf in zip(data.get("text", []), data.get("conf", [])):
        token = (text or "").strip()
        try:
            conf_val = float(conf)
        except (TypeError, ValueError):
            conf_val = -1.0
        if token and conf_val >= 0:
            words.append(token)
            confs.append(conf_val / 100.0)

    full_text = pytesseract.image_to_string(
        img, config="--oem 3 --psm 6", timeout=timeout_seconds
    ).strip()
    avg_conf = sum(confs) / len(confs) if confs else 0.0
    return full_text or " ".join(words), round(avg_conf, 4)


def ocr_image_bytes(image_bytes: bytes, timeout_seconds: int = 30) -> tuple[str, float]:
    """Run OpenCV preprocessing + Tesseract OCR on a single image, retrying if confidence is low."""
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        raise OCRProcessingError("Corrupt or unreadable image bytes")

    img1 = _preprocess_standard(bgr)
    text1, conf1 = _run_tesseract(img1, timeout_seconds=timeout_seconds)

    if conf1 < 0.65:
        img2 = _preprocess_threshold(bgr)
        text2, conf2 = _run_tesseract(img2, timeout_seconds=timeout_seconds)
        if conf2 > conf1 or (conf2 == conf1 and len(text2) > len(text1)):
            return text2, conf2

    return text1, conf1


def extract_image_pages(image_bytes: bytes, timeout_seconds: int = 30) -> list[ImagePageOCR]:
    """Extract text from JPG, PNG, or multi-frame TIFF."""
    try:
        pil_img = Image.open(BytesIO(image_bytes))
    except Exception as exc:
        raise OCRProcessingError(f"Corrupt or unreadable image: {exc}") from exc

    results: list[ImagePageOCR] = []
    try:
        for idx, frame in enumerate(ImageSequence.Iterator(pil_img), start=1):
            buf = BytesIO()
            frame.convert("RGB").save(buf, format="PNG")
            text, conf = ocr_image_bytes(buf.getvalue(), timeout_seconds=timeout_seconds)
            results.append(ImagePageOCR(page_number=idx, text=text, confidence=conf))
    finally:
        pil_img.close()

    if not results:
        raise OCRProcessingError("Image contains no frames")
    return results
