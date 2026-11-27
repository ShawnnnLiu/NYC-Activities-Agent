import os
import re
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")

# Names this file set, so diagnostics can say where a value came from without reading it.
loaded_from_file = set()


def unquote(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    comment = value.find(" #")
    if comment != -1:
        value = value[:comment]
    return value.strip()


def parse(text):
    values = {}
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        match = LINE.match(raw_line)
        if match is None:
            continue
        values[match.group(1)] = unquote(match.group(2))
    return values


def load_env_file(path=ENV_FILE, environ=None):
    """Read KEY=VALUE lines into the environment. A variable that is already set wins over the file."""
    if environ is None:
        environ = os.environ
    path = Path(path)
    if not path.is_file():
        return {}
    applied = {}
    for name, value in parse(path.read_text(encoding="utf-8-sig")).items():
        if name in environ or value == "":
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
