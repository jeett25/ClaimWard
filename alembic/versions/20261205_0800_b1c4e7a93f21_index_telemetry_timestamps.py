"""index telemetry timestamps

The windowed queries in `telemetry_service` all filter on a timestamp:
`model_inference_results.created_at` for latency and the confidence histogram,
`complaint_decisions.decided_at` for the verdict mix.

Neither column was indexed. `model_inference_results` already indexes
`complaint_id`, because the per-complaint read was the only access pattern that
existed -- the aggregate read is new, and without an index it is a full table
scan on every dashboard poll. That is affordable today and quietly stops being
affordable, which is the worst shape for a performance problem.

Deliberately plain single-column indexes rather than composites on
(model_name, created_at): the windowed scan is time-first and the grouping
happens in Python, so the leading column must be the timestamp. A composite
led by model_name would not serve the filter at all.

Revision ID: b1c4e7a93f21
Revises: cefcb31d0208
Create Date: 2026-12-05 08:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b1c4e7a93f21'
down_revision: Union[str, Sequence[str], None] = 'cefcb31d0208'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_model_inference_results_created_at",
        "model_inference_results",
        ["created_at"],
    )
    op.create_index(
        "ix_complaint_decisions_decided_at",
        "complaint_decisions",
        ["decided_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_complaint_decisions_decided_at", table_name="complaint_decisions")
    op.drop_index("ix_model_inference_results_created_at", table_name="model_inference_results")
