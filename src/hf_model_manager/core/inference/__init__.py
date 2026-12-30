"""Inference engine support: adapters, registry and process manager."""
from .base import (
    DEFAULT_ENGINE_ID, EngineAdapter, EngineMode, InferenceError, LaunchPlan,
    RunSpec, default_engine_id, engine_adapters, engine_ids, expand_path,
    get_engine, register_engine, unregister_engine,
)
from .manager import (
    ACTIVE_STATUSES, EVENT_INFERENCE, InferenceManager, RunGroup, RunSnapshot,
    group_runs,
    STATUS_CANCELLED, STATUS_COMPLETED, STATUS_FAILED, STATUS_QUEUED,
    STATUS_RUNNING, STATUS_STARTING, STATUS_STOPPED, STATUS_STOPPING,
)

# Importing the adapter module registers the built-in llama.cpp engine.
from .llama_cpp import (  # noqa: E402
    find_mmproj_candidates, is_mmproj_file, match_mmproj, numbered_output_path,
    parse_devices, split_tts_prompts,
)

__all__ = [
    "DEFAULT_ENGINE_ID", "EngineAdapter", "EngineMode", "InferenceError",
    "LaunchPlan", "RunSpec", "default_engine_id", "engine_adapters",
    "engine_ids", "expand_path", "get_engine", "register_engine",
    "unregister_engine", "InferenceManager", "RunGroup", "RunSnapshot",
    "group_runs",
    "EVENT_INFERENCE", "ACTIVE_STATUSES", "STATUS_QUEUED", "STATUS_STARTING",
    "STATUS_RUNNING", "STATUS_STOPPING", "STATUS_STOPPED", "STATUS_CANCELLED",
    "STATUS_COMPLETED", "STATUS_FAILED",
    "find_mmproj_candidates", "is_mmproj_file", "match_mmproj",
    "numbered_output_path", "split_tts_prompts", "parse_devices",
]
