"""Central configuration. Override with environment variables or a .env file."""

import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent


def _default_home() -> Path:
    try:
        return Path.home() / ".approvecode"
    except RuntimeError:  # no home directory (some containers/services)
        return Path(tempfile.gettempdir()) / ".approvecode"


# Transcripts, sessions and input history live here, outside the project. So does the key file
# written by `approvecode --init`, which is what makes pip/pipx installs usable.
AGENT_HOME = Path(os.getenv("APPROVECODE_HOME") or _default_home())

# Settings files, earlier ones win, and real environment variables always win over both.
load_dotenv(AGENT_HOME / ".env")  # created by `approvecode --init`
load_dotenv(REPO_ROOT / ".env")  # source checkout (setup.bat / pip install -e .)


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


BASE_URL = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")


def default_model() -> str:
    """The model chosen by the user (NVIDIA_MODEL, e.g. saved by `--init`), read when needed.

    There is deliberately no built-in default: which model to use is the user's decision.
    """
    return os.getenv("NVIDIA_MODEL", "").strip()


# Agent loop
MAX_TOOL_ROUNDS = 8
MAX_TOOL_OUTPUT_CHARS = 24_000
MAX_CONTEXT_TOKENS = _int_env("APPROVECODE_MAX_CONTEXT_TOKENS", 100_000)  # rough estimate, not exact

# Reading / searching
MAX_FILE_BYTES = 180_000  # whole-file reads
MAX_RANGE_FILE_BYTES = 5_000_000  # ranged reads (start_line/end_line)
MAX_READ_LINES = 800  # lines returned per read_file call
MAX_LIST_FILES = 350  # files shown in the project listing
MAX_SEARCH_FILES = 5_000
MAX_SEARCH_HITS = 60
REGEX_TIMEOUT_SECONDS = 0.25  # per line, for regular expressions written by the model
SEARCH_TIME_LIMIT_SECONDS = 20  # whole search

# Repo map
MAX_MAP_CHARS = 12_000

# Verification loop
DEFAULT_FIX_ATTEMPTS = 3

# Saved sessions (for --resume)
MAX_SAVED_SESSIONS = 30

# Writing / running
MAX_WRITE_BYTES = 500_000
TEST_TIMEOUT_SECONDS = 300

# API client (the OpenAI SDK retries 429/5xx/timeouts with exponential backoff)
API_MAX_RETRIES = 5
API_TIMEOUT_SECONDS = 120
STREAM_MAX_RETRIES = 3  # for connections dropped in the middle of a streamed reply

# Never passed to commands started by the agent.
SECRET_ENV_VARS = {"NVIDIA_API_KEY"}
