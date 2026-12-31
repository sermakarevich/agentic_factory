from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LineType(StrEnum):
    SESSION = "session"
    MESSAGE_END = "message_end"
    COMPACTION_END = "compaction_end"
    AGENT_SETTLED = "agent_settled"


class Role(StrEnum):
    """`message.role` of a `message_end` line. Others (system, user, custom
    extension roles) carry nothing the factory counts."""

    ASSISTANT = "assistant"
    TOOL_RESULT = "toolResult"


class StopReason(StrEnum):
    """`message.stopReason` of an assistant message."""

    STOP = "stop"
    TOOL_USE = "toolUse"
    LENGTH = "length"
    ERROR = "error"
    ABORTED = "aborted"


# Line types that say nothing the factory counts: lifecycle chatter, the
# streaming deltas `message_end` replaces, the tool execution events the
# toolResult message repeats in full, and pi's own retry/compaction notices
# (a compaction that lands is reported by its `compaction_end`).
IGNORED_TYPES = frozenset(
    {
        "agent_start",
        "agent_end",
        "turn_start",
        "turn_end",
        "message_start",
        "message_update",
        "tool_execution_start",
        "tool_execution_update",
        "tool_execution_end",
        "compaction_start",
        "auto_retry_start",
        "auto_retry_end",
        "summarization_retry_scheduled",
        "summarization_retry_attempt_start",
        "summarization_retry_finished",
        "queue_update",
        "entry_appended",
        "session_info_changed",
        "thinking_level_changed",
    }
)


class Cost(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    input: float = 0.0
    output: float = 0.0
    cache_read: float = Field(default=0.0, alias="cacheRead")
    cache_write: float = Field(default=0.0, alias="cacheWrite")
    total: float = 0.0


class Usage(BaseModel):
    """One assistant turn's usage. `reasoning` is already in `output`."""

    model_config = ConfigDict(populate_by_name=True)

    input: int = 0
    output: int = 0
    cache_read: int = Field(default=0, alias="cacheRead")
    cache_write: int = Field(default=0, alias="cacheWrite")
    total_tokens: int = Field(default=0, alias="totalTokens")
    cost: Cost = Field(default_factory=Cost)


class Block(BaseModel):
    """One content block of a message: text, thinking (not code), an image,
    or a tool call (`id`, `name`, `arguments`)."""

    type: str
    text: str = ""
    id: str = ""
    name: str = ""
    arguments: dict[str, Any] = Field(default_factory=dict)


class Message(BaseModel):
    """The `message` of a `message_end` line; the authoritative final form."""

    model_config = ConfigDict(populate_by_name=True)

    role: str
    content: str | list[Block] = ""  # system: "", user/assistant/toolResult: blocks
    timestamp: int | None = Field(default=None, description="Unix milliseconds.")
    stop_reason: str = Field(default="", alias="stopReason")  # assistant
    error_message: str = Field(default="", alias="errorMessage")  # assistant
    tool_call_id: str = Field(default="", alias="toolCallId")  # toolResult
    tool_name: str = Field(default="", alias="toolName")  # toolResult
    is_error: bool = Field(default=False, alias="isError")  # toolResult
    usage: Usage | None = None  # assistant

    @property
    def at(self) -> datetime | None:
        if self.timestamp is None:
            return None
        return datetime.fromtimestamp(self.timestamp / 1000, tz=UTC)

    @property
    def blocks(self) -> list[Block]:
        if isinstance(self.content, str):
            return [Block(type="text", text=self.content)] if self.content else []
        return self.content

    @property
    def text(self) -> str:
        return "".join(b.text for b in self.blocks if b.type == "text")


class CompactionResult(BaseModel):
    """`result` of a `compaction_end` line: the summary pi wrote and what the
    summarization call used."""

    model_config = ConfigDict(populate_by_name=True)

    tokens_before: int = Field(default=0, alias="tokensBefore")
    estimated_tokens_after: int = Field(default=0, alias="estimatedTokensAfter")
    usage: Usage | None = None


class Line(BaseModel):
    """One JSON object of `pi -p --mode json` (pi 1.12.0).

    The first line names the session (`session`). `agent_start`/`turn_start`
    open an agent run and a turn; `message_start`/`message_update` stream an
    assistant message that `message_end` then holds in full (system, user,
    assistant and toolResult messages all end this way). `tool_execution_*`
    mirrors the same calls and results. `agent_end` closes one low-level run
    that automatic retry or compaction recovery may still follow, so
    `agent_settled` is the line that means pi will not continue.
    """

    model_config = ConfigDict(populate_by_name=True)

    type: str
    id: str = ""  # session
    timestamp: str | None = Field(default=None, description="ISO 8601, on session only.")
    message: Message | None = None  # message_end
    aborted: bool = False  # agent_settled, compaction_end
    result: CompactionResult | None = None  # compaction_end
    error_message: str = Field(default="", alias="errorMessage")  # compaction_end
