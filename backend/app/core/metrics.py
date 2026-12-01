"""Misure di una singola domanda: tempo e token per fase, ricerche trovate nella cache.

Chi vuole misurare crea un `Metrics`, lo passa a `answer_question(..., metrics=m)` e lo legge dopo.
Senza, ogni funzione ne usa uno vuoto: il comportamento non cambia.
"""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Metrics:
    stages_ms: dict[str, float] = field(default_factory=dict)
    tokens: dict[str, dict[str, int]] = field(default_factory=dict)   # fase -> {"input": n, "output": n}
    cache_hits: int = 0      # query il cui embedding era gia' in Redis
    cache_misses: int = 0    # query il cui embedding e' stato calcolato
    expansion_cached: bool = False   # le riformulazioni della domanda venivano da Redis
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)  # guardrails in un thread

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        """Cronometra un blocco. Piu' blocchi con lo stesso nome si sommano."""
        started = time.perf_counter()
        try:
            yield
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            with self._lock:
                self.stages_ms[name] = self.stages_ms.get(name, 0.0) + elapsed

    def add_tokens(self, stage: str, input_tokens: int | None, output_tokens: int | None = 0) -> None:
        with self._lock:
            used = self.tokens.setdefault(stage, {"input": 0, "output": 0})
            used["input"] += int(input_tokens or 0)
            used["output"] += int(output_tokens or 0)

    def add_response(self, stage: str, response: Any) -> None:
        """Token di una risposta del client OpenAI (chat o embeddings)."""
        usage = getattr(response, "usage", None)
        if usage is not None:
            self.add_tokens(stage, getattr(usage, "prompt_tokens", 0), getattr(usage, "completion_tokens", 0))

    def total_tokens(self) -> dict[str, int]:
        return {
            "input": sum(t["input"] for t in self.tokens.values()),
            "output": sum(t["output"] for t in self.tokens.values()),
        }
