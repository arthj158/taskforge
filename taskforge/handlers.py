import time
from collections.abc import Callable
from typing import Any


def run_echo(payload: dict[str, Any]) -> dict[str, Any]:
    return {"message": payload.get("message", "TaskForge is running")}


def run_add(payload: dict[str, Any]) -> dict[str, Any]:
    return {"sum": sum(payload["numbers"])}


def run_sleep(payload: dict[str, Any]) -> dict[str, Any]:
    seconds = float(payload["seconds"])
    time.sleep(seconds)
    return {"slept_seconds": seconds}


HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "echo": run_echo,
    "add": run_add,
    "sleep": run_sleep,
}

