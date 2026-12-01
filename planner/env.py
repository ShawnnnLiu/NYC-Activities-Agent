import io
import os
from pathlib import Path

from dotenv import dotenv_values

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

# Names this file set, so diagnostics can say where a value came from without reading it.
loaded_from_file = set()


def parse(text):
    """Read KEY=VALUE lines with python-dotenv. Values are taken literally: ${NAME} is not expanded."""
    values = {}
    for name, value in dotenv_values(stream=io.StringIO(text), interpolate=False).items():
        if value is not None:
            values[name] = value
    return values


def load_env_file(path=ENV_FILE, environ=None):
    """Read KEY=VALUE lines into the environment. A variable that is already set to a value wins over the file."""
    if environ is None:
        environ = os.environ
    path = Path(path)
    if not path.is_file():
        return {}
    applied = {}
    for name, value in parse(path.read_text(encoding="utf-8-sig")).items():
        if environ.get(name) or value == "":
            continue
        environ[name] = value
        applied[name] = value
        if environ is os.environ:
            loaded_from_file.add(name)
    return applied


def source_of(name, environ=None):
    if environ is None:
        environ = os.environ
    if not environ.get(name):
        return None
    if name in loaded_from_file:
        return ".env"
    return "environment"
