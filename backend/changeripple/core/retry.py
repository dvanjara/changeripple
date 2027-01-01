"""Try again after short outages, with longer waits each time."""

import time
from collections.abc import Callable, Mapping

# Two more attempts. The job that publishes may only take five minutes.
WAITS = (2.0, 8.0)
# A service may ask for a longer wait. Beyond this it isn't worth holding up the run.
LONGEST_WAIT = 60.0
_BUSY = {408, 429, 500, 502, 503, 504}


class TemporaryError(Exception):
    """The same request may well work in a moment. `wait` is what the service asked for."""

    def __init__(self, message: str = "", wait: float | None = None) -> None:
        super().__init__(message)
        self.wait = wait


def is_temporary(status: int, headers: Mapping[str, str]) -> bool:
    """Whether an HTTP answer means "later" rather than "no"."""
    limited = "retry-after" in headers or headers.get("x-ratelimit-remaining") == "0"
    return status in _BUSY or (status == 403 and limited)


def asked_wait(headers: Mapping[str, str]) -> float | None:
    """The wait in seconds that an answer asks for, if it names one."""
    value = headers.get("retry-after", "")
    if value.isascii() and value.isdigit():
        return float(value)
    reset = headers.get("x-ratelimit-reset", "")
    if headers.get("x-ratelimit-remaining") == "0" and reset.isascii() and reset.isdigit():
        return max(0.0, float(reset) - time.time())
    return None


def wait_before_retry(error: TemporaryError, attempt: int) -> bool:
    """Wait after failed attempt number `attempt`, counted from 0. False means give up now."""
    if attempt >= len(WAITS):
        return False
    wait = max(WAITS[attempt], error.wait or 0)
    if wait > LONGEST_WAIT:
        return False
    time.sleep(wait)
    return True


def retrying[T](action: Callable[[], T]) -> T:
    """Only for actions that do no harm when they run twice."""
    attempt = 0
    while True:
        try:
            return action()
        except TemporaryError as error:
            if not wait_before_retry(error, attempt):
                raise
            attempt += 1
