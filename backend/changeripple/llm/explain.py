"""Ask for an explanation within limits. Any problem means no explanation, never no report."""

import hashlib
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from changeripple.core.model import AnalysisStatus
from changeripple.core.result import PullRequestResult
from changeripple.core.retry import wait_before_retry
from changeripple.llm.guardrails import Rejected, check, parse
from changeripple.llm.prompt import INSTRUCTIONS, PROMPT_VERSION, user_message
from changeripple.llm.provider import OpenRouter, Provider, ProviderError, ProviderOutageError
from changeripple.llm.schema import Audit, Explanation, Facts, Outcome, Problem

ATTEMPTS = 2


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    provider: str = "openrouter"
    model: str = ""
    key: str = field(default="", repr=False)
    allowed_models: tuple[str, ...] = ()
    run_limit_usd: float = 0.1
    timeout_seconds: float = 60


class SettingsError(Exception):
    pass


def read_settings(values: Mapping[str, str]) -> Settings:
    def number(name: str, default: float) -> float:
        try:
            found = float(values.get(name) or default)
        except ValueError:
            raise SettingsError(f"{name} must be a number") from None
        if not 0 < found < 1000:
            raise SettingsError(f"{name} is out of range")
        return found

    allowed = values.get("LLM_ALLOWED_MODELS", "").replace(",", " ").split()
    return Settings(
        enabled=values.get("LLM_ENABLED", "").strip().lower() == "true",
        provider=values.get("LLM_PROVIDER") or "openrouter",
        model=values.get("LLM_MODEL", "").strip(),
        key=values.get("LLM_API_KEY", "").strip(),
        allowed_models=tuple(allowed),
        run_limit_usd=number("LLM_RUN_LIMIT_USD", 0.1),
        timeout_seconds=number("LLM_TIMEOUT_SECONDS", 60),
    )


def _connect(settings: Settings) -> Provider:
    return OpenRouter(settings.key, settings.model, settings.timeout_seconds)


def _setup_problem(settings: Settings) -> Problem | None:
    if not settings.key:
        return Problem.NO_KEY
    if not settings.model or settings.provider != "openrouter":
        return Problem.SETTINGS
    return None if settings.model in settings.allowed_models else Problem.MODEL


def explain(
    result: PullRequestResult,
    read: Callable[[], Settings],
    connect: Callable[[Settings], Provider] = _connect,
) -> Outcome:
    """`read` is called before every request, so switching AI off stops the next one."""

    def outcome(problem: Problem | None = None, audit: Audit | None = None) -> Outcome:
        return Outcome(
            head=result.head,
            number=result.number,
            status="failed" if problem else "off",
            problem=problem,
            audit=audit,
        )

    try:
        first = read()
    except SettingsError:
        return outcome(Problem.SETTINGS)
    facts = result.facts
    if not first.enabled or result.analysis.status is not AnalysisStatus.ASSESSED:
        return outcome()
    if facts is None:
        return outcome(Problem.INPUT)
    if problem := _setup_problem(first):
        return outcome(problem)

    message = user_message(facts)
    started = time.monotonic()
    tokens_in = tokens_out = attempts = 0
    cost = 0.0
    model = first.model
    answer: Explanation | None = None
    problem = None
    for attempt in range(ATTEMPTS):
        settings = read()
        if not settings.enabled:
            return outcome()
        attempts += 1
        try:
            reply = connect(settings).complete(
                INSTRUCTIONS, message, settings.run_limit_usd / ATTEMPTS
            )
        except ProviderOutageError as outage:
            problem = Problem.PROVIDER
            if attempt + 1 < ATTEMPTS and wait_before_retry(outage, attempt):
                continue
            break
        except ProviderError:
            problem = Problem.PROVIDER
            break
        model = reply.model
        tokens_in += reply.input_tokens
        tokens_out += reply.output_tokens
        cost += reply.cost_usd
        try:
            answer, problem = check(parse(reply.content), facts), None
            break
        except Rejected as rejected:
            problem = rejected.problem
            # Only a broken format is worth a second try. The rest is the model's opinion.
            if problem is not Problem.INVALID:
                break
    audit = Audit(
        model=model,
        prompt_version=PROMPT_VERSION,
        input_hash=hashlib.sha256((INSTRUCTIONS + message).encode()).hexdigest(),
        result=problem.name.lower() if problem else "explained",
        attempts=attempts,
        input_tokens=tokens_in,
        output_tokens=tokens_out,
        cost_usd=cost,
        seconds=round(time.monotonic() - started, 1),
    )
    if answer is None:
        return outcome(problem, audit)
    return Outcome(
        head=result.head, number=result.number, status="explained", explanation=answer, audit=audit
    )


def confirm(outcome: Outcome, facts: Facts) -> Outcome:
    """Repeat the checks on an answer that comes from another job."""
    if outcome.status != "explained" or outcome.explanation is None:
        return outcome
    try:
        return outcome.model_copy(update={"explanation": check(outcome.explanation, facts)})
    except Rejected as rejected:
        changes = {"status": "failed", "problem": rejected.problem, "explanation": None}
        return outcome.model_copy(update=changes)
