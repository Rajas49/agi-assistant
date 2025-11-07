from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import cv2
import numpy as np
import pytesseract


@dataclass
class OCRConfig:
    language: str = "eng"
    psm: int = 6


class OCRExtractor:
    """
    Perform OCR on screenshots using pytesseract and return structured text metadata.
    """

    def __init__(self, config: Optional[OCRConfig] = None):
        self.config = config or OCRConfig()

    def extract_text(self, image_path: Path) -> Dict[str, object]:
        image = cv2.imread(str(image_path))
        if image is None:
            raise FileNotFoundError(f"Unable to read image at {image_path}")
        return self.extract_from_array(image)

    def extract_from_array(self, image: np.ndarray) -> Dict[str, object]:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        gray = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]

        custom_config = f"-l {self.config.language} --psm {self.config.psm}"
        data = pytesseract.image_to_data(gray, output_type=pytesseract.Output.DICT, config=custom_config)
        words = self._filter_words(data)

        return {
            "text": " ".join(words),
            "words": words,
            "word_boxes": self._extract_word_boxes(data),
        }

    @staticmethod
    def _filter_words(data: Dict[str, List[str]]) -> List[str]:
        words = []
        for text, conf in zip(data.get("text", []), data.get("conf", [])):
            if not text or text.isspace():
                continue
            try:
                if float(conf) < 0:
                    continue
            except ValueError:
                continue
            words.append(text.strip())
        return words

    @staticmethod
    def _extract_word_boxes(data: Dict[str, List[str]]) -> List[Dict[str, int]]:
        boxes: List[Dict[str, int]] = []
        for text, conf, x, y, w, h in zip(
            data.get("text", []),
            data.get("conf", []),
            data.get("left", []),
            data.get("top", []),
            data.get("width", []),
            data.get("height", []),
        ):
            if not text or text.isspace():
                continue
            try:
                if float(conf) < 0:
                    continue
            except ValueError:
                continue
            boxes.append({"text": text, "confidence": float(conf), "x": x, "y": y, "w": w, "h": h})
        return boxes
