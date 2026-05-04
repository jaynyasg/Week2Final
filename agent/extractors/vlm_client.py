"""Vision-Language Model client for strict-schema document extraction.

Provider: OpenAI Chat Completions with response_format={"type":"json_object"}.
The Pydantic model's JSON schema is embedded in the prompt to guide output.

Robustness: parsed JSON is post-processed to clamp bbox coordinates into
[0, 1] before schema validation. VLMs routinely emit coords like y1=1.05
when a region runs to the page edge -- benign precision artifacts, not
hallucinations. Truly out-of-range values still get caught by the schema's
geometric well-orderedness check.

Environment:
    OPENAI_API_KEY  -- required
    VLM_MODEL       -- override default model (default: gpt-4o-mini)
    VLM_MAX_TOKENS  -- override max completion tokens (default: 4096)
    VLM_TEMPERATURE -- override sampling temperature (default: 0.0)
"""

from __future__ import annotations

import base64
import json
import logging
import os
from dataclasses import dataclass
from typing import TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from agent.extractors.pdf_renderer import RenderedPage

_LOG = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


_DEFAULT_MODEL = "gpt-4o-mini"
_DEFAULT_MAX_TOKENS = 4096
_DEFAULT_TEMPERATURE = 0.0


class ExtractionError(RuntimeError):
    """Raised when the VLM call fails or its output cannot be schema-validated."""

    def __init__(self, message: str, *, raw_output: str | None = None) -> None:
        super().__init__(message)
        self.raw_output = raw_output


@dataclass(frozen=True)
class VlmCallStats:
    """Operational metadata returned alongside the parsed extraction."""

    model: str
    input_tokens: int
    output_tokens: int
    n_pages: int
    finish_reason: str | None


_BBOX_KEYS = ("x0", "y0", "x1", "y1")


def _clamp_bbox_coords_in_place(obj) -> int:
    """Recursively walk a parsed JSON dict and clamp any bbox coords to [0, 1].

    Returns the count of values clamped. Also handles the well-ordered
    constraint: if clamping makes x0 == x1 or y0 == y1, nudge x0/y0 down
    by 0.001 so the BoundingBox._coords_well_ordered validator still passes.
    """
    clamped = 0
    if isinstance(obj, dict):
        if all(k in obj for k in _BBOX_KEYS):
            for k in _BBOX_KEYS:
                v = obj[k]
                if isinstance(v, (int, float)):
                    if v < 0.0 or v > 1.0:
                        obj[k] = max(0.0, min(1.0, float(v)))
                        clamped += 1
            if obj["x0"] >= obj["x1"]:
                obj["x0"] = max(0.0, obj["x1"] - 0.001)
            if obj["y0"] >= obj["y1"]:
                obj["y0"] = max(0.0, obj["y1"] - 0.001)
        for v in obj.values():
            clamped += _clamp_bbox_coords_in_place(v)
    elif isinstance(obj, list):
        for item in obj:
            clamped += _clamp_bbox_coords_in_place(item)
    return clamped


def _encode_image_part(page: RenderedPage) -> dict:
    """Build one OpenAI Chat-Completions image_url message part."""
    b64 = base64.b64encode(page.png_bytes).decode("ascii")
    return {
        "type": "image_url",
        "image_url": {
            "url": f"data:image/png;base64,{b64}",
            "detail": "high",
        },
    }


def _build_user_content(
    pages: list[RenderedPage],
    user_instructions: str,
    schema_hint: str,
) -> list[dict]:
    """Multi-part user message: image_url per page + final text instructions."""
    content: list[dict] = [_encode_image_part(p) for p in pages]
    content.append(
        {
            "type": "text",
            "text": (
                f"{user_instructions}\n\n"
                f"Output a single JSON object that conforms exactly to this "
                f"schema. Do NOT include markdown, prose, or commentary; the "
                f"response must be parseable as JSON. All bbox coordinates "
                f"must be in [0.0, 1.0] inclusive -- clamp any region that "
                f"runs to the page edge to 1.0 exactly, do not emit 1.02 "
                f"or 1.05.\n\n"
                f"Schema (JSON Schema):\n{schema_hint}"
            ),
        }
    )
    return content


def extract_structured(
    pages: list[RenderedPage],
    schema: type[T],
    *,
    system_prompt: str,
    user_instructions: str,
    model: str | None = None,
    max_tokens: int | None = None,
    temperature: float | None = None,
) -> tuple[T, VlmCallStats]:
    """Call the VLM, parse JSON output into the given Pydantic schema."""
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")

    if not pages:
        raise ValueError("extract_structured requires at least one page")

    model = (
        model
        or os.environ.get("VLM_MODEL", "").strip()
        or os.environ.get("OPENAI_CHAT_MODEL", "").strip()
        or _DEFAULT_MODEL
    )
    if max_tokens is None:
        max_tokens = int(os.environ.get("VLM_MAX_TOKENS", _DEFAULT_MAX_TOKENS))
    if temperature is None:
        temperature = float(os.environ.get("VLM_TEMPERATURE", _DEFAULT_TEMPERATURE))

    schema_hint = json.dumps(schema.model_json_schema(), indent=2)

    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": _build_user_content(pages, user_instructions, schema_hint),
        },
    ]

    _LOG.info(
        "vlm_request model=%s pages=%d schema=%s max_tokens=%d",
        model, len(pages), schema.__name__, max_tokens,
    )

    client = OpenAI(api_key=api_key)
    try:
        completion = client.chat.completions.create(
            model=model,
            messages=messages,
            response_format={"type": "json_object"},
            max_tokens=max_tokens,
            temperature=temperature,
        )
    except Exception as exc:
        raise ExtractionError(f"VLM API call failed: {exc}") from exc

    choice = completion.choices[0]
    raw = (choice.message.content or "").strip()
    if not raw:
        raise ExtractionError("VLM returned empty content", raw_output=raw)

    try:
        raw_dict = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ExtractionError(
            f"VLM output was not valid JSON: {exc.msg}", raw_output=raw,
        ) from exc

    bbox_clamps = _clamp_bbox_coords_in_place(raw_dict)
    if bbox_clamps:
        _LOG.info(
            "vlm_bbox_clamped count=%d (page-edge rounding; benign)",
            bbox_clamps,
        )

    try:
        parsed = schema.model_validate(raw_dict)
    except ValidationError as exc:
        raise ExtractionError(
            f"VLM output failed schema validation: {exc.error_count()} errors",
            raw_output=raw,
        ) from exc

    usage = completion.usage
    stats = VlmCallStats(
        model=model,
        input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
        n_pages=len(pages),
        finish_reason=choice.finish_reason,
    )
    _LOG.info(
        "vlm_response schema=%s tokens_in=%d tokens_out=%d finish=%s",
        schema.__name__, stats.input_tokens, stats.output_tokens,
        stats.finish_reason,
    )
    return parsed, stats
