from pathlib import Path

from agentic_factory.settings.load import settings
from agentic_factory.step.llm.client import LlmClient
from agentic_factory.step.llm.contract import LlmCall


def with_default_model(call: LlmCall, client: LlmClient) -> LlmCall:
    """The call with the model it will run: its own, or the client's default."""
    if call.model:
        return call
    return call.model_copy(update={"model": client.default_model})


def workdir_of(call: LlmCall) -> str:
    """Where the CLI runs: the call's folder, or the step's own, made when
    missing and kept empty so no project file is read into the call."""
    folder = Path(call.workdir or settings.step.llm.workdir).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    return str(folder)
