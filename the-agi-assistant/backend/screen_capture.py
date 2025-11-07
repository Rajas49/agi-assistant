import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import mss
import numpy as np


@dataclass
class ScreenRecorderConfig:
    output_dir: Path
    fps: int = 1
    clip_length_seconds: int = 10
    retention_hours: int = 24


class ScreenRecorder:
    """
    Capture the primary display at a low frame rate, persist screenshots and periodic clip files,
    and prune capture artifacts that exceed the retention window.
    """

    def __init__(self, config: ScreenRecorderConfig):
        self.config = config
        self.config.output_dir.mkdir(parents=True, exist_ok=True)
        self._stop_event = threading.Event()
        self._worker: Optional[threading.Thread] = None
        self._clip_start_ts: Optional[float] = None
        self._clip_frames: list[np.ndarray] = []

    def start(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._stop_event.clear()
        self._worker = threading.Thread(target=self._run, name="ScreenRecorder", daemon=True)
        self._worker.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._worker:
            self._worker.join(timeout=5)
        # flush remaining frames
        if self._clip_frames:
            self._write_clip(self._clip_frames, self._clip_start_ts or time.time())
            self._clip_frames = []

    def is_running(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def _run(self) -> None:
        frame_interval = 1.0 / max(self.config.fps, 1)
        with mss.mss() as sct:
            monitor = sct.monitors[1]  # primary monitor
            next_capture = time.time()
            while not self._stop_event.is_set():
                now = time.time()
                if now < next_capture:
                    time.sleep(max(0, next_capture - now))
                next_capture = time.time() + frame_interval
                frame = np.array(sct.grab(monitor))
                frame_bgr = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
                timestamp = time.time()
                self._save_screenshot(frame_bgr, timestamp)
                self._append_clip_frame(frame_bgr, timestamp)
                self._cleanup_old_files()

    def _save_screenshot(self, frame: np.ndarray, timestamp: float) -> None:
        screenshot_path = self.config.output_dir / f"screenshot_{int(timestamp * 1000)}.jpg"
        cv2.imwrite(str(screenshot_path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])

    def _append_clip_frame(self, frame: np.ndarray, timestamp: float) -> None:
        if not self._clip_frames:
            self._clip_start_ts = timestamp
        self._clip_frames.append(frame)
        clip_duration = timestamp - (self._clip_start_ts or timestamp)
        if clip_duration >= self.config.clip_length_seconds:
            self._write_clip(self._clip_frames, self._clip_start_ts or timestamp)
            self._clip_frames = []
            self._clip_start_ts = None

    def _write_clip(self, frames: list[np.ndarray], start_ts: float) -> None:
        if not frames:
            return
        height, width, _ = frames[0].shape
        clip_path = self.config.output_dir / f"clip_{int(start_ts)}.mp4"
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(clip_path), fourcc, self.config.fps, (width, height))
        try:
            for frame in frames:
                writer.write(frame)
        finally:
            writer.release()

    def _cleanup_old_files(self) -> None:
        threshold = time.time() - (self.config.retention_hours * 3600)
        for artifact in self.config.output_dir.glob("*"):
            if not artifact.is_file():
                continue
            if artifact.stat().st_mtime < threshold:
                try:
                    artifact.unlink()
                except OSError:
                    continue
