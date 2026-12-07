from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("research_jobs", sa.Column("started_at", sa.DateTime(timezone=True)))
    op.add_column("research_jobs", sa.Column("finished_at", sa.DateTime(timezone=True)))
    op.add_column(
        "research_jobs",
        sa.Column("processing_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.alter_column("research_jobs", "processing_ms", server_default=None)


def downgrade() -> None:
    op.drop_column("research_jobs", "processing_ms")
    op.drop_column("research_jobs", "finished_at")
    op.drop_column("research_jobs", "started_at")
