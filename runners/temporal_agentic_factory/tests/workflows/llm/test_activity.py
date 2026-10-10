from datetime import UTC, datetime, timedelta

import pytest
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from agentic_factory.callback import Callback
from agentic_factory.failure import BadOutput, RateLimited
from agentic_factory.step.llm.client import LlmClient, LlmReply
from agentic_factory.step.llm.contract import LlmCall, LlmResult
from temporal_agentic_factory.workflows.llm import activity

CALL = LlmCall(prompt="Which language is 'Guten Morgen'?")
RESULT = LlmResult(text="German", model="sonnet")


class StubLlm(LlmClient):
    default_model = "stub"

    async def complete(self, call: LlmCall, workdir: str) -> LlmReply:
        raise AssertionError("the engine is stubbed; the client is never asked")


async def test_the_app_asks_with_the_providers_client(monkeypatch: pytest.MonkeyPatch) -> None:
    given: list[tuple[LlmCall, Callback, LlmClient]] = []

    async def fake_run(call: LlmCall, callback: Callback, client: LlmClient) -> LlmResult:
        given.append((call, callback, client))
        return RESULT

    monkeypatch.setattr(activity, "llm_for", lambda provider: StubLlm())
    monkeypatch.setattr(activity.engine, "run", fake_run)
    found = await ActivityEnvironment().run(activity.llm, CALL)

    assert found == RESULT
    ((call, callback, client),) = given
    assert call == CALL and isinstance(client, StubLlm)
    assert type(callback) is Callback  # events go nowhere: the answer is the result


@pytest.mark.parametrize(
    ("failure", "retried"),
    [(RateLimited(datetime.now(UTC) + timedelta(seconds=30)), True), (BadOutput("no"), True)],
)
async def test_a_failure_becomes_a_typed_error(
    monkeypatch: pytest.MonkeyPatch, failure: Exception, retried: bool
) -> None:
    async def fake_run(call: LlmCall, callback: Callback, client: LlmClient) -> LlmResult:
        raise failure

    monkeypatch.setattr(activity, "llm_for", lambda provider: StubLlm())
    monkeypatch.setattr(activity.engine, "run", fake_run)
    with pytest.raises(ApplicationError) as err:
        await ActivityEnvironment().run(activity.llm, CALL)
    assert err.value.type == type(failure).__name__
    assert err.value.non_retryable is not retried
    if isinstance(failure, RateLimited):
        assert err.value.next_retry_delay is not None
