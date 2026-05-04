"""PDF → per-page PNG bytes, in-memory only.

Uses pypdfium2 (BSD/Apache, prebuilt wheels for all platforms — no system
poppler dependency, unlike pdf2image). Renders at a configurable DPI.

Page images NEVER touch disk. They live as bytes in memory long enough to
hand to the VLM client, then go out of scope. This is intentional: page
images count as PHI under W2_ARCHITECTURE.md §10 logging boundaries, and
writing them to a tmp directory creates a recovery surface we don't want.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium

# 200 DPI is the sweet spot for clinical document VLM extraction:
# - 150 DPI: small text on lab reports starts blurring (refl-of-line losses)
# - 300 DPI: file size doubles vs 200 with no observed accuracy gain
# - 200 DPI: ~1.5 MB per letter-size page, sharp text, fast VLM upload
DEFAULT_DPI: int = 200


@dataclass(frozen=True)
class RenderedPage:
    """One page rendered to PNG bytes.

    `width_px` and `height_px` are the actual pixel dimensions of `png_bytes`.
    The VLM uses these to map normalized [0,1] bbox coordinates back to image
    coordinates if needed for downstream UI overlay.
    """

    page_number: int  # 1-based
    png_bytes: bytes
    width_px: int
    height_px: int

    @property
    def size_kb(self) -> float:
        return len(self.png_bytes) / 1024.0


def _scale_for_dpi(dpi: int) -> float:
    """Convert DPI to pypdfium2's render scale.

    pypdfium2's `scale` is a multiplier on the natural rendering at 72 DPI
    (the PDF point). scale=1.0 → 72 DPI, scale=2.0 → 144 DPI, etc.
    """
    return float(dpi) / 72.0


def render_pdf_to_pages(
    pdf_input: bytes | Path | str,
    *,
    dpi: int = DEFAULT_DPI,
    max_pages: int | None = None,
) -> list[RenderedPage]:
    """Render a PDF to per-page PNG bytes.

    Args:
        pdf_input: bytes, a Path, or a str path to the PDF.
        dpi: rendering DPI. Defaults to 200 (clinical doc sweet spot).
        max_pages: if set, only render the first N pages. Useful for keeping
                   VLM token costs bounded on accidentally-large uploads.

    Returns:
        list[RenderedPage], one per page rendered.

    Raises:
        ValueError if `pdf_input` is empty or unreadable as a PDF.
        FileNotFoundError if a path was given that doesn't exist.
    """
    if isinstance(pdf_input, (str, Path)):
        path = Path(pdf_input)
        if not path.is_file():
            raise FileNotFoundError(f"PDF not found: {path}")
        data = path.read_bytes()
    elif isinstance(pdf_input, bytes):
        data = pdf_input
    else:  # pragma: no cover - defensive
        raise TypeError(f"pdf_input must be bytes/Path/str, got {type(pdf_input).__name__}")

    if not data:
        raise ValueError("Empty PDF data")

    try:
        pdf = pdfium.PdfDocument(data)
    except Exception as exc:  # pypdfium2 raises pdfium-specific errors
        raise ValueError(f"Could not parse PDF: {exc}") from exc

    scale = _scale_for_dpi(dpi)
    n_pages = len(pdf)
    if max_pages is not None:
        n_pages = min(n_pages, max_pages)

    out: list[RenderedPage] = []
    for i in range(n_pages):
        page = pdf[i]
        # pypdfium2 returns a PIL.Image-compatible object via .render(scale=...)
        bitmap = page.render(scale=scale)
        pil_image = bitmap.to_pil()  # PIL.Image.Image

        buffer = BytesIO()
        pil_image.save(buffer, format="PNG", optimize=True)
        png_bytes = buffer.getvalue()

        out.append(
            RenderedPage(
                page_number=i + 1,
                png_bytes=png_bytes,
                width_px=pil_image.width,
                height_px=pil_image.height,
            )
        )
        # Free image memory promptly — these are 2-5 MB each and we never
        # want them sticking around longer than necessary.
        pil_image.close()
        page.close()

    pdf.close()
    return out
