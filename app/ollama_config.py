"""
Single source of truth for how ShortsFactory's local Ollama LLM calls are
addressed: host and default model, both overridable via environment
variables. Imported by every supported script that calls Ollama directly
(semantic_edit.py and analyze.py) except
where a script has a deliberately different need (e.g.
analyze.py discovers whichever model is actually installed rather than
assuming this default model name). canvas_config.py and pipeline_paths.py
later mirrored this same small-leaf-config-module pattern for other
values.
"""

from __future__ import annotations

import os


OLLAMA_HOST = os.getenv(
    "OLLAMA_HOST",
    "http://127.0.0.1:11434",
)

OLLAMA_MODEL = os.getenv(
    "OLLAMA_MODEL",
    "llama3.1:8b",
)

# Titles and descriptions. It gets facts right more often and answers faster.
OLLAMA_TITLE_MODEL = os.getenv("OLLAMA_TITLE_MODEL", "gemma4:e4b")
