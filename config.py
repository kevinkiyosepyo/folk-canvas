"""Minimal .env loader (stdlib only — no python-dotenv dependency)."""
import os
from pathlib import Path

_ENV_PATH = Path(__file__).with_name(".env")


def load_env(path: Path = _ENV_PATH) -> None:
    """Read KEY=VALUE lines from .env into os.environ without overriding
    values already set in the real environment."""
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def set_env_var(key: str, value: str, path: Path = _ENV_PATH) -> None:
    """Insert or update `KEY=value` in .env, leaving every other line intact."""
    lines = path.read_text().splitlines() if path.exists() else []
    prefix = f"{key}="
    out, replaced = [], False
    for line in lines:
        if line.startswith(prefix):
            out.append(prefix + value)
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(prefix + value)
    path.write_text("\n".join(out) + "\n")
