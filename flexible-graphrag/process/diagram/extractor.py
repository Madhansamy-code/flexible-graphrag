"""Vision extraction orchestration for one PDF page or image file."""

from __future__ import annotations

from typing import Dict, List

from .config import is_image_path
from .models import DiagramExtractionResult, PageClassification
from .prompts import diagram_prompt
from .reconcile import reconcile_results
from .render import render_image_file, render_pdf_page, split_overlapping_tiles
from .vision import AnthropicVisionClient


class DiagramExtractor:
    """Render pages, call vision, and reconcile tile results."""

    def __init__(self, config: Dict, client=None):
        self.config = config
        self.client = client or AnthropicVisionClient(config)

    def extract_page(self, file_path: str, page: PageClassification, page_text: str = "") -> DiagramExtractionResult:
        samples = [self._extract_whole_page(file_path, page)]
        samples.extend(self._extract_tile_samples(file_path, page))
        result = reconcile_results(samples, self.config, page_text=page_text)
        result.source_file = file_path
        result.page_type = page.page_type
        return result

    def _render(self, file_path: str, page: PageClassification, dpi: int) -> bytes:
        """Select the renderer by source type. Images ignore DPI (native resolution)."""
        if is_image_path(file_path, self.config):
            return render_image_file(file_path)
        return render_pdf_page(file_path, page.page_number, dpi)

    def _extract_whole_page(self, file_path: str, page: PageClassification) -> DiagramExtractionResult:
        image = self._render(file_path, page, int(self.config.get("whole_page_dpi", 120)))
        result = self.client.extract(image, diagram_prompt(self.config), page.page_number)
        result.source_file = file_path
        return result

    def _extract_tile_samples(self, file_path: str, page: PageClassification) -> List[DiagramExtractionResult]:
        image = self._render(file_path, page, int(self.config.get("dpi", 250)))
        samples = []
        for tile in split_overlapping_tiles(image, page.page_number, self.config):
            repeats = max(1, int(self.config.get("verification_samples", 1)))
            for _ in range(repeats):
                prompt = diagram_prompt(self.config, tile.tile_id)
                sample = self.client.extract(tile.image_bytes, prompt, page.page_number)
                samples.append(_stamp_tile(sample, tile.tile_id, file_path))
        return samples


def _stamp_tile(result: DiagramExtractionResult, tile_id: str, file_path: str) -> DiagramExtractionResult:
    result.source_file = file_path
    for entity in result.entities:
        entity.source_tile = entity.source_tile or tile_id
    for relation in result.relations:
        relation.source_tile = relation.source_tile or tile_id
    return result
