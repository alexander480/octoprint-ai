"""Token totals and estimated USD at published standard OpenAI API rates."""

import re
from threading import Lock

# USD per million tokens, in input / cached input / output order.
# https://developers.openai.com/api/docs/pricing
RATES = {
    "gpt-6.3-astra": ((8, 0.40, 40), (16, 0.80, 60)),
    "gpt-6.2-sol": ((2, 0.10, 10), (4, 0.20, 15)),
    "gpt-6.1-terra": ((1, 0.05, 5), (2, 0.10, 7.50)),
    "gpt-6-luna": ((0.10, 0.01, 0.50), (0.20, 0.02, 0.75)),
}
LONG_CONTEXT = 272_000
# Saving input to the 30-minute cache, the default, costs this much more than plain input.
CACHE_WRITE = 1.25
SNAPSHOT = re.compile(r"-\d{4}-\d{2}-\d{2}$")


class GenerationUsage:
    def __init__(self):
        self._lock = Lock()
        self._responses = []

    def record(self, model, usage):
        with self._lock:
            self._responses.append((model, usage))

    def summary(self):
        with self._lock:
            responses = list(self._responses)
        cost = 0
        input_tokens = output_tokens = counted = 0
        priced = True
        for model, usage in responses:
            usage = usage if isinstance(usage, dict) else {}
            incoming, outgoing = usage.get("input_tokens"), usage.get("output_tokens")
            if any(type(count) is not int or count < 0 for count in (incoming, outgoing)):
                priced = False
                continue
            input_tokens += incoming
            output_tokens += outgoing
            counted += 1
            rates = RATES.get(SNAPSHOT.sub("", model))
            details = usage.get("input_tokens_details") or {}
            cached, written = details.get("cached_tokens", 0), details.get("cache_write_tokens", 0)
            if (
                not rates
                or any(type(count) is not int or count < 0 for count in (cached, written))
                or cached + written > incoming
            ):
                priced = False
                continue
            standard, discounted, output = rates[incoming > LONG_CONTEXT]
            plain = incoming - cached - written + written * CACHE_WRITE
            cost += (plain * standard + cached * discounted + outgoing * output) / 1_000_000
        return {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "responses": len(responses),
            "complete": counted == len(responses),
            "estimated_usd": round(cost, 8) if responses and priced else None,
        }
