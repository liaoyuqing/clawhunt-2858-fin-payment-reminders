"""Alembic 迁移链路：DATABASE_URL 只从环境变量读取，版本表放在应用 schema 内。"""
from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.db import models_loader  # noqa: F401  (导入全部模型以注册 metadata)
from app.db.base import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _url() -> str:
    url = os.environ.get("DATABASE_URL") or get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL is required for migration")
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        version_table_schema=config.get_main_option("version_table_schema") or None,
        include_schemas=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(_url(), poolclass=pool.NullPool, future=True)
    with connectable.connect() as connection:
        schema = config.get_main_option("version_table_schema") or None
        connection = connection.execution_options(isolation_level="AUTOCOMMIT")
        if schema:
            connection.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            # 版本表 schema 与业务表 schema 分工：gen_random_uuid() 在 PG16 内核自带，无需扩展
            connection.exec_driver_sql("SET search_path TO public")
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table_schema=schema,
            include_schemas=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
