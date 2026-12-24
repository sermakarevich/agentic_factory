from factory_settings.table import Table
from pydantic import Field


class RandomForestSettings(Table):
    provider: str
    models: list[str]
    variations: int
    executions: int
    max_trees: int
    rare_share: float
    output_root: str
    merge_attempts: int = Field(ge=1)


class LlmSettings(Table):
    provider: str
    model: str
    timeout_sec: int


class CoderSettings(Table):
    timeout_sec: int
    stall_sec: int


class CheckerSettings(CoderSettings):
    max_items: int = Field(ge=1)


class Settings(Table):
    random_forest: RandomForestSettings
    rephraser: LlmSettings
    merger: LlmSettings
    tree: CoderSettings
    checker: CheckerSettings
