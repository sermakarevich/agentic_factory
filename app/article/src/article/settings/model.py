from factory_settings.table import Table


class ArticleSettings(Table):
    media: str
    rules: str
    teaching_rules: str
    example: str
    candidates_min: int
    candidates_max: int
    abstract_chars: int
    materials_per_section: int
    materials_per_explain: int
    min_relevance: float


class CoderSettings(Table):
    provider: str
    model: str
    timeout_sec: int
    stall_sec: int


class Settings(Table):
    article: ArticleSettings
    structurer: CoderSettings
    researcher: CoderSettings
    linker: CoderSettings
    writer: CoderSettings
