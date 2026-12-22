from factory_settings.table import Table


class DecisionTreeSettings(Table):
    provider: str
    models: list[str]
    variations: int
    executions: int
    max_trees: int
    rare_share: float
    output_root: str
    merge_attempts: int


class LlmSettings(Table):
    provider: str
    model: str
    timeout_sec: int


class CoderSettings(Table):
    timeout_sec: int
    stall_sec: int


class Settings(Table):
    decision_tree: DecisionTreeSettings
    rephraser: LlmSettings
    merger: LlmSettings
    tree: CoderSettings
    checker: CoderSettings
