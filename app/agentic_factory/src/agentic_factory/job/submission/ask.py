from factory_store.store import Store
from pydantic import BaseModel, Field

from agentic_factory.job.coders.harness import Harness
from agentic_factory.job.contract import Job
from agentic_factory.job.submission.contract import Schema
from agentic_factory.job.submission.prompt import command_prefix, submit_command, wrap_prompt


class AskedJob(BaseModel):
    """A job as the coder is asked it, and the command it submits with."""

    job: Job = Field(description="The prompt with the submit request, the command allowed.")
    command: str = Field(description="The shell command or MCP tool that submits the result.")


async def ask_for_submission(
    store: Store, job: Job, schema: Schema, af: str, harness: Harness
) -> AskedJob:
    """The submission schema (`submission_schema`) saved under the job's
    session, which must exist already, and the job asked to submit with
    `af`. What an earlier job in the session submitted is forgotten first, so
    it is never read as this job's. The caller picks the job's harness
    (`harness_for`)."""
    await store.forget_submission(job.session_id)
    await store.save_output_schema(job.session_id, schema)
    return asked_job(job, schema, af, harness)


def asked_job(job: Job, schema: Schema, af: str, harness: Harness) -> AskedJob:
    """The job with the submit request in its prompt and, when it restricts
    its tools, the submit command allowed by its coder's rule."""
    if harness.submission_tool:
        command = harness.submission_tool
        prompt = wrap_prompt(job.prompt, schema, command, tool=True)
        updated = job.model_copy(update={"prompt": prompt, "submit_with_tool": True})
    else:
        command = submit_command(af, job.session_id)
        tools = harness.tools_with_command(job.tools, command_prefix(af))
        prompt = wrap_prompt(job.prompt, schema, command)
        updated = job.model_copy(update={"prompt": prompt, "tools": tools})
    return AskedJob(job=updated, command=command)
