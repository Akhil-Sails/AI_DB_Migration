"""PostgreSQL target connection config, persisted beside runtime_config.json."""

import json
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy.engine import URL

_PATH = Path(".agenticdbmigrator") / "pg_config.json"


class PgConfig(BaseModel):
    host: str = ""
    port: int = 5432
    database: str = ""
    username: str = ""
    password: str = ""
    schema_name: str = "public"

    @property
    def configured(self) -> bool:
        return bool(self.host and self.database)

    def url(self) -> str:
        return URL.create(
            "postgresql+psycopg",
            username=self.username or None,
            password=self.password or None,
            host=self.host,
            port=self.port,
            database=self.database,
        ).render_as_string(hide_password=False)


def get_pg_config() -> PgConfig:
    if _PATH.exists():
        return PgConfig(**json.loads(_PATH.read_text(encoding="utf-8")))
    return PgConfig()


def set_pg_config(cfg: PgConfig) -> None:
    _PATH.parent.mkdir(exist_ok=True)
    _PATH.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
