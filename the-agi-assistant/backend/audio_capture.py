import json
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import sounddevice as sd
import vosk

logger = logging.getLogger(__name__)


@dataclass
class AudioRecorderConfig:
    output_dir: Path
    transcript_path: Path
    model_path: Path
    chunk_seconds: int = 5
    sample_rate: int = 16_000
    retention_hours: int = 24


class AudioRecorder:
    """
    Capture microphone input in fixed-duration chunks, transcribe using a local Vosk model,
    and persist the transcription log to JSON.
    """

    def __init__(self, config: AudioRecorderConfig):
        self.config = config
        self.config.output_dir.mkdir(parents=True, exist_ok=True)
        self.config.transcript_path.parent.mkdir(parents=True, exist_ok=True)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        try:
            self._model = vosk.Model(str(self.config.model_path))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to load Vosk model at %s: %s", self.config.model_path, exc)
            self._model = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="AudioRecorder", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=self.config.chunk_seconds + 1)

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        chunk_samples = int(self.config.sample_rate * self.config.chunk_seconds)
        while not self._stop_event.is_set():
            timestamp = time.time()
            try:
                data = sd.rec(
                    chunk_samples,
                    samplerate=self.config.sample_rate,
                    channels=1,
                    dtype="int16",
                )
                sd.wait()
            except Exception as exc:  # noqa: BLE001
                logger.error("Audio capture error: %s", exc)
                time.sleep(self.config.chunk_seconds)
                continue
            flattened = data.reshape(-1)
            audio_path = self._write_chunk(flattened, timestamp)
            text = self._transcribe(flattened)
            self._append_transcript_entry(timestamp, audio_path, text)
            self._cleanup_old()

    def _write_chunk(self, samples: np.ndarray, timestamp: float) -> Path:
        audio_path = self.config.output_dir / f"chunk_{int(timestamp)}.raw"
        samples.tofile(audio_path)
        return audio_path

    def _transcribe(self, samples: np.ndarray) -> str:
        if self._model is None:
            return ""
        recognizer = vosk.KaldiRecognizer(self._model, self.config.sample_rate)
        recognizer.AcceptWaveform(samples.tobytes())
        result = json.loads(recognizer.Result())
        return result.get("text", "").strip()

    def _append_transcript_entry(self, timestamp: float, audio_path: Path, text: str) -> None:
        transcript = []
        if self.config.transcript_path.exists():
            with self.config.transcript_path.open("r", encoding="utf-8") as fh:
                try:
                    transcript = json.load(fh)
                except json.JSONDecodeError:
                    transcript = []
        entry = {
            "timestamp": timestamp,
            "audio_file": str(audio_path),
            "text": text,
        }
        transcript.append(entry)
        with self.config.transcript_path.open("w", encoding="utf-8") as fh:
            json.dump(transcript, fh, indent=2)

    def _cleanup_old(self) -> None:
        threshold = time.time() - (self.config.retention_hours * 3600)
        # clean up audio files
        for audio_file in self.config.output_dir.glob("chunk_*.raw"):
            try:
                if audio_file.stat().st_mtime < threshold:
                    audio_file.unlink()
            except OSError:
                continue
        # prune transcripts
        if not self.config.transcript_path.exists():
            return
        with self.config.transcript_path.open("r", encoding="utf-8") as fh:
            try:
                transcript = json.load(fh)
            except json.JSONDecodeError:
                transcript = []
        filtered = [
            entry
            for entry in transcript
            if Path(entry.get("audio_file", "")).exists()
            and Path(entry["audio_file"]).stat().st_mtime >= threshold
        ]
        with self.config.transcript_path.open("w", encoding="utf-8") as fh:
            json.dump(filtered, fh, indent=2)
