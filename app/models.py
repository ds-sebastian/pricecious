from datetime import datetime

from sqlalchemy import Float, ForeignKey, Index, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, MoneyType, UTCDateTime, utcnow


class NotificationProfile(Base):
    __tablename__ = "notification_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True, index=True)
    apprise_url: Mapped[str]
    notify_on_price_drop: Mapped[bool] = mapped_column(default=True)
    notify_on_target_price: Mapped[bool] = mapped_column(default=True)
    price_drop_threshold_percent: Mapped[float] = mapped_column(Float, default=10.0)
    notify_on_stock_change: Mapped[bool] = mapped_column(default=True)
    notify_on_new_low: Mapped[bool] = mapped_column(default=True, server_default=false())
    check_interval_minutes: Mapped[int] = mapped_column(default=60)

    cooldown_minutes: Mapped[int] = mapped_column(default=0, server_default="0")
    notify_on_error: Mapped[bool] = mapped_column(default=False, server_default=false())
    notify_below_median_percent: Mapped[float | None] = mapped_column(Float, default=None)
    attach_screenshot: Mapped[bool] = mapped_column(default=False, server_default=false())
    is_default: Mapped[bool] = mapped_column(default=False, server_default=false())


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    description: Mapped[str | None] = mapped_column(Text, default=None)
    target_price: Mapped[float | None] = mapped_column(MoneyType, default=None)
    currency: Mapped[str | None] = mapped_column(String(3), default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)


class ItemTag(Base):
    __tablename__ = "item_tags"

    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    tag_id: Mapped[int] = mapped_column(ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True)


class Item(Base):
    __tablename__ = "items"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(index=True)
    name: Mapped[str | None]  # None until the first check names it after the page title
    currency: Mapped[str | None] = mapped_column(String(3))  # ISO 4217; detected on the first check if not set
    selector: Mapped[str | None]
    target_price: Mapped[float | None] = mapped_column(MoneyType)
    check_interval_minutes: Mapped[int | None]
    custom_prompt: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[str | None]
    description: Mapped[str | None]

    current_price: Mapped[float | None] = mapped_column(MoneyType)  # the low end when the page shows a range
    current_price_confidence: Mapped[float | None] = mapped_column(Float)
    price_high: Mapped[float | None] = mapped_column(MoneyType)
    regular_price: Mapped[float | None] = mapped_column(MoneyType)  # the crossed-out "was" price
    promotion: Mapped[str | None]  # the store's sale label, e.g. "Limited Time Offer"
    in_stock: Mapped[bool | None]
    in_stock_confidence: Mapped[float | None] = mapped_column(Float)

    is_active: Mapped[bool] = mapped_column(default=True)
    last_checked: Mapped[datetime | None] = mapped_column(UTCDateTime)
    is_refreshing: Mapped[bool] = mapped_column(default=False)
    refresh_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str | None]
    error_type: Mapped[str | None]
    consecutive_failures: Mapped[int] = mapped_column(default=0, server_default="0")

    # Change detection: the AI is skipped while the page's prices and stock text match the last AI check.
    page_fingerprint: Mapped[str | None] = mapped_column(String(64))
    ai_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ai_calls: Mapped[int] = mapped_column(default=0, server_default="0")
    ai_skips: Mapped[int] = mapped_column(default=0, server_default="0")

    # V2 overhaul fields: product grouping, tiered extraction, HTTP cache, crop box, deal summaries & AI spend
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), index=True)
    extraction_mode: Mapped[str] = mapped_column(String(20), default="auto", server_default="auto")
    last_extraction_method: Mapped[str | None] = mapped_column(String(20))
    http_etag: Mapped[str | None] = mapped_column(String(255))
    http_last_modified: Mapped[str | None] = mapped_column(String(255))
    crop_box: Mapped[str | None] = mapped_column(String(100))
    screenshot_updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    min_price_all: Mapped[float | None] = mapped_column(MoneyType)
    max_price_all: Mapped[float | None] = mapped_column(MoneyType)
    min_price_90d: Mapped[float | None] = mapped_column(MoneyType)
    max_price_90d: Mapped[float | None] = mapped_column(MoneyType)
    first_recorded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ai_input_tokens: Mapped[int] = mapped_column(default=0, server_default="0")
    ai_output_tokens: Mapped[int] = mapped_column(default=0, server_default="0")
    ai_cost_usd: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")

    notification_profile_id: Mapped[int | None] = mapped_column(ForeignKey("notification_profiles.id"))
    notification_profile: Mapped[NotificationProfile | None] = relationship(lazy="joined")
    product: Mapped[Product | None] = relationship(lazy="joined")


class PriceHistory(Base):
    __tablename__ = "price_history"
    __table_args__ = (Index("ix_price_history_item_id_timestamp", "item_id", "timestamp"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"))
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    price: Mapped[float] = mapped_column(MoneyType)
    price_confidence: Mapped[float | None] = mapped_column(Float)
    price_high: Mapped[float | None] = mapped_column(MoneyType)
    regular_price: Mapped[float | None] = mapped_column(MoneyType)
    promotion: Mapped[str | None]
    in_stock: Mapped[bool | None]
    in_stock_confidence: Mapped[float | None] = mapped_column(Float)
    ai_model: Mapped[str | None]
    ai_provider: Mapped[str | None]

    extraction_method: Mapped[str | None] = mapped_column(String(20), default=None)
    screenshot_file: Mapped[str | None] = mapped_column(String(255), default=None)
    input_tokens: Mapped[int | None] = mapped_column(default=None)
    output_tokens: Mapped[int | None] = mapped_column(default=None)
    cost_usd: Mapped[float | None] = mapped_column(Float, default=None)


class PriceForecast(Base):
    __tablename__ = "price_forecasts"

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True)
    forecast_date: Mapped[datetime] = mapped_column(UTCDateTime)
    predicted_price: Mapped[float] = mapped_column(MoneyType)
    yhat_lower: Mapped[float] = mapped_column(MoneyType)
    yhat_upper: Mapped[float] = mapped_column(MoneyType)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class NotificationLog(Base):
    __tablename__ = "notification_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True)
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("notification_profiles.id", ondelete="SET NULL"))
    event_type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20))
    error: Mapped[str | None] = mapped_column(Text, default=None)
    attempts: Mapped[int] = mapped_column(default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class FXRate(Base):
    __tablename__ = "fx_rates"

    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    rate_to_usd: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str] = mapped_column(Text)
