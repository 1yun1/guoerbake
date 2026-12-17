"""Alembic 迁移脚本模板（autogenerate 使用）。

手动生成首次迁移脚本示例：
  cd backend
  alembic revision --autogenerate -m "init"
  alembic upgrade head
"""
from logging import getLogger

from alembic import op
import sqlalchemy as sa
import sqlalchemy.dialects.mysql as mysql

# ---------------------------------------------------------------------------
# revision identifiers，由 Alembic 自动填充
# ---------------------------------------------------------------------------
revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}

logger = getLogger("alembic")


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
