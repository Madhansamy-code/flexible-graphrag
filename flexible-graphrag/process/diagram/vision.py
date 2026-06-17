"""Anthropic Claude vision client for structured diagram extraction."""

from __future__ import annotations

import base64
import json
import os
from typing import Dict

from .models import DiagramExtractionResult


class AnthropicVisionClient:
    """Small wrapper around the Anthropic messages API."""

    def __init__(self, config: Dict):
        if config.get("provider") != "anthropic":
            raise ValueError("Only DIAGRAM_EXTRACTION_PROVIDER=anthropic is supported")
        try:
            from anthropic import Anthropic
        except ImportError as exc:
            raise RuntimeError("Install flexible-graphrag[diagram] for Anthropic vision") from exc
        api_key = config.get("api_key") or os.getenv("ANTHROPIC_API_KEY")
        self.client = Anthropic(api_key=api_key)
        self.model = config.get("model", "claude-sonnet-4-5-20250929")

    def extract(self, image_bytes: bytes, prompt: str, page_number: int) -> DiagramExtractionResult:
        """Call Claude vision and parse a JSON extraction response."""
        response = self.client.messages.create(
            model=self.model,
            max_tokens=4000,
            temperature=0,
            messages=[{"role": "user", "content": _content_blocks(image_bytes, prompt)}],
        )
        return _parse_result(response, page_number)


def create_vision_client(config: Dict):
    """Create the configured multimodal diagram client."""
    return AnthropicVisionClient(config)


def _content_blocks(image_bytes: bytes, prompt: str) -> list:
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return [
        {"type": "text", "text": prompt},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": encoded}},
    ]


def _parse_result(response, page_number: int) -> DiagramExtractionResult:
    text = "\n".join(block.text for block in response.content if getattr(block, "type", "") == "text")
    payload = _extract_json_object(text)
    payload.setdefault("page_number", page_number)
    return DiagramExtractionResult.model_validate(payload)


def _extract_json_object(text: str) -> Dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Vision response did not contain a JSON object")
    return json.loads(text[start:end + 1])
