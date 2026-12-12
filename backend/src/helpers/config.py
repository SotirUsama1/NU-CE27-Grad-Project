"""Application configuration via ``pydantic-settings``.

Settings are populated from environment variables, falling back to a local
``.env`` file when present, and finally to the defaults below. See
``backend/.env.example`` for the documented local development values.
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str = "postgresql://cyberscape:cyberscape@localhost:5432/cyberscape"
    REDIS_URL: str = "redis://localhost:6379/0"
    ROSBRIDGE_WS_URL: str = "ws://localhost:9090"
    TOPO_MAP_PATH: str = "data/topo_graph.json"
    # Real profiles of the simulated fleet (arm, payload, shelf reach); see helpers/fleet.py
    FLEET_SPECS_PATH: str = "data/fleet_specs.json"
    # Every simulated box: mass, size, rack shelf and approach (scripts/build_box_catalog.py); see helpers/box_catalog.py
    BOX_CATALOG_PATH: str = "data/box_catalog.json"
    HEARTBEAT_TIMEOUT_S: float = 3.0
    HEARTBEAT_QUARANTINE_S: float = 10.0
    SEGMENT_LOCK_TTL_S: float = 5.0
    DISPATCH_SWEEP_INTERVAL_S: float = 7.0
    # A task whose corridor was busy is skipped for this long, unless a segment-released event arrives first
    # (that clears every deferral at once). The timer is only the fallback for a release without an event.
    DISPATCH_RETRY_COOLDOWN_S: float = 1.0
    LOAD_UNLOAD_DELAY_S: float = Field(default=2.0, ge=0)
    # C6 T021: PICK / PLACE by pick.py on the robots (Gazebo, over rosbridge); off: LOAD_UNLOAD_DELAY_S pause
    ROBOT_CARGO: bool = False
    # C7 US3: after Nav2 aborts a drive, clear its costmaps and get it out of a tight spot (pick bridge, unstick.py)
    # before the supervisory step decides; needs the robots' pick bridge (ROBOT_CARGO)
    NAV_STALL_RECOVERY: bool = True
    NAV_STALL_RECOVERY_TIMEOUT_S: float = Field(default=90.0, gt=0)
    AUTH_API_KEY: str = "cyberscape-secret-key"

    # Agent worker (Phase 6): LangGraph LLM settings. An empty OPENAI_API_KEY
    # keeps the worker fully deterministic (regex mission parsing + heuristic
    # failure triage) so no OpenAI key is needed in CI or offline development.
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_BASE_URL: str | None = None
    # C6: the model server may only write valid JSON (response_format json_object; Ollama and OpenAI)
    OPENAI_JSON_MODE: bool = False
    PROMPT_MAX_BOXES_PER_ZONE: int = 6
    VALIDATOR_MAX_RETRIES: int = Field(default=2, ge=0)
    MISSION_RECOVERY_GRACE_S: float = Field(default=15.0, ge=0)
    SUPERVISOR_MAX_RETRIES: int = 2


@lru_cache
def get_settings() -> Settings:
    return Settings()
