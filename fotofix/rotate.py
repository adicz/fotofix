"""Wykrywanie obrotu z treści zdjęcia — model EfficientNetV2-S (MIT):
https://huggingface.co/DuarteBarbosa/deep-image-orientation-detection"""

from __future__ import annotations

import io
import os
import threading
import urllib.request

import numpy as np
from PIL import Image

MODEL_URL = ("https://huggingface.co/DuarteBarbosa/deep-image-orientation-detection/resolve/main/"
             "orientation_model_v2_0.9882.onnx")
MODEL_FILE = "orientation_model_v2_0.9882.onnx"
SIZE = 384
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
# klasa modelu → o ile obrócić w prawo, żeby było prosto
FIX_CW = [0, 90, 180, 270]


class Rotator:
    def __init__(self, model_dir: str):
        self.dir = model_dir
        self.file = os.path.join(model_dir, MODEL_FILE)
        self.session = None
        self.download: dict | None = None  # {done, total}
        self.lock = threading.Lock()
        os.makedirs(model_dir, exist_ok=True)

    def has_model(self) -> bool:
        return os.path.exists(self.file)

    def ensure_model(self) -> None:
        if self.has_model():
            return
        tmp = self.file + ".part"
        req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "FotoFix"})
        with urllib.request.urlopen(req, timeout=60) as res, open(tmp, "wb") as out:
            self.download = {"done": 0, "total": int(res.headers.get("Content-Length") or 0)}
            while True:
                chunk = res.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                self.download["done"] += len(chunk)
        os.replace(tmp, self.file)
        self.download = None

    def load(self) -> None:
        with self.lock:
            if self.session is not None:
                return
            self.ensure_model()
            import onnxruntime as ort
            self.session = ort.InferenceSession(self.file, providers=["CPUExecutionProvider"])

    def predict(self, jpeg: bytes) -> dict:
        """jpeg: obraz już w orientacji wyświetlania."""
        self.load()
        # jak w predict_onnx.py: Resize(416×416) + CenterCrop(384) + normalizacja ImageNet
        with Image.open(io.BytesIO(jpeg)) as img:
            img = img.convert("RGB").resize((SIZE + 32, SIZE + 32), Image.Resampling.LANCZOS)
            img = img.crop((16, 16, 16 + SIZE, 16 + SIZE))
            arr = (np.asarray(img, dtype=np.float32) / 255.0 - MEAN) / STD
        x = arr.transpose(2, 0, 1)[None].astype(np.float32)
        name = self.session.get_inputs()[0].name
        logits = self.session.run(None, {name: x})[0][0].astype(np.float64)
        e = np.exp(logits - logits.max())
        probs = e / e.sum()
        cls = int(probs.argmax())
        return {"fixCW": FIX_CW[cls], "conf": float(probs[cls]), "probs": probs.tolist()}
