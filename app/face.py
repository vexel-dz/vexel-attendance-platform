"""Face identification: Haar detection + LBPH histograms (OpenCV, Apache-2.0).

Only numeric histograms are stored in the database - never images.
"""

import base64
import os

import cv2
import numpy as np

_detector = None
GRID_X = 6
GRID_Y = 6


def _detector_singleton():
    global _detector
    if _detector is None:
        _detector = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        )
    return _detector


def decode_image(data_url: str):
    if data_url:
        data_url = data_url.split(",", 1)[1] if "," in data_url else data_url
    raw = base64.b64decode(data_url, validate=False)
    arr = np.frombuffer(raw, np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def face_histogram(data_url: str):
    """Return (histogram list, None) or (None, error key)."""
    img = decode_image(data_url)
    if img is None:
        return None, "image_invalid"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    faces = _detector_singleton().detectMultiScale(
        gray, scaleFactor=1.2, minNeighbors=5, minSize=(70, 70)
    )
    if len(faces) == 0:
        return None, "no_face"
    x, y, w, h = max(faces, key=lambda f: int(f[2]) * int(f[3]))
    face = cv2.equalizeHist(gray[y:y + h, x:x + w])
    face = cv2.resize(face, (200, 200))

    recognizer = cv2.face.LBPHFaceRecognizer_create(
        radius=1, neighbors=8, grid_x=GRID_X, grid_y=GRID_Y
    )
    recognizer.train([face], np.array([0]))
    histogram = recognizer.getHistograms()[0]
    return histogram.astype("float32").tolist(), None


def chi_square(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.sum((a - b) ** 2 / (a + b + 1e-6)))


def face_scan(data_urls: list):
    """Guided multi-frame scan (like banking apps): detect + quality-check each
    frame, keep the sharp ones, and average their histograms.

    Returns (averaged histogram | None, error key | None, info dict).
    """
    histograms = []
    info = {"frames": 0, "sharpness": []}
    for data_url in data_urls[:6]:
        try:
            img = decode_image(str(data_url))
        except Exception:
            continue
        if img is None:
            continue
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        faces = _detector_singleton().detectMultiScale(
            gray, scaleFactor=1.2, minNeighbors=5, minSize=(70, 70)
        )
        if len(faces) == 0:
            continue
        x, y, w, h = max(faces, key=lambda f: int(f[2]) * int(f[3]))
        crop = gray[y:y + h, x:x + w]
        sharpness = float(cv2.Laplacian(crop, cv2.CV_64F).var())
        info["frames"] += 1
        info["sharpness"].append(round(sharpness, 1))
        if sharpness < 15:  # blurry frame - reject
            continue
        face = cv2.equalizeHist(cv2.resize(crop, (200, 200)))
        recognizer = cv2.face.LBPHFaceRecognizer_create(
            radius=1, neighbors=8, grid_x=GRID_X, grid_y=GRID_Y
        )
        recognizer.train([face], np.array([0]))
        histograms.append(recognizer.getHistograms()[0])
    if len(histograms) < 3:
        return None, "scan_failed", info
    averaged = np.mean(np.stack(histograms), axis=0).astype("float32")
    return averaged.tolist(), None, info


def best_match(query: list, samples: list, threshold: float):
    """samples: list of (employee_id, histogram). Returns (employee_id|None, distance)."""
    q = np.array(query, dtype="float32")
    best_id = None
    best = float("inf")
    for employee_id, hist in samples:
        distance = chi_square(q, np.array(hist, dtype="float32"))
        if distance < best:
            best_id, best = employee_id, distance
    if best <= threshold:
        return best_id, best
    return None, best


def threshold() -> float:
    return float(os.environ.get("FACE_THRESHOLD", "60"))
