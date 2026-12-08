"""
Attribute AI calls to features, routes or customers.

    with stacksense.tags(feature="search", customer="acme"):
        client.chat.completions.create(...)

Every call tracked inside the block is stored with metadata["tags"], so the dashboard
can break spend down by any tag. Blocks nest, and inner values win.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Dict, Iterator

_current: ContextVar[Dict[str, str]] = ContextVar("stacksense_tags", default={})


@contextmanager
def tags(**values: object) -> Iterator[Dict[str, str]]:
    merged = {**_current.get(), **{key: str(value) for key, value in values.items()}}
    token = _current.set(merged)
    try:
        yield merged
    finally:
        _current.reset(token)


def current_tags() -> Dict[str, str]:
    """Tags active in the calling context."""
    return dict(_current.get())
