"""Bounded retry with exponential backoff and full jitter, for local I/O (retrieval, storage).

Not used for Claude API calls: the Anthropic SDK already retries those with backoff and jitter,
and a second layer would multiply the attempts."""
import random
import time
from typing import Callable


def retry_call(fn: Callable, *, attempts: int = 3, base: float = 0.2, cap: float = 2.0,
               retry_on: tuple = (Exception,), sleep: Callable[[float], None] = time.sleep,
               rng: Callable[[], float] = random.random, on_retry: Callable | None = None):
    """Call fn(); on a `retry_on` exception wait rng() * min(cap, base * 2**n) and try again.
    The last exception is re-raised after `attempts` tries. Other exceptions are not retried."""
    for n in range(attempts):
        try:
            return fn()
        except retry_on as e:
            if n == attempts - 1:
                raise
            delay = rng() * min(cap, base * 2 ** n)
            if on_retry:
                on_retry(n + 1, e, delay)
            sleep(delay)
