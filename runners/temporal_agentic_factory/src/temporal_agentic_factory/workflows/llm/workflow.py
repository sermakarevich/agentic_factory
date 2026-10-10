"""For any workflow that asks a model once: the llm activity with its
timeout and retry policy. No workflow of its own; a call is one step
inside a workflow, never the whole of one."""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from agentic_factory.step.llm.contract import LlmCall, LlmResult
    from temporal_agentic_factory.settings.load import settings
    from temporal_agentic_factory.workflows.llm.activity import llm

SUMMARY_CHARS = 80  # of the prompt, shown in the UI as the activity's summary


async def run_llm(call: LlmCall) -> LlmResult:
    """The llm activity, given as long as the call's own timeout plus a
    margin, with the llm activity's retry policy; the UI shows the start
    of the prompt."""
    cfg = settings.llm_activity
    return await workflow.execute_activity(
        llm,
        call,
        start_to_close_timeout=timedelta(seconds=call.timeout_sec + cfg.close_margin_sec),
        retry_policy=RetryPolicy(maximum_attempts=cfg.max_attempts),
        summary=call.prompt[:SUMMARY_CHARS],
    )
