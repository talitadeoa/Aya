"""Per-model pricing for local cost accounting (USD per 1M tokens).

Numbers follow the published list prices as of the build date. Unknown models
fall back to a conservative estimate so usage never silently reads as $0.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float = 0.0  # per 1M; defaults to input/10 above if omitted
    cache_write: float = 0.0


# Anthropic first-party rates.
ANTHROPIC: dict[str, Price] = {
    "claude-opus-5-5": Price(4.00, 20.00, 0.20, 5.00),
    "claude-opus-5": Price(5.00, 25.00, 0.25, 6.25),
    "claude-opus-4-8": Price(5.00, 25.00, 0.25, 6.25),
    "claude-opus-4-7": Price(5.00, 25.00, 0.25, 6.25),
    "claude-sonnet-5-5": Price(2.00, 10.00, 0.10, 2.50),
    "claude-sonnet-5": Price(2.00, 10.00, 0.10, 2.50),
    "claude-sonnet-4-6": Price(3.00, 15.00, 0.30, 3.75),
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125),
    "claude-haiku-4-5": Price(1.00, 5.00, 0.10, 1.25),
    "claude-fable-5-2": Price(8.00, 40.00, 0.20, 10.00),
    "claude-fable-5-1": Price(10.00, 50.00, 0.25, 12.50),
    "claude-fable-5": Price(10.00, 50.00, 0.25, 12.50),
}

# Third-party providers: only models that are usually wired up. Costs are
# estimates from public list prices; users should confirm in their dashboard.
OTHER: dict[str, dict[str, Price]] = {
    "openai": {
        "gpt-5.1": Price(1.25, 10.00, 0.125, 1.25),
        "gpt-5-mini": Price(0.25, 2.00, 0.025, 0.25),
        "gpt-4.1": Price(2.00, 8.00, 0.50, 2.00),
        "gpt-4.1-mini": Price(0.40, 1.60, 0.10, 0.40),
        "o4-mini": Price(1.10, 4.40, 0.275, 1.10),
    },
    "google": {
        "gemini-2.5-pro": Price(1.25, 10.00, 0.31, 1.25),
        "gemini-2.5-flash": Price(0.30, 2.50, 0.075, 0.30),
    },
    "openrouter": {
        "anthropic/claude-opus-5-5": ANTHROPIC["claude-opus-5-5"],
        "anthropic/claude-sonnet-5-5": ANTHROPIC["claude-sonnet-5-5"],
        "anthropic/claude-haiku-5-5": ANTHROPIC["claude-haiku-5-5"],
    },
    "commandcode": {
        "deepseek/deepseek-v4-flash": Price(0.28, 0.42),
        "deepseek/deepseek-v4-pro": Price(0.55, 2.19),
        "glm-5.3": Price(0.60, 2.20),
        "kimi-k3": Price(0.60, 2.50),
    },
    "opencode": {
        "claude-sonnet-4-6": ANTHROPIC["claude-sonnet-4-6"],
        "gpt-6.1-sol": Price(2.00, 10.00),
        "gemini-3.8-flash": Price(0.30, 2.50),
        "deepseek-v4-pro": Price(0.55, 2.19),
        "qwen3.8-max": Price(1.20, 6.00),
        "kimi-k3": Price(0.60, 2.50),
        "glm-5.3": Price(0.60, 2.20),
        "minimax-m3": Price(0.30, 1.20),
    },
    "deepseek": {
        "deepseek-v4-pro": Price(0.55, 2.19),
        "deepseek-flash": Price(0.28, 0.42),
    },
    "mock": {},
}

FALLBACK = Price(3.00, 15.00, 0.30, 3.75)


def price_for(provider: str, model: str) -> Price:
    if provider == "anthropic":
        return ANTHROPIC.get(model) or ANTHROPIC.get(model.split("-2025")[0]) or FALLBACK
    table = OTHER.get(provider, {})
    return table.get(model) or FALLBACK


def cost_usd(
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    p = price_for(provider, model)
    return round(
        (
            input_tokens * p.input
            + output_tokens * p.output
            + cache_read_tokens * p.cache_read
            + cache_write_tokens * p.cache_write
        )
        / 1_000_000,
        8,
    )
