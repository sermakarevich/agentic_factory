from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class LineType(StrEnum):
    INIT = "init"
    STEP_UPDATE = "step_update"
    RESULT = "result"


class StepType(StrEnum):
    """`step_update.step_type`. Others (user input, system messages) are ignored."""

    AGENT_RESPONSE = "agent_response"
    TOOL = "tool"
    SUBAGENT = "subagent"
    CHECKPOINT = "checkpoint"
    USER_INPUT = "user_input"
    SYSTEM_MESSAGE = "system_message"
    ERROR_MESSAGE = "error_message"


class StepState(StrEnum):
    """`step_update.state`."""

    ACTIVE = "ACTIVE"
    DONE = "DONE"
    ERROR = "ERROR"


class Usage(BaseModel):
    """One step's usage. Output already contains the thinking tokens, and
    input excludes the cached ones."""

    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    total_tokens: int = 0


class ToolError(BaseModel):
    type: str = ""
    message: str = ""


class ToolInfo(BaseModel):
    """`step_update.tool_info` of a tool step: its parameters, then on the
    ending line its `output`, or its `error` when the call failed."""

    name: str = ""
    parameters: dict[str, Any] = Field(default_factory=dict)
    output: str = ""
    error: ToolError | str | None = None


class StepUpdate(BaseModel):
    """One step of a conversation. Which fields are set depends on `step_type`:
    an `agent_response` carries `text_delta` pieces and, on its DONE line, its
    usage; a tool step carries `tool_name` and `tool_info` (a `subagent` step
    carries `subagent_info` instead); a `checkpoint` carries its usage."""

    conversation_id: str = ""
    step_index: int = 0
    state: str = ""
    step_type: str = ""
    text_delta: str = ""
    duration_seconds: float | None = None
    usage: Usage | None = None
    tool_name: str = ""
    tool_info: ToolInfo | None = None
    subagent_info: dict[str, Any] = Field(default_factory=dict)


class Result(BaseModel):
    """`result` of a run: its status, and on failure its error text. Its usage
    counts the whole conversation, earlier tries too, so it is not the totals
    of this run (the harness sums this run's steps instead)."""

    conversation_id: str = ""
    status: str = ""
    response: str = ""
    error: str = ""
    duration_seconds: float = 0.0
    num_turns: int = 0
    usage: Usage | None = None
    finished_reason: str = ""


class Line(BaseModel):
    """One JSON object of `agy --output-format stream-json`: an `init` line
    naming the conversation, one `step_update` per step of it, and a `result`
    closing the run. Lines carry no time."""

    event: str
    conversation_id: str = ""  # init
    init: dict[str, Any] | None = None  # init
    step_update: StepUpdate | None = None  # step_update
    result: Result | None = None  # result
