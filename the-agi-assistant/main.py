import asyncio
import contextlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
import uvicorn

from backend.audio_capture import AudioRecorder, AudioRecorderConfig
from backend.llm_understanding import (
    ActionInterpreter,
    InsightGenerator,
    LLMConfig,
    LocalLLMClient,
)
from backend.ocr_extractor import OCRConfig, OCRExtractor
from backend.screen_capture import ScreenRecorder, ScreenRecorderConfig
from backend.workflow_manager import WorkflowPersistence, WorkflowStorageConfig

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s - %(message)s")
logger = logging.getLogger("agi-assistant")

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
SCREENS_DIR = DATA_DIR / "screens"
AUDIO_DIR = DATA_DIR / "audio"
TRANSCRIPT_PATH = AUDIO_DIR / "transcripts.json"
DB_PATH = DATA_DIR / "workflows.db"
MODELS_DIR = DATA_DIR / "models"

SCREENS_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_DIR.mkdir(parents=True, exist_ok=True)
MODELS_DIR.mkdir(parents=True, exist_ok=True)

VOSK_MODEL_PATH = Path(os.environ.get("VOSK_MODEL_PATH", MODELS_DIR / "vosk-model-small-en-us-0.15"))
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "phi3")


class ObservationPipeline:
    def __init__(
        self,
        interpreter: ActionInterpreter,
        persistence: WorkflowPersistence,
        insight_generator: InsightGenerator,
        poll_interval: float = 5.0,
    ):
        self.interpreter = interpreter
        self.persistence = persistence
        self.insight_generator = insight_generator
        self.poll_interval = poll_interval
        self.last_processed_ts: float = 0.0
        self.running = False
        self.latest_insight: Dict[str, Any] | None = None

    async def run(self, queue: asyncio.Queue):
        self.running = True
        logger.info("Observation pipeline started.")
        while self.running:
            try:
                screenshot = self._latest_screenshot()
                if screenshot:
                    mtime = screenshot.stat().st_mtime
                    if mtime > self.last_processed_ts:
                        observation = self._process_screenshot(screenshot)
                        if observation:
                            self.last_processed_ts = mtime
                            self.persistence.insert_observation(observation)
                            self.latest_insight = self.insight_generator.analyse()
                            observation["insight"] = self.latest_insight
                            self.persistence.insert_insight(self.latest_insight)
                            await queue.put(observation)
                await asyncio.sleep(self.poll_interval)
            except Exception as exc:
                logger.exception("Observation pipeline error: %s", exc)
                await asyncio.sleep(self.poll_interval)

    def _latest_screenshot(self) -> Path | None:
        screenshots = sorted(SCREENS_DIR.glob("screenshot_*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
        return screenshots[0] if screenshots else None

    def _process_screenshot(self, screenshot: Path) -> Dict[str, Any] | None:
        try:
            ocr_payload = self.interpreter.ocr_extractor.extract_text(screenshot)
        except Exception as exc:
            logger.warning("OCR failed for %s: %s", screenshot, exc)
            return None
        transcripts = load_transcripts()
        observation = self.interpreter.interpret(screenshot, ocr_payload, transcripts)
        return observation


def load_transcripts(limit: int = 5) -> List[Dict[str, Any]]:
    if not TRANSCRIPT_PATH.exists():
        return []
    try:
        with TRANSCRIPT_PATH.open("r", encoding="utf-8") as fh:
            entries = json.load(fh)
    except json.JSONDecodeError:
        return []
    sorted_entries = sorted(entries, key=lambda item: item.get("timestamp", 0), reverse=True)
    return sorted_entries[:limit]


screen_recorder = ScreenRecorder(
    ScreenRecorderConfig(
        output_dir=SCREENS_DIR,
        fps=1,
        clip_length_seconds=10,
        retention_hours=24,
    )
)

if not VOSK_MODEL_PATH.exists():
    logger.warning("Vosk model directory not found at %s. Audio transcription will fail until provided.", VOSK_MODEL_PATH)

audio_recorder = AudioRecorder(
    AudioRecorderConfig(
        output_dir=AUDIO_DIR,
        transcript_path=TRANSCRIPT_PATH,
        model_path=VOSK_MODEL_PATH,
        chunk_seconds=5,
        sample_rate=16_000,
    )
)

ocr_extractor = OCRExtractor(OCRConfig())

llm_client = LocalLLMClient(LLMConfig(model=OLLAMA_MODEL))

persistence = WorkflowPersistence(WorkflowStorageConfig(db_path=DB_PATH))

insight_generator = InsightGenerator(persistence)

action_interpreter = ActionInterpreter(llm_client=llm_client, ocr_extractor=ocr_extractor)

observation_queue: asyncio.Queue = asyncio.Queue()

pipeline = ObservationPipeline(
    interpreter=action_interpreter,
    persistence=persistence,
    insight_generator=insight_generator,
    poll_interval=5.0,
)

app = FastAPI(title="The AGI Assistant", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def startup_event():
    screen_recorder.start()
    try:
        audio_recorder.start()
    except Exception as exc:
        logger.warning("Audio recorder failed to start: %s", exc)
    app.state.pipeline_task = asyncio.create_task(pipeline.run(observation_queue))
    logger.info("Services started.")


@app.on_event("shutdown")
async def shutdown_event():
    pipeline.running = False
    screen_recorder.stop()
    audio_recorder.stop()
    task = getattr(app.state, "pipeline_task", None)
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    logger.info("Services stopped.")


@app.get("/status")
async def status():
    return {
        "screen_recorder": screen_recorder.is_running(),
        "audio_recorder": audio_recorder.is_running(),
        "vosk_model_available": VOSK_MODEL_PATH.exists(),
        "ollama_model": OLLAMA_MODEL,
    }


@app.get("/observations")
async def get_observations(limit: int = 10):
    observations = persistence.fetch_recent_observations(minutes=60)
    return observations[:limit]


@app.get("/insights/latest")
async def latest_insight():
    if pipeline.latest_insight:
        return pipeline.latest_insight
    return JSONResponse({"message": "No insights yet."}, status_code=404)


@app.get("/screens/{filename}")
async def get_screenshot(filename: str):
    path = SCREENS_DIR / filename
    if not path.exists():
        return JSONResponse({"error": "file not found"}, status_code=404)
    return FileResponse(path)


@app.websocket("/ws/observations")
async def observation_socket(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            observation = await observation_queue.get()
            await websocket.send_json(observation)
    except WebSocketDisconnect:
        logger.info("WebSocket disconnected.")
    except Exception as exc:
        logger.exception("WebSocket error: %s", exc)


def main():
    uvicorn.run("main:app", host="0.0.0.0", port=8765, reload=False)


if __name__ == "__main__":
    main()
