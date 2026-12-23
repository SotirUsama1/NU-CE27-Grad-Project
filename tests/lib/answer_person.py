"""Plays the person of Part E in a Gazebo run: reads GET /questions and answers with POST /questions/{id}/answer.

The real app (main.py: its key check and its routes) in this process, on the running benchmark's tables; its start-up
is not run, so no second worker drives the robots. PERSON_ANSWERS: the answers, "|" between them, one a question."""

import asyncio
import json
import os
import time

import asyncpg
import httpx

from helpers.config import get_settings
from main import app
from models import Database
from stores.redis import RedisStore

THINK_S = 10  # a person reads the question first


async def json_columns(connection):
    await connection.set_type_codec(
        "jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads
    )


async def benchmark_schema(url: str) -> str:
    admin = await asyncpg.connect(url)
    try:
        while True:
            name = await admin.fetchval(
                "SELECT nspname FROM pg_namespace WHERE nspname LIKE 'benchmark_%' LIMIT 1"
            )
            if name and await admin.fetchval("SELECT to_regclass($1) IS NOT NULL", f"{name}.tasks"):
                return name
            await asyncio.sleep(1)
    finally:
        await admin.close()


async def main() -> None:
    settings = get_settings()
    schema = await benchmark_schema(os.environ["DATABASE_URL"])
    db, redis = Database(), RedisStore(settings.REDIS_URL)
    db.pool = await asyncpg.create_pool(
        os.environ["DATABASE_URL"],
        min_size=1,
        max_size=2,
        init=json_columns,
        server_settings={"search_path": schema},
    )
    await redis.connect()
    app.state.db, app.state.redis = db, redis

    def say(*words) -> None:
        print(time.strftime("%T"), *words, flush=True)

    say("ready on", schema)
    key = {"X-API-Key": settings.AUTH_API_KEY}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://app", headers=key
    ) as api:
        for text in os.environ["PERSON_ANSWERS"].split("|"):
            while not (waiting := (await api.get("/questions")).raise_for_status().json()):
                await asyncio.sleep(2)
            asked = waiting[0]
            say(
                "QUESTION",
                asked["robot"],
                asked["box"],
                "->",
                asked["place"],
                ":",
                asked["question"],
            )
            say("places:", json.dumps(asked["places"], ensure_ascii=False))
            await asyncio.sleep(THINK_S)
            body = {"text": text, "admin_token": settings.AUTH_API_KEY}
            reply = await api.post(f"/questions/{asked['id']}/answer", json=body)
            say("ANSWER", repr(text), reply.status_code, reply.text)
    say("no answers left")


try:
    asyncio.run(main())
except (OSError, asyncpg.PostgresError) as gone:  # the run is over and its database with it
    print(time.strftime("%T"), "the run ended:", gone, flush=True)
