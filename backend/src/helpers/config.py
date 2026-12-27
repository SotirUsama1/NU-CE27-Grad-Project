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
    # Gazebo runs (tests/run_gazebo_l.sh): a box static in the world (box_catalog movable false) cannot be picked
    FIXED_BOXES_UNPICKABLE: bool = False
    # C7 US3: after Nav2 aborts a drive, clear its costmaps and get it out of a tight spot (pick bridge, unstick.py)
    # before the supervisory step decides; needs the robots' pick bridge (ROBOT_CARGO)
    NAV_STALL_RECOVERY: bool = True
    NAV_STALL_RECOVERY_TIMEOUT_S: float = Field(default=90.0, gt=0)
    # A drive that failed for good (tasks/obstacle_picture.py): one front-camera picture for the supervisor, kept in
    # Redis this long (the worker reads it from there), and as a PNG file in CAMERA_PICTURE_DIR for a human
    CAMERA_PICTURES: bool = True
    CAMERA_PICTURE_TTL_S: int = Field(default=86400, gt=0)
    CAMERA_PICTURE_DIR: str = "camera_pictures"
    # longest wait: connect, subscribe, one frame (0.1-0.3 s idle; a busy fleet's first frame took 3-9 s, H12 2026-12-22)
    CAMERA_PICTURE_TIMEOUT_S: float = Field(default=20.0, gt=0)
    # Nav2 "no valid path" answers in a row before a drive fails (~17 s: retries after 1, 2, 4, 5, 5 s); the
    # failure then gets the unstick and the supervisory step instead of waiting to the 600 s deadline
    NAV_NO_PATH_TRIES: int = Field(default=6, ge=1)
    # A drive that gets no closer to its goal (tasks/drive_progress.py): this many m in this many s of driving (0: off),
    # and at most this much waiting for other robots; then it fails and goes to the supervisor
    NAV_NO_PROGRESS_M: float = Field(default=1.0, gt=0)
    NAV_NO_PROGRESS_S: float = Field(default=120.0, ge=0)
    NAV_WAIT_LIMIT_S: float = Field(default=300.0, gt=0)
    # Nav2 draws another route while a robot drives its reserved one: keep driving while the reserved one is free
    # (Nav2's is_path_valid; stores/ros/path_watch.py). Off: stop and plan again. tests/run_gazebo_l.sh sets it.
    NAV_KEEP_FREE_ROUTE: bool = False
    # benchmarks.run_benchmark's logging level; tests/run_gazebo_l.sh sets INFO so the run folder keeps the
    # backend's own log (dispatcher, supervisory decisions, recoveries)
    BENCH_LOG_LEVEL: str = "ERROR"
    AUTH_API_KEY: str = "cyberscape-secret-key"

    # Agent worker (Phase 6): LangGraph LLM settings. An empty OPENAI_API_KEY
    # keeps the worker fully deterministic (regex mission parsing + heuristic
    # failure triage) so no OpenAI key is needed in CI or offline development.
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_BASE_URL: str | None = None
    # C6: the model server may only write valid JSON (response_format json_object; Ollama and OpenAI)
    OPENAI_JSON_MODE: bool = False
    # Which chat model the workflow uses: "openai" (any OpenAI-compatible server: OpenAI, Ollama, OpenRouter;
    # the OPENAI_* settings) or "bedrock" (Claude on Amazon Bedrock, stores/llm/bedrock.py). Set it per run (the
    # runner's LLM=bedrock), not in .env, so the test suite stays deterministic.
    LLM_PROVIDER: str = "openai"
    BEDROCK_MODEL: str = "global.anthropic.claude-sonnet-4-6"
    BEDROCK_MAX_TOKENS: int = 8192
    AWS_REGION: str = "us-east-1"
    # Empty: the AWS SDK's own chain (environment, ~/.aws, instance role). Keep real keys in backend/.env only.
    AWS_ACCESS_KEY_ID: str = ""
    AWS_SECRET_ACCESS_KEY: str = ""
    AWS_SESSION_TOKEN: str = ""
    PROMPT_MAX_BOXES_PER_ZONE: int = 6
    VALIDATOR_MAX_RETRIES: int = Field(default=2, ge=0)
    MISSION_RECOVERY_GRACE_S: float = Field(default=15.0, ge=0)
    SUPERVISOR_MAX_RETRIES: int = 2
    ASK_UNCLEAR_MISSIONS: bool = (
        True  # ask the person about a mission text that is not clear; else refuse it
    )
    # Part E: how long a stuck robot that holds a box waits for a person's answer; 0 (the user's choice): never asks
    PERSON_QUESTION_S: float = Field(default=0.0, ge=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
