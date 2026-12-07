"""LLM price table (USD per million tokens) used for the "cost per question" metric."""

from __future__ import annotations

# model id -> (input $/MTok, output $/MTok)
PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}
FREE_PROVIDERS = {"demo", "ollama"}


def price_for(provider: str, model: str) -> tuple[float, float] | None:
    """(input, output) $/MTok, (0, 0) for local/offline providers, None if the model is unknown.

    Dated or suffixed ids (``claude-opus-5-5-20261001``) resolve to the longest matching prefix."""
    if (provider or "").lower() in FREE_PROVIDERS:
        return (0.0, 0.0)
    model = (model or "").lower()
    if model in PRICES:
        return PRICES[model]
    best = max((k for k in PRICES if model.startswith(k)), key=len, default=None)
    return PRICES[best] if best else None


def cost_usd(provider: str, model: str, input_tokens: int, output_tokens: int) -> float | None:
    price = price_for(provider, model)
    if price is None:
        return None
    pin, pout = price
    return (input_tokens * pin + output_tokens * pout) / 1_000_000
