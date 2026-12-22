import os
import pathlib

ENV = pathlib.Path(__file__).resolve().parent.parent / ".env"


def setting(name):
    """An environment variable, else its NAME=value line in the git-ignored .env file, else None."""
    if os.environ.get(name) or not ENV.exists():
        return os.environ.get(name)
    lines = [x.split("=", 1)[1].strip().strip("\"'") for x in ENV.read_text(encoding="utf-8").splitlines() if x.startswith(name + "=")]
    return lines[-1] if lines and lines[-1] else None
