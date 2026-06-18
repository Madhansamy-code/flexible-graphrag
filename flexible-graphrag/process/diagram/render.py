"""PDF render and overlapping-tile utilities."""

from __future__ import annotations

from io import BytesIO
from typing import Dict, List

from .models import TileSpec


def render_pdf_page(file_path: str, page_number: int, dpi: int) -> bytes:
    """Render a one-based PDF page to PNG bytes."""
    try:
        import fitz
    except ImportError as exc:
        raise RuntimeError("Install flexible-graphrag[diagram] for PDF rendering") from exc

    with fitz.open(file_path) as doc:
        page = doc.load_page(page_number - 1)
        pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), alpha=False)
        return pix.tobytes("png")


def render_image_file(file_path: str) -> bytes:
    """Load a standalone image file and return normalized PNG bytes."""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Install flexible-graphrag[diagram] for image rendering") from exc

    with Image.open(file_path) as image:
        rgb = image.convert("RGB")
        output = BytesIO()
        rgb.save(output, format="PNG")
        return output.getvalue()


def split_overlapping_tiles(image_bytes: bytes, page_number: int, config: Dict) -> List[TileSpec]:
    """Split a PNG page render into overlapping tiles."""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Install flexible-graphrag[diagram] for image tiling") from exc

    image = Image.open(BytesIO(image_bytes)).convert("RGB")
    boxes = _tile_boxes(image.width, image.height, config)
    return [_make_tile(image, page_number, idx, box, config) for idx, box in enumerate(boxes)]


def _tile_boxes(width: int, height: int, config: Dict) -> List[tuple]:
    rows = max(1, int(config.get("tile_rows", 2)))
    cols = max(1, int(config.get("tile_cols", 2)))
    overlap = max(0.0, min(float(config.get("tile_overlap", 0.15)), 0.45))
    max_tiles = int(config.get("max_tiles_per_page", rows * cols))
    tile_w, tile_h = width / cols, height / rows
    boxes = []
    for row in range(rows):
        for col in range(cols):
            pad_x, pad_y = tile_w * overlap, tile_h * overlap
            x1 = max(0, int(col * tile_w - pad_x))
            y1 = max(0, int(row * tile_h - pad_y))
            x2 = min(width, int((col + 1) * tile_w + pad_x))
            y2 = min(height, int((row + 1) * tile_h + pad_y))
            boxes.append((row, col, x1, y1, x2, y2))
    return boxes[:max_tiles]


def _make_tile(image, page_number: int, idx: int, box: tuple, config: Dict) -> TileSpec:
    row, col, x1, y1, x2, y2 = box
    cropped = image.crop((x1, y1, x2, y2))
    output = BytesIO()
    cropped.save(output, format="PNG")
    bbox = [x1 / image.width, y1 / image.height, x2 / image.width, y2 / image.height]
    return TileSpec(
        tile_id=f"p{page_number}_t{idx}",
        page_number=page_number,
        row=row,
        col=col,
        bbox=bbox,
        image_bytes=output.getvalue(),
    )
