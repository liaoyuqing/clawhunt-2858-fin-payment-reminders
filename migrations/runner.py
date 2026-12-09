from pathlib import Path

from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[1]


def alembic_config(schema: str, url: str | None = None) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    if url:
        # 连接串可能含百分号编码，关闭 configparser 插值后再写入
        cfg.set_section_option("alembic", "sqlalchemy.url", url.replace("%", "%%"))
    cfg.set_main_option("version_table_schema", schema)
    return cfg


def upgrade(schema: str, url: str | None = None):
    command.upgrade(alembic_config(schema, url), "head")


def downgrade(schema: str, url: str | None = None, rev: str = "base"):
    command.downgrade(alembic_config(schema, url), rev)

