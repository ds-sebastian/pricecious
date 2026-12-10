from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_serializer,
    field_validator,
    model_validator,
)

from app.notify import mask

# Timestamps are stored as naive or aware UTC; label naive ones so browsers don't read them as local time.
UTCDateTime = Annotated[datetime, AfterValidator(lambda v: v if v.tzinfo else v.replace(tzinfo=UTC))]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
OptionalText = Annotated[str | None, BeforeValidator(lambda v: (v.strip() or None) if isinstance(v, str) else v)]
Currency = Annotated[
    Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None,
    BeforeValidator(lambda v: (v.strip().upper() or None) if isinstance(v, str) else v),
]
ExtractionMode = Literal["auto", "http", "browser", "vision"]


def _validate_crop_box(value: str | None) -> str | None:
    if value is None:
        return None
    parts = [p.strip() for p in value.split(",")]
    if len(parts) != 4:
        raise ValueError("crop_box must be 4 comma-separated numbers: x,y,w,h")
    try:
        x, y, w, h = (float(p) for p in parts)
    except ValueError as exc:
        raise ValueError("crop_box coordinates must be numeric") from exc
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1):
        raise ValueError("crop_box coordinates must be normalized in [0, 1] with positive width and height")
    return f"{x:.4f},{y:.4f},{min(w, 1.0 - x):.4f},{min(h, 1.0 - y):.4f}"


CropBox = Annotated[OptionalText, AfterValidator(_validate_crop_box)]


class ItemIn(BaseModel):
    url: Text
    name: OptionalText = None  # named after the page title on the first check
    currency: Currency = None  # detected on the first check
    selector: OptionalText = None
    target_price: float | None = Field(None, ge=0)
    check_interval_minutes: int | None = Field(None, ge=5)
    tags: OptionalText = None
    description: OptionalText = None
    custom_prompt: OptionalText = None
    notification_profile_id: int | None = None
    product_id: int | None = None
    extraction_mode: ExtractionMode = "auto"
    crop_box: CropBox = None
    current_price: float | None = Field(None, ge=0)
    in_stock: bool | None = None
    is_active: bool = True

    @field_validator("tags")
    @classmethod
    def _normalize_tags(cls, tags: str | None) -> str | None:
        unique = dict.fromkeys(tag.strip() for tag in (tags or "").split(",") if tag.strip())
        return ", ".join(unique) or None


class ItemOut(BaseModel):
    id: int
    url: str
    name: str | None
    currency: str
    selector: str | None
    target_price: float | None
    check_interval_minutes: int | None
    tags: str | None
    description: str | None
    custom_prompt: str | None
    notification_profile_id: int | None
    product_id: int | None = None
    extraction_mode: ExtractionMode = "auto"
    last_extraction_method: str | None = None
    crop_box: str | None = None
    current_price: float | None
    current_price_confidence: float | None
    price_high: float | None
    regular_price: float | None
    promotion: str | None
    in_stock: bool | None
    in_stock_confidence: float | None
    is_active: bool
    is_refreshing: bool
    last_checked: UTCDateTime | None
    last_error: str | None
    error_type: str | None
    consecutive_failures: int
    interval: int
    next_check: UTCDateTime | None
    screenshot_url: str | None
    thumbnail_url: str | None = None
    deal: Literal["lowest_seen", "lowest_90d"] | None
    sparkline: list[float] = []
    ai_calls: int
    ai_skips: int
    ai_input_tokens: int = 0
    ai_output_tokens: int = 0
    ai_cost_usd: float = 0.0


class ItemBulk(BaseModel):
    action: Literal["pause", "resume", "delete", "tag", "untag", "set_profile", "set_product"]
    ids: list[int] = Field(..., min_length=1, max_length=1000)
    tag: OptionalText = None
    notification_profile_id: int | None = None
    product_id: int | None = None

    @model_validator(mode="after")
    def _validate_action(self):
        if self.action in {"tag", "untag"} and not self.tag:
            raise ValueError("Provide a tag for tag/untag actions")
        return self


class HistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    timestamp: UTCDateTime
    price: float
    price_confidence: float | None
    price_high: float | None
    regular_price: float | None
    promotion: str | None
    in_stock: bool | None
    in_stock_confidence: float | None
    extraction_method: str | None = None
    screenshot_url: str | None = None


class HistoryFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_price: float | None = Field(None, ge=0)
    max_price: float | None = Field(None, ge=0)
    stock: Literal["in", "out", "unknown"] | None = None
    min_confidence: float | None = Field(None, ge=0, le=1)
    confidence_below: float | None = Field(None, gt=0, le=1)


class HistoryQuery(HistoryFilters):
    page: int = Field(1, ge=1)
    size: int = Field(50, ge=1, le=200)


class HistoryPage(BaseModel):
    items: list[HistoryOut]
    total: int
    page: int
    size: int


class HistoryUpdate(BaseModel):
    """Omitted fields are left alone; in_stock: null sets the stock to unknown. Values set here count as confirmed."""

    price: float | None = Field(None, ge=0)
    in_stock: bool | None = None

    @property
    def sets_stock(self) -> bool:
        return "in_stock" in self.model_fields_set


class HistoryBulk(HistoryUpdate):
    """Delete or update the chosen readings: the listed ids, or every reading matching the filters."""

    action: Literal["delete", "update"]
    ids: list[int] | None = Field(None, min_length=1, max_length=10_000)
    filters: HistoryFilters | None = None
    exclude_ids: list[int] = Field(default_factory=list, max_length=10_000)

    @model_validator(mode="after")
    def _check(self):
        if (self.ids is None) == (self.filters is None):
            raise ValueError("Give either ids or filters")
        if self.exclude_ids and self.filters is None:
            raise ValueError("exclude_ids only applies with filters")
        if self.action == "update" and self.price is None and not self.sets_stock:
            raise ValueError("Give a price or stock status to set")
        return self


class BulkResult(BaseModel):
    count: int


class Stats(BaseModel):
    latest: float
    min: float
    max: float
    avg: float
    std_dev: float
    change_24h: float | None


class SaleInsights(BaseModel):
    median_price: float
    typical_sale_price: float | None = None
    sale_frequency_days: float | None = None
    drop_probability_30d: float | None = None


class ChartPoint(BaseModel):
    timestamp: UTCDateTime
    price: float
    in_stock: bool | None


class ForecastPoint(BaseModel):
    timestamp: UTCDateTime
    price: float
    lower: float
    upper: float


class Annotation(BaseModel):
    type: str
    timestamp: UTCDateTime
    price: float


class Analytics(BaseModel):
    stats: Stats | None
    history: list[ChartPoint]
    forecast: list[ForecastPoint]
    annotations: list[Annotation]
    sale_insights: SaleInsights | None = None


class ProductIn(BaseModel):
    name: Text
    description: OptionalText = None
    target_price: float | None = Field(None, ge=0)
    currency: Currency = None


class ProductOut(BaseModel):
    id: int
    name: str
    description: str | None
    target_price: float | None
    currency: str | None
    created_at: UTCDateTime
    item_ids: list[int]
    best_price: float | None = None
    best_item_id: int | None = None
    best_store: str | None = None
    best_currency: str | None = None
    in_stock_any: bool | None = None


class TagOut(BaseModel):
    name: str
    count: int


class ProfileIn(BaseModel):
    name: Text
    apprise_url: Text
    notify_on_price_drop: bool = True
    notify_on_target_price: bool = True
    price_drop_threshold_percent: float = Field(10.0, gt=0, le=100)
    notify_on_stock_change: bool = True
    notify_on_new_low: bool = True
    check_interval_minutes: int = Field(60, ge=5)
    cooldown_minutes: int = Field(0, ge=0)
    notify_on_error: bool = False
    notify_below_median_percent: float | None = Field(None, gt=0, lt=100)
    attach_screenshot: bool = False
    is_default: bool = False


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    apprise_url: str
    notify_on_price_drop: bool
    notify_on_target_price: bool
    price_drop_threshold_percent: float
    notify_on_stock_change: bool
    notify_on_new_low: bool
    check_interval_minutes: int
    cooldown_minutes: int = 0
    notify_on_error: bool = False
    notify_below_median_percent: float | None = None
    attach_screenshot: bool = False
    is_default: bool = False

    @field_serializer("apprise_url")
    def _mask(self, url: str) -> str:
        return mask(url)


class NotificationTest(BaseModel):
    apprise_url: Text


class NotificationLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    item_id: int | None
    profile_id: int | None
    event_type: str
    title: str
    body: str
    status: str
    error: str | None
    attempts: int
    created_at: UTCDateTime


class AIModelStats(BaseModel):
    provider: str
    model: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class AIStatsOut(BaseModel):
    total_calls: int
    total_skips: int
    http_fast_path: int
    input_tokens: int
    output_tokens: int
    total_cost_usd: float
    by_model: list[AIModelStats]


class FXRatesOut(BaseModel):
    base: str = "USD"
    rates: dict[str, float]


class ImportItemIn(BaseModel):
    url: Text
    name: OptionalText = None
    currency: Currency = None
    selector: OptionalText = None
    target_price: float | None = Field(None, ge=0)
    check_interval_minutes: int | None = Field(None, ge=5)
    tags: OptionalText = None
    description: OptionalText = None
    custom_prompt: OptionalText = None
    extraction_mode: ExtractionMode = "auto"
    is_active: bool = True
    history: list[dict[str, Any]] = []


class ImportPayload(BaseModel):
    items: list[ImportItemIn] = []
    csv: str | None = None


class ImportResult(BaseModel):
    created: int
    skipped: int
    errors: list[str]


class AuthStatusOut(BaseModel):
    enabled: bool
    authenticated: bool
    password_login: bool
    user: str | None = None


class LoginIn(BaseModel):
    password: Text


class AITest(BaseModel):
    item_id: int
    settings: dict[str, Any] = {}  # unsaved changes from the settings form


class AITestResult(BaseModel):
    seconds: float
    reply: str
    extraction: dict[str, Any] | None
    error: str | None
