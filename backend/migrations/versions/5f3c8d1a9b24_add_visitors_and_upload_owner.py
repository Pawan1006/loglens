"""add visitors and the owner of an upload

Revision ID: 5f3c8d1a9b24
Revises: a87473caa44a
Create Date: 2026-12-13 16:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision: str = "5f3c8d1a9b24"
down_revision: str | None = "a87473caa44a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "visitors",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_visitors")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_visitors_token_hash")),
    )
    with op.batch_alter_table("uploads", schema=None) as batch_op:
        batch_op.add_column(sa.Column("visitor_id", sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f("ix_uploads_visitor_id"), ["visitor_id"], unique=False)
        batch_op.create_foreign_key(
            batch_op.f("fk_uploads_visitor_id_visitors"),
            "visitors",
            ["visitor_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    with op.batch_alter_table("uploads", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("fk_uploads_visitor_id_visitors"), type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_uploads_visitor_id"))
        batch_op.drop_column("visitor_id")

    op.drop_table("visitors")
