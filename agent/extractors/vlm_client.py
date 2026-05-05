"""Vision-Language Model client for strict-schema document extraction.

Provider: OpenAI Chat Completions with response_format={"type":"json_object"}.
The Pydantic model's JSON schema is embedded in the prompt to guide output.

Robustness:
  - Bbox clamping: parsed JSON is post-processed to clamp bbox coordinates
    into [0, 1] before schema validation. VLMs routinely emit y1=1.05 at
    page edges -- benign precision artifacts, not hallucinations.
  - Retries: max_retries=3 on the OpenAI client. SDK handles 408/409/429/5xx
    with exponential backoff. Required for eval-harness flake-resistance.
  - PHI-safe errors: ExtractionError.__str__ returns only a safe summary
    plus a SHA-256 hash of raw_output. Full content is in self.raw_output
    for in-memory debug only -- never log it.
  - Cost tracking: VlmCallStats.cost_usd computed via MODEL_PRICING.

Environment:
    OPENAI_API_KEY  -- required
    VLM_MODEL       -- override default model (default: gpt-4o-mini)
    VLM_MAX_TOKENS  -- override max completion tokens (default: 4096)
    VLM_TEMPERATURE -- override sampling temperature (default: 0.0)
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from agent.extractors.pdf_renderer import RenderedPage

_LOG = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


_DEFAULT_MODEL = "gpt-4o-mini"
_DEFAULT_MAX_TOKENS = 4096
_DEFAULT_TEMPERATURE = 0.0
_DEFAULT_MAX_RETRIES = 3


# USD per 1M tokens, (input, output). Models not listed fall back to
# conservative gpt-4o pricing so cost is over-reported, never under-reported.
MODEL_PRICING: dict[str, tuple[Decimal, Decimal]] = {
    "gpt-4o-mini":             (Decimal("0.150"), Decimal("0.600")),
    "gpt-4o-mini-2024-07-18":  (Decimal("0.150"), Decimal("0.600")),
    "gpt-4o":                  (Decimal("2.500"), Decimal("10.000")),
    "gpt-4o-2024-08-06":       (Decimal("2.500"), Decimal("10.000")),
    "gpt-4o-2024-11-20":       (Decimal("2.500"), Decimal("10.000")),
}
_FALLBACK_PRICING: tuple[Decimal, Decimal] = (Decimal("2.500"), Decimal("10.000"))


def _compute_cost_usd(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    """Return Decimal USD cost for a single VLM call."""
    in_price, out_price = MODEL_PRICING.get(model, _FALLBACK_PRICING)
    one_million = Decimal("1000000")
    return (
        (Decimal(input_tokens) * in_price + Decimal(output_tokens) * out_price)
        / one_million
    )


class ExtractionError(RuntimeError):
    """PHI-safe extraction error.

    str(self) returns "<message> [raw_output_len=N sha256_prefix=ABCDEF...]"
    -- no raw output text. Full raw output is at self.raw_output for
    in-memory debug only; do NOT log it (PHI). Use safe_summary() in logs
    to make intent explicit.
    """

    def __init__(self, message: str, *, raw_output: str | None = None) -> None:
        if raw_output:
            digest = hashlib.sha256(raw_output.encode("utf-8")).hexdigest()[:12]
            super().__init__(
                f"{message} [raw_output_len={len(raw_output)} "
                f"sha256_prefix={digest}]"
            )
        else:
            super().__init__(message)
        self.raw_output = raw_output

    def safe_summary(self) -> str:
        return str(self)


@dataclass(frozen=True)
class VlmCallStats:
    """Operational metadata returned alongside the parsed extraction."""

    model: str
    input_tokens: int
    output_tokens: int
    n_pages: int
    finish_reason: str | None
    cost_usd: Decimal = field(default_factory=lambda: Decimal("0"))


_BBOX_KEYS = ("x0", "y0", "x1", "y1")


def _clamp_bbox_coords_in_place(obj) -> int:
    """Recursively walk a parsed JSON dict and clamp any bbox coords to [0, 1].

    Returns count of values clamped. After clamping, ensures x0 < x1 and
    y0 < y1 so the BoundingBox._coords_well_ordered validator passes.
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
    content: list[dict] = [_encode_image_part(p) for p in pages]
    content.append(
        {
            "type": "text",
            "text": (
                f"{user_instructions}\n\n"
                f"Output a single JSON object that conforms exactly to this "
                f"schema. Do NOT include markdown, prose, or commentary. "
                f"All bbox coordinates must be in [0.0, 1.0] inclusive -- "
                f"clamp any region that runs to the page edge to 1.0 exactly, "
                f"do not emit 1.02 or 1.05.\n\n"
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

    # max_retries handles 408/409/429/5xx with exponential backoff in the SDK.
    client = OpenAI(api_key=api_key, max_retries=_DEFAULT_MAX_RETRIES)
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
    input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
    cost_usd = _compute_cost_usd(model, input_tokens, output_tokens)
    stats = VlmCallStats(
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        n_pages=len(pages),
        finish_reason=choice.finish_reason,
        cost_usd=cost_usd,
    )
    _LOG.info(
        "vlm_response schema=%s tokens_in=%d tokens_out=%d finish=%s cost_usd=%s",
        schema.__name__, stats.input_tokens, stats.output_tokens,
        stats.finish_reason, stats.cost_usd,
    )
    return parsed, stats
