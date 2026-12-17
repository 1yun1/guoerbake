"""001 - 为 user 表添加 PC 后台账号密码字段 + 种子 admin 用户

Revision ID: 001
Revises: (none - 首个迁移)
Create Date: 2026-12-16

变更：
  1. user 表新增 username (VARCHAR(32), nullable, unique)
  2. user 表新增 password_hash (VARCHAR(255), nullable)
  3. 创建 ix_user_username 唯一索引
  4. 插入默认 admin 用户：username=admin, password=123456 (bcrypt hash), role=admin
     openid 用固定值 "admin_pc_bootstrap" 避免冲突
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers
revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. 加字段
    op.add_column("user", sa.Column("username", sa.String(32), nullable=True, comment="PC 后台登录用户名（admin 专用）"))
    op.add_column("user", sa.Column("password_hash", sa.String(255), nullable=True, comment="bcrypt 密码哈希"))

    # 2. 加唯一索引
    op.create_index("ix_user_username", "user", ["username"], unique=True)

    # 3. 插入默认 admin 用户
    #    bcrypt hash for "123456" (由 passlib 生成)
    bcrypt_hash = "$2b$12$hv9yeugV2/UbIIX6RZkPauMoqfMm0RStcliHj.Y7gU3jcvLQ14FRS"
    op.execute(
        sa.text(
            """
            INSERT INTO user (openid, role, username, password_hash, nickname, is_merchant_whitelisted)
            VALUES (:openid, :role, :username, :password_hash, :nickname, :is_whitelisted)
            """
        ).bindparams(
            openid="admin_pc_bootstrap",
            role="admin",
            username="admin",
            password_hash=bcrypt_hash,
            nickname="系统管理员",
            is_whitelisted=False,
        )
    )


def downgrade() -> None:
    # 先删种子数据
    op.execute(sa.text("DELETE FROM user WHERE username = 'admin'"))

    # 删索引
    op.drop_index("ix_user_username", table_name="user")

    # 删字段
    op.drop_column("user", "password_hash")
    op.drop_column("user", "username")
