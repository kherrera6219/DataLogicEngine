"""Provider measurements shared by the gateway and governed execution."""

from typing import Any


def provider_usage(
    source: Any, incoming: str, outgoing: str, total: str = "total_tokens"
) -> dict[str, int]:
    usage = {}
    for key, field in (
        ("prompt_tokens", incoming),
        ("completion_tokens", outgoing),
        ("total_tokens", total),
    ):
        value = getattr(source, field, None)
        if type(value) is int and value >= 0:
            usage[key] = value
    if "prompt_tokens" in usage and "completion_tokens" in usage:
        usage.setdefault(
            "total_tokens", usage["prompt_tokens"] + usage["completion_tokens"]
        )
    return usage


def measured_tokens(usage: dict[str, Any]) -> tuple[int | None, int | None]:
    def count(key: str) -> int | None:
        value = usage.get(key)
        return value if type(value) is int and value >= 0 else None

    return count("prompt_tokens"), count("completion_tokens")
