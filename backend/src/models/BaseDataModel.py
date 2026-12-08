"""Shared asyncpg pool lifecycle for the persistence models."""

from __future__ import annotations

import json
from typing import TypeVar

import asyncpg

from helpers.config import Settings, get_settings

DataModel = TypeVar("DataModel", bound="BaseDataModel")


class BaseDataModel:
    def __init__(
        self,
        db_client: asyncpg.Pool | None = None,
        app_settings: Settings | None = None,
    ) -> None:
        self.pool = db_client
        self.app_settings = app_settings if app_settings is not None else get_settings()

    @property
    def db_client(self) -> asyncpg.Pool | None:
        return self.pool

    def _require_pool(self) -> asyncpg.Pool:
        if self.pool is None:
            raise RuntimeError("Database pool is not connected")
        return self.pool

    @classmethod
    async def create_instance(
        cls: type[DataModel],
        db_client: asyncpg.Pool | None,
        app_settings: Settings | None = None,
    ) -> DataModel:
        return cls(db_client, app_settings)

    async def connect(self) -> None:
        """Open the connection pool."""

        async def _init(conn: asyncpg.Connection) -> None:
            # Decode JSONB columns (task params) as dicts, not raw strings.
            await conn.set_type_codec(
                "jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog"
            )

        self.pool = await asyncpg.create_pool(
            dsn=self.app_settings.DATABASE_URL,
            min_size=1,
            max_size=10,
            init=_init,
        )

    async def disconnect(self) -> None:
        """Close the connection pool."""
        if self.pool is not None:
            await self.pool.close()
            self.pool = None
