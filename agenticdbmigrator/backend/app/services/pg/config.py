"""PostgreSQL target connection config, persisted beside runtime_config.json."""

import json
from typing import Literal
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy.engine import URL

_PATH = Path(".agenticdbmigrator") / "pg_config.json"


class PgConfig(BaseModel):
    host: str = ""
    port: int = Field(5432, ge=1, le=65535)
    database: str = ""
    username: str = ""
    password: str = ""
    schema_name: str = "public"
    naming: Literal["snake", "camel", "pascal", "keep"] = "snake"  # spelling of the tables the copy creates (columns keep the source spelling)

    @property
    def configured(self) -> bool:
        return bool(self.host and self.database)

    @property
    def key(self) -> str:
        """Identifies the destination a comparison/mapping was made for (no secrets)."""
        return f"{self.host}:{self.port}/{self.database}/{self.schema_name}"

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
    from app.services import project_config

    if (own := project_config.scoped("pg")) is not None:
        return PgConfig(**own)
    if _PATH.exists():
        return PgConfig(**json.loads(_PATH.read_text(encoding="utf-8")))
    return PgConfig()


def set_pg_config(cfg: PgConfig) -> None:
    _PATH.parent.mkdir(exist_ok=True)
    _PATH.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
