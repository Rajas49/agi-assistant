## The AGI Assistant

Offline-first desktop copilot that watches what you do, understands the workflow, and prepares it for automation. Round 1 focuses on **Observe & Understand** with live capture, transcription, interpretation, and insight surfacing.

### Architecture Overview

- **ScreenRecorder (`backend/screen_capture.py`)** — 1 FPS capture using `mss` + OpenCV, stores JPEG frames and short MP4 clips, trims anything older than 24h.
- **AudioRecorder (`backend/audio_capture.py`)** — 5s microphone chunks via `sounddevice`, transcribed locally with `Vosk`, transcripts saved to JSON with retention policy.
- **OCRExtractor (`backend/ocr_extractor.py`)** — pytesseract powered text extraction over each screenshot.
- **LocalLLMClient + ActionInterpreter (`backend/llm_understanding.py`)** — prompts a local Ollama model (default `phi3`) to explain user intent and emit structured JSON describing the action.
- **InsightGenerator + WorkflowPersistence (`backend/workflow_manager.py`)** — stores observations in SQLite, detects repeating intents, and suggests automation candidates.
- **FastAPI Orchestrator (`main.py`)** — boots the recorders, polls for fresh captures, pipelines them through OCR/LLM, broadcasts live JSON via REST + WebSocket, and serves media files.
- **Electron + React Dashboard (`frontend/`)** — renders live screenshots, latest summaries, system status, and insights. Electron automatically spawns the backend Python process.

```
┌────────────┐    frames     ┌──────────────┐    OCR text     ┌──────────────┐
│  Screen    │ ───────────▶ │  OCR        │ ───────────────▶ │ Action       │
│ Recorder   │              │  Extractor  │                  │ Interpreter  │
└────────────┘              └──────────────┘                  └─────┬────────┘
             audio chunks ┌────────────┐ transcripts JSON            │
                          │ Audio      │ ───────────────▶────────────┘
                          │ Recorder   │
                          └────┬───────┘
                               │ observations + insights
                               ▼
                       ┌──────────────────┐
                       │ Workflow Storage │───▶ UI / Automation Pipeline
                       └──────────────────┘
```

All components run strictly offline. External models (Vosk + Ollama + Tesseract) are downloaded once and served locally.

### Prerequisites

- Python 3.11+
- Node.js 18+
- [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) installed and on your PATH
- [Vosk model](https://alphacephei.com/vosk/models) (e.g. `vosk-model-small-en-us-0.15`)
- [Ollama](https://ollama.ai) with a small local model (`ollama pull phi3` or similar)
- System microphone access (optional but recommended)

Environment variables:

- `VOSK_MODEL_PATH`: directory containing the downloaded Vosk model (defaults to `data/models/vosk-model-small-en-us-0.15`)
- `OLLAMA_MODEL`: Ollama model name/tag (defaults to `phi3`)
- `AGI_BACKEND_CMD` (Electron only): override command used to launch the Python backend when the Electron shell boots.

### Backend Setup & Usage

```bash
cd the-agi-assistant
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# optional if your Vosk model lives elsewhere
export VOSK_MODEL_PATH=/path/to/vosk-model-small-en-us-0.15
export OLLAMA_MODEL=phi3

python main.py
```

The FastAPI service listens on `http://localhost:8765`, provides REST (`/status`, `/observations`, `/insights/latest`) and WebSocket (`/ws/observations`) endpoints, and streams captured screenshots at `/screens/<filename>`.

### Frontend (Electron + React) Setup

```bash
cd the-agi-assistant/frontend
npm install
npm run dev        # Vite dev server
```

In a second terminal:

```bash
cd the-agi-assistant/frontend
npm run electron   # launches Electron shell and spawns the backend
```

The dashboard shows:

- Live screen thumbnails (polled + cache-busted image endpoint)
- Latest natural-language summaries and structured JSON
- Real-time WebSocket feed
- Insights about repeating workflows
- System status (recorder uptime, model availability)

### Packaging Into Local Executables

1. **Backend binary (PyInstaller example):**

   ```bash
   cd the-agi-assistant
   pyinstaller --name agi-assistant-backend --onefile main.py
   ```

   Copy the `dist/agi-assistant-backend` binary alongside the Electron app and set
   `AGI_BACKEND_CMD` to point at it (Electron already spawns this command on launch).

2. **Frontend desktop build:**

   ```bash
   cd the-agi-assistant/frontend
   npm run build       # bundles React UI
   npm run package     # uses electron-builder to create .exe/.dmg/AppImage
   ```

   Configure `build` metadata in `frontend/package.json` as needed (icons, signing, etc.).

3. **Ship it:** place the backend binary inside the packaged app’s resources and adjust
   `AGI_BACKEND_CMD`/`AGI_BACKEND_ARGS` in the Electron environment to launch it automatically.

### Data & Privacy Controls

- Captured screenshots: `data/screens/`
- Audio chunks (`*.raw`) + transcripts: `data/audio/`
- SQLite history: `data/workflows.db`
- Retention policies purge files older than 24 hours by default.
- Delete folders or clear `workflows.db` at any time for privacy; future rounds can wire these actions into a UI toggle.

### Next Steps (Round 2 Preview)

- Learn-to-automate engine translating structured JSON into PyAutoGUI or Playwright scripts.
- Verification loop that re-observes screen state post-automation.
- Dashboard controls to review, enable, disable, or edit learned workflows.
- Privacy panel for pausing recorders, clearing history, or voice-triggered commands.

For now, the MVP satisfies **Observe & Understand** with a full local stack ready to extend toward automation.*** End Patch
