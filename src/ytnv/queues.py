import json
import os
from dataclasses import asdict
from pathlib import Path

from .parse import Item

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "ytnv"
QUEUES_FILE = DATA_DIR / "queues.json"
CURRENT = "__current__"


def _load() -> dict[str, list[dict]]:
    try:
        return json.loads(QUEUES_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _write(data: dict[str, list[dict]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = QUEUES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    tmp.replace(QUEUES_FILE)


def names() -> list[str]:
    return sorted(k for k in _load() if k != CURRENT)


def load(name: str) -> list[Item]:
    return [Item(**d) for d in _load().get(name, [])]


def save(name: str, items: list[Item]) -> None:
    data = _load()
    data[name] = [asdict(i) for i in items]
    _write(data)


def delete(name: str) -> None:
    data = _load()
    data.pop(name, None)
    _write(data)
