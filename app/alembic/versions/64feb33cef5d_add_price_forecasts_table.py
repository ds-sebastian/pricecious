"""Add price_forecasts table

Revision ID: 64feb33cef5d
Revises: 8dcd25359124
Create Date: 2025-12-07 15:42:20.078867

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "64feb33cef5d"
down_revision: str | None = "8dcd25359124"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "price_forecasts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("forecast_date", sa.DateTime(), nullable=False),
        sa.Column("predicted_price", sa.Float(), nullable=False),
        sa.Column("yhat_lower", sa.Float(), nullable=False),
        sa.Column("yhat_upper", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_price_forecasts_id"), "price_forecasts", ["id"], unique=False)
    with op.batch_alter_table("items") as batch_op:
        batch_op.alter_column("url", existing_type=sa.VARCHAR(), nullable=False)
        batch_op.alter_column("name", existing_type=sa.VARCHAR(), nullable=False)
        batch_op.alter_column("is_active", existing_type=sa.BOOLEAN(), nullable=False)
        batch_op.alter_column("is_refreshing", existing_type=sa.BOOLEAN(), nullable=False)
    with op.batch_alter_table("notification_profiles") as batch_op:
        batch_op.alter_column("name", existing_type=sa.VARCHAR(), nullable=False)
        batch_op.alter_column("apprise_url", existing_type=sa.VARCHAR(), nullable=False)
        batch_op.alter_column("notify_on_price_drop", existing_type=sa.BOOLEAN(), nullable=False)
        batch_op.alter_column("notify_on_target_price", existing_type=sa.BOOLEAN(), nullable=False)
        batch_op.alter_column("price_drop_threshold_percent", existing_type=sa.Float(), nullable=False)
        batch_op.alter_column("notify_on_stock_change", existing_type=sa.BOOLEAN(), nullable=False)
        batch_op.alter_column("check_interval_minutes", existing_type=sa.INTEGER(), nullable=False)
    with op.batch_alter_table("price_history") as batch_op:
        batch_op.alter_column("item_id", existing_type=sa.INTEGER(), nullable=False)
        batch_op.alter_column("price", existing_type=sa.Float(), nullable=False)
        batch_op.alter_column("timestamp", existing_type=sa.DateTime(), nullable=False)
    with op.batch_alter_table("settings") as batch_op:
        batch_op.alter_column("value", existing_type=sa.TEXT(), nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("settings") as batch_op:
        batch_op.alter_column("value", existing_type=sa.TEXT(), nullable=True)
    with op.batch_alter_table("price_history") as batch_op:
        batch_op.alter_column("timestamp", existing_type=sa.DateTime(), nullable=True)
        batch_op.alter_column("price", existing_type=sa.Float(), nullable=True)
        batch_op.alter_column("item_id", existing_type=sa.INTEGER(), nullable=True)
    with op.batch_alter_table("notification_profiles") as batch_op:
        batch_op.alter_column("check_interval_minutes", existing_type=sa.INTEGER(), nullable=True)
        batch_op.alter_column("notify_on_stock_change", existing_type=sa.BOOLEAN(), nullable=True)
        batch_op.alter_column("price_drop_threshold_percent", existing_type=sa.Float(), nullable=True)
        batch_op.alter_column("notify_on_target_price", existing_type=sa.BOOLEAN(), nullable=True)
        batch_op.alter_column("notify_on_price_drop", existing_type=sa.BOOLEAN(), nullable=True)
        batch_op.alter_column("apprise_url", existing_type=sa.VARCHAR(), nullable=True)
        batch_op.alter_column("name", existing_type=sa.VARCHAR(), nullable=True)
    with op.batch_alter_table("items") as batch_op:
        batch_op.alter_column("is_refreshing", existing_type=sa.BOOLEAN(), nullable=True)
        batch_op.alter_column("is_active", existing_type=sa.BOOLEAN(), nullable=True)
        batch_op.alter_column("name", existing_type=sa.VARCHAR(), nullable=True)
        batch_op.alter_column("url", existing_type=sa.VARCHAR(), nullable=True)
    op.drop_index(op.f("ix_price_forecasts_id"), table_name="price_forecasts")
    op.drop_table("price_forecasts")
