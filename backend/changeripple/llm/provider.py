"""Call a model. Each provider is one class with one method."""

import json
import time
from dataclasses import dataclass
from http.client import HTTPException, HTTPResponse
from typing import Any, Protocol
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from changeripple.core.retry import TemporaryError, asked_wait, is_temporary
from changeripple.llm.schema import answer_schema

MAX_OUTPUT_TOKENS = 4_000
_OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
_MAX_ANSWER_BYTES = 1_000_000


class ProviderError(Exception):
    """Never carries the provider's message, which could repeat the prompt."""


class ProviderOutageError(ProviderError, TemporaryError):
    """The provider is busy or can't be reached."""


@dataclass(frozen=True)
class Answer:
    content: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float


class Provider(Protocol):
    def complete(self, instructions: str, message: str, budget_usd: float) -> Answer: ...


def price_limit(request_bytes: int, budget_usd: float) -> dict[str, float]:
    """The highest prices, in dollars per million tokens, that keep one call within budget.

    A token is never shorter than one byte, so this holds even for text made to be expensive.
    Output is allowed five times the price of input, which is the usual ratio.
    """
    tokens = request_bytes + 5 * MAX_OUTPUT_TOKENS
    price = budget_usd / tokens * 1_000_000
    return {"prompt": round(price, 4), "completion": round(5 * price, 4), "request": 0}


def _read(response: HTTPResponse, deadline: float) -> bytes:
    """The socket's own limit is per read, so a slow drip needs a total limit as well."""
    found = b""
    while part := response.read1(65_536):
        found += part
        if len(found) > _MAX_ANSWER_BYTES or time.monotonic() > deadline:
            raise ProviderError
    return found


class OpenRouter:
    def __init__(self, key: str, model: str, timeout: float) -> None:
        self._key = key
        self._model = model
        self._timeout = timeout

    def request(self, instructions: str, message: str, budget_usd: float) -> dict[str, Any]:
        content: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": message},
            ],
            "max_tokens": MAX_OUTPUT_TOKENS,
            # Thinking counts as output, and could otherwise use up the whole answer.
            "reasoning": {"effort": "low"},
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "explanation", "strict": True, "schema": answer_schema()},
            },
            # Only hosts that don't store or train on the data. No other model is ever named,
            # so there is no silent change of model.
            "provider": {"data_collection": "deny", "require_parameters": True},
        }
        size = len(json.dumps(content, ensure_ascii=False).encode())
        content["provider"]["max_price"] = price_limit(size, budget_usd)
        return content

    def complete(self, instructions: str, message: str, budget_usd: float) -> Answer:
        request = Request(
            _OPENROUTER,
            data=json.dumps(self.request(instructions, message, budget_usd)).encode(),
            headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._timeout) as response:  # noqa: S310
                data = json.loads(_read(response, time.monotonic() + self._timeout))
            # OpenRouter can also report its host's outage inside a normal answer.
            code = (data.get("error") or {}).get("code")
            if isinstance(code, int) and is_temporary(code, {}):
                raise ProviderOutageError
            usage = data.get("usage") or {}
            return Answer(
                content=str(data["choices"][0]["message"]["content"] or ""),
                model=str(data.get("model", self._model)),
                input_tokens=int(usage.get("prompt_tokens") or 0),
                output_tokens=int(usage.get("completion_tokens") or 0),
                cost_usd=float(usage.get("cost") or 0),
            )
        except HTTPError as error:
            headers = {k.lower(): v for k, v in error.headers.items()}
            if is_temporary(error.code, headers):
                raise ProviderOutageError(wait=asked_wait(headers)) from None
            raise ProviderError from None
        except OSError, HTTPException:
            raise ProviderOutageError from None
        except (
            ValueError, KeyError, IndexError, TypeError, AttributeError
        ):  # fmt: skip
            raise ProviderError from None
