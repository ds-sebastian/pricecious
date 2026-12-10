"""V2 overhaul: products, normalized tags, notification logs, FX rates, tiered extraction, money & UTC types.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
"""

import sqlalchemy as sa
from alembic import op

revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(12, 2, asdecimal=False)
UTC_TS = sa.DateTime(timezone=True)


def _replace_fk(batch_op, inspector, table: str, column: str, ref_table: str, *, ondelete: str | None) -> None:
    for fk in inspector.get_foreign_keys(table):
        if fk.get("constrained_columns") == [column] and fk.get("name"):
            batch_op.drop_constraint(fk["name"], type_="foreignkey")
    batch_op.create_foreign_key(
        f"fk_{table}_{column}_{ref_table}",
        ref_table,
        [column],
        ["id"],
        ondelete=ondelete,
    )


def _create_v2_tables() -> None:
    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("target_price", MONEY, nullable=True),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("created_at", UTC_TS, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_products_name", "products", ["name"], unique=False)

    op.create_table(
        "tags",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tags_name", "tags", ["name"], unique=True)

    op.create_table(
        "fx_rates",
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("rate_to_usd", sa.Float(), nullable=False),
        sa.Column("updated_at", UTC_TS, nullable=False),
        sa.PrimaryKeyConstraint("currency"),
    )

    op.create_table(
        "item_tags",
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("tag_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tag_id"], ["tags.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("item_id", "tag_id"),
    )

    op.create_table(
        "notification_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=True),
        sa.Column("profile_id", sa.Integer(), nullable=True),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", UTC_TS, nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["profile_id"], ["notification_profiles.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notification_logs_item_id", "notification_logs", ["item_id"], unique=False)
    op.create_index("ix_notification_logs_created_at", "notification_logs", ["created_at"], unique=False)


def _alter_v2_tables(inspector, is_sqlite: bool) -> None:
    with op.batch_alter_table("notification_profiles") as batch_op:
        batch_op.add_column(sa.Column("cooldown_minutes", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("notify_on_error", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("notify_below_median_percent", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("attach_screenshot", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()))

    with op.batch_alter_table("items") as batch_op:
        for col in ("target_price", "current_price", "price_high", "regular_price"):
            batch_op.alter_column(col, existing_type=sa.Float(), type_=MONEY, existing_nullable=True)
        for col in ("last_checked", "refresh_started_at", "ai_checked_at"):
            batch_op.alter_column(col, existing_type=sa.DateTime(), type_=UTC_TS, existing_nullable=True)
        batch_op.add_column(sa.Column("product_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("extraction_mode", sa.String(20), nullable=False, server_default="auto"))
        batch_op.add_column(sa.Column("last_extraction_method", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("http_etag", sa.String(255), nullable=True))
        batch_op.add_column(sa.Column("http_last_modified", sa.String(255), nullable=True))
        batch_op.add_column(sa.Column("crop_box", sa.String(100), nullable=True))
        batch_op.add_column(sa.Column("screenshot_updated_at", UTC_TS, nullable=True))
        batch_op.add_column(sa.Column("min_price_all", MONEY, nullable=True))
        batch_op.add_column(sa.Column("max_price_all", MONEY, nullable=True))
        batch_op.add_column(sa.Column("min_price_90d", MONEY, nullable=True))
        batch_op.add_column(sa.Column("max_price_90d", MONEY, nullable=True))
        batch_op.add_column(sa.Column("first_recorded_at", UTC_TS, nullable=True))
        batch_op.add_column(sa.Column("ai_input_tokens", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("ai_output_tokens", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("ai_cost_usd", sa.Float(), nullable=False, server_default="0"))
        batch_op.create_foreign_key(
            "fk_items_product_id_products", "products", ["product_id"], ["id"], ondelete="SET NULL"
        )
    op.create_index("ix_items_product_id", "items", ["product_id"], unique=False)

    recreate = "always" if is_sqlite else "auto"
    naming = {"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}
    with op.batch_alter_table("price_history", recreate=recreate, naming_convention=naming) as batch_op:
        batch_op.alter_column("price", existing_type=sa.Float(), type_=MONEY, nullable=False)
        batch_op.alter_column("price_high", existing_type=sa.Float(), type_=MONEY, existing_nullable=True)
        batch_op.alter_column("regular_price", existing_type=sa.Float(), type_=MONEY, existing_nullable=True)
        batch_op.alter_column("timestamp", existing_type=sa.DateTime(), type_=UTC_TS, nullable=False)
        batch_op.add_column(sa.Column("extraction_method", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("screenshot_file", sa.String(255), nullable=True))
        batch_op.add_column(sa.Column("input_tokens", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("output_tokens", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("cost_usd", sa.Float(), nullable=True))
        if not is_sqlite:
            _replace_fk(batch_op, inspector, "price_history", "item_id", "items", ondelete="CASCADE")
        else:
            batch_op.create_foreign_key(
                "fk_price_history_item_id_items", "items", ["item_id"], ["id"], ondelete="CASCADE"
            )

    with op.batch_alter_table("price_forecasts", recreate=recreate, naming_convention=naming) as batch_op:
        for col in ("predicted_price", "yhat_lower", "yhat_upper"):
            batch_op.alter_column(col, existing_type=sa.Float(), type_=MONEY, nullable=False)
        for col in ("forecast_date", "created_at"):
            batch_op.alter_column(col, existing_type=sa.DateTime(), type_=UTC_TS, nullable=False)
        if not is_sqlite:
            _replace_fk(batch_op, inspector, "price_forecasts", "item_id", "items", ondelete="CASCADE")
        else:
            batch_op.create_foreign_key(
                "fk_price_forecasts_item_id_items", "items", ["item_id"], ["id"], ondelete="CASCADE"
            )


def _backfill_tags(bind) -> None:
    rows = bind.execute(sa.text("SELECT id, tags FROM items WHERE tags IS NOT NULL AND tags != ''")).fetchall()
    tag_ids: dict[str, int] = {}
    for item_id, raw_tags in rows:
        for raw_tag in str(raw_tags).split(","):
            name = raw_tag.strip()
            if not name:
                continue
            if name not in tag_ids:
                existing = bind.execute(sa.text("SELECT id FROM tags WHERE name = :name"), {"name": name}).scalar()
                if existing is None:
                    bind.execute(sa.text("INSERT INTO tags (name) VALUES (:name)"), {"name": name})
                    existing = bind.execute(sa.text("SELECT id FROM tags WHERE name = :name"), {"name": name}).scalar()
                assert existing is not None
                tag_ids[name] = int(existing)
            tid = tag_ids[name]
            exists_link = bind.execute(
                sa.text("SELECT 1 FROM item_tags WHERE item_id = :iid AND tag_id = :tid"),
                {"iid": item_id, "tid": tid},
            ).first()
            if not exists_link:
                bind.execute(
                    sa.text("INSERT INTO item_tags (item_id, tag_id) VALUES (:iid, :tid)"),
                    {"iid": item_id, "tid": tid},
                )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_sqlite = bind.dialect.name == "sqlite"
    _create_v2_tables()
    _alter_v2_tables(inspector, is_sqlite)
    _backfill_tags(bind)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_sqlite = bind.dialect.name == "sqlite"
    recreate = "always" if is_sqlite else "auto"
    naming = {"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}

    with op.batch_alter_table("price_forecasts", recreate=recreate, naming_convention=naming) as batch_op:
        if not is_sqlite:
            _replace_fk(batch_op, inspector, "price_forecasts", "item_id", "items", ondelete=None)
        else:
            batch_op.create_foreign_key("fk_price_forecasts_item_id_items", "items", ["item_id"], ["id"])
        for col in ("forecast_date", "created_at"):
            batch_op.alter_column(col, existing_type=UTC_TS, type_=sa.DateTime(), nullable=False)
        for col in ("predicted_price", "yhat_lower", "yhat_upper"):
            batch_op.alter_column(col, existing_type=MONEY, type_=sa.Float(), nullable=False)

    with op.batch_alter_table("price_history", recreate=recreate, naming_convention=naming) as batch_op:
        if not is_sqlite:
            _replace_fk(batch_op, inspector, "price_history", "item_id", "items", ondelete=None)
        else:
            batch_op.create_foreign_key("fk_price_history_item_id_items", "items", ["item_id"], ["id"])
        for col in ("cost_usd", "output_tokens", "input_tokens", "screenshot_file", "extraction_method"):
            batch_op.drop_column(col)
        batch_op.alter_column("timestamp", existing_type=UTC_TS, type_=sa.DateTime(), nullable=False)
        batch_op.alter_column("regular_price", existing_type=MONEY, type_=sa.Float(), existing_nullable=True)
        batch_op.alter_column("price_high", existing_type=MONEY, type_=sa.Float(), existing_nullable=True)
        batch_op.alter_column("price", existing_type=MONEY, type_=sa.Float(), nullable=False)

    op.drop_index("ix_notification_logs_created_at", table_name="notification_logs")
    op.drop_index("ix_notification_logs_item_id", table_name="notification_logs")
    op.drop_table("notification_logs")
    op.drop_table("item_tags")

    op.drop_index("ix_items_product_id", table_name="items")
    with op.batch_alter_table("items") as batch_op:
        batch_op.drop_constraint("fk_items_product_id_products", type_="foreignkey")
        for col in (
            "ai_cost_usd",
            "ai_output_tokens",
            "ai_input_tokens",
            "first_recorded_at",
            "max_price_90d",
            "min_price_90d",
            "max_price_all",
            "min_price_all",
            "screenshot_updated_at",
            "crop_box",
            "http_last_modified",
            "http_etag",
            "last_extraction_method",
            "extraction_mode",
            "product_id",
        ):
            batch_op.drop_column(col)
        for col in ("last_checked", "refresh_started_at", "ai_checked_at"):
            batch_op.alter_column(col, existing_type=UTC_TS, type_=sa.DateTime(), existing_nullable=True)
        for col in ("target_price", "current_price", "price_high", "regular_price"):
            batch_op.alter_column(col, existing_type=MONEY, type_=sa.Float(), existing_nullable=True)

    with op.batch_alter_table("notification_profiles") as batch_op:
        for col in (
            "is_default",
            "attach_screenshot",
            "notify_below_median_percent",
            "notify_on_error",
            "cooldown_minutes",
        ):
            batch_op.drop_column(col)

    op.drop_table("fx_rates")
    op.drop_index("ix_tags_name", table_name="tags")
    op.drop_table("tags")
    op.drop_index("ix_products_name", table_name="products")
    op.drop_table("products")
