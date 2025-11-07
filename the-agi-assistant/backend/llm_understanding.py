import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .ocr_extractor import OCRExtractor

logger = logging.getLogger(__name__)


@dataclass
class LLMConfig:
    model: str = "phi3"
    endpoint: str = "http://localhost:11434/api/generate"
    temperature: float = 0.2
    max_tokens: int = 512


class LocalLLMClient:
    """
    Lightweight Ollama client wrapper that enforces local-only inference.
    """

    def __init__(self, config: Optional[LLMConfig] = None):
        self.config = config or LLMConfig()

    def generate(self, prompt: str) -> str:
        payload = {
            "model": self.config.model,
            "prompt": prompt,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "stream": False,
        }
        try:
            response = requests.post(self.config.endpoint, json=payload, timeout=60)
            response.raise_for_status()
            data = response.json()
            if isinstance(data, dict):
                return data.get("response") or data.get("text", "")
            return ""
        except requests.RequestException as exc:
            logger.warning("LLM request failed (%s). Falling back to heuristic summary.", exc)
            return ""


class ActionInterpreter:
    """
    Combine visual (OCR) and audio (transcripts) context to produce a natural-language summary
    and structured action metadata using a local language model.
    """

    def __init__(self, llm_client: LocalLLMClient, ocr_extractor: OCRExtractor):
        self.llm_client = llm_client
        self.ocr_extractor = ocr_extractor

    def interpret(
        self,
        screenshot_path: Path,
        ocr_payload: Dict[str, Any],
        transcripts: List[Dict[str, Any]],
        mouse_clicks: int = 0,
    ) -> Dict[str, Any]:
        latest_transcript_text = self._combine_transcripts(transcripts)
        prompt = self._build_prompt(ocr_payload, latest_transcript_text, mouse_clicks)
        llm_output = self.llm_client.generate(prompt)
        summary = llm_output.strip() or self._fallback_summary(ocr_payload, latest_transcript_text)
        structured = self._extract_structured_json(llm_output)

        observation = {
            "timestamp": datetime.utcnow().isoformat(),
            "summary": summary,
            "structured": structured,
            "raw_prompt": prompt,
            "source": {
                "screenshot": str(screenshot_path),
                "ocr_text": ocr_payload.get("text", ""),
                "transcript": latest_transcript_text,
            },
        }
        return observation

    @staticmethod
    def _combine_transcripts(transcripts: List[Dict[str, Any]], limit: int = 3) -> str:
        sorted_transcripts = sorted(transcripts, key=lambda item: item.get("timestamp", 0), reverse=True)
        return " ".join(entry.get("text", "") for entry in sorted_transcripts[:limit]).strip()

    @staticmethod
    def _build_prompt(ocr_payload: Dict[str, Any], transcript: str, mouse_clicks: int) -> str:
        ocr_text = ocr_payload.get("text", "") or "<no text>"
        prompt = (
            "[Context]\n"
            f"Screen text detected: \"{ocr_text[:500]}\"\n"
            f"Mouse clicks: {mouse_clicks}\n"
            f"Audio transcript: \"{transcript or '<silence>'}\"\n\n"
            "[Task]\n"
            "Describe what the user is doing in one sentence.\n"
            "Then provide a JSON object with keys: timestamp, apps_detected, actions, repetitive_pattern (boolean), intent.\n"
            "Use concise action verbs and infer intent if possible.\n"
        )
        return prompt

    @staticmethod
    def _extract_structured_json(output: str) -> Dict[str, Any]:
        if not output:
            return {}
        try:
            start = output.index("{")
            end = output.rindex("}") + 1
        except ValueError:
            return {}
        try:
            data = json.loads(output[start:end])
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            logger.debug("Failed to parse JSON from LLM output.")
        return {}

    @staticmethod
    def _fallback_summary(ocr_payload: Dict[str, Any], transcript: str) -> str:
        text_excerpt = ocr_payload.get("text", "")[:120] or "No visible text"
        return f"User interacted with screen containing text '{text_excerpt}'. Speech: '{transcript or 'silence'}'."


class InsightGenerator:
    """
    Analyse structured observations to identify repeated workflows and generate automation hints.
    """

    def __init__(self, persistence):
        self.persistence = persistence

    def analyse(self, window_minutes: int = 10) -> Dict[str, Any]:
        recent_events = self.persistence.fetch_recent_observations(minutes=window_minutes)
        patterns = self._detect_patterns(recent_events)
        suggestions = self._build_suggestions(patterns)
        return {
            "timestamp": datetime.utcnow().isoformat(),
            "patterns": patterns,
            "suggestions": suggestions,
        }

    def _detect_patterns(self, events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        pattern_map: Dict[str, Dict[str, Any]] = {}
        for event in events:
            structured = event.get("structured") or {}
            intent = structured.get("intent", "unknown")
            key = intent.lower()
            state = pattern_map.setdefault(
                key,
                {
                    "intent": intent,
                    "count": 0,
                    "apps": set(),
                    "actions": [],
                },
            )
            state["count"] += 1
            state["actions"].extend(structured.get("actions", []))
            for app in structured.get("apps_detected", []):
                state["apps"].add(app)

        patterns = []
        for state in pattern_map.values():
            if state["count"] >= 2:
                patterns.append(
                    {
                        "intent": state["intent"],
                        "frequency": state["count"],
                        "apps": sorted(state["apps"]),
                        "actions": state["actions"],
                    }
                )
        return patterns

    @staticmethod
    def _build_suggestions(patterns: List[Dict[str, Any]]) -> List[str]:
        suggestions = []
        for pattern in patterns:
            app_list = ", ".join(pattern["apps"]) if pattern["apps"] else "applications"
            suggestions.append(
                f"Detected repeated pattern: {pattern['intent']} via {app_list}. Consider automating actions: "
                f"{', '.join(pattern['actions'])}."
            )
        if not suggestions:
            suggestions.append("No repetitive workflows detected in the recent window.")
        return suggestions
