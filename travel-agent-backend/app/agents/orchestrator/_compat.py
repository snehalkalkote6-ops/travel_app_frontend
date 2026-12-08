"""Let LangGraph import on this Windows laptop (CLAUDE.md, "Windows note").

langgraph.checkpoint.serde.jsonplus does `import ormsgpack` at import time, and Smart App Control
blocks that wheel's compiled DLL, so `from langgraph.graph import StateGraph` fails. ormsgpack is
only used to serialise checkpoints, and the orchestrator compiles its graph WITHOUT a
checkpointer (state lives for one request), so it is never called.

When the real ormsgpack loads (Linux, Docker, CI) this module does nothing. When it cannot load, a
placeholder module is registered under the same name: importing works, and any attempt to use it
raises a clear error instead of corrupting a checkpoint. Import this module before langgraph.
"""

from __future__ import annotations

import logging
import sys
import types
from typing import Any, NoReturn

log = logging.getLogger(__name__)


class _Unavailable(types.ModuleType):
    """ormsgpack stand-in: names exist, nothing works."""

    class Ext:  # used in a type annotation at import time
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            _refuse()

    class MsgpackEncodeError(TypeError):
        pass

    class MsgpackDecodeError(ValueError):
        pass

    def __getattr__(self, name: str) -> Any:
        if name.startswith("OPT_"):
            return 0  # option flags are read when serialising, which never happens here
        if name.startswith("__"):
            raise AttributeError(name)
        return _refuse_call


def _refuse() -> NoReturn:
    raise RuntimeError(
        "ormsgpack is blocked on this machine (Windows Smart App Control); LangGraph "
        "checkpointing is not available. The orchestrator graph runs without a checkpointer."
    )


def _refuse_call(*args: Any, **kwargs: Any) -> NoReturn:
    _refuse()


def ensure_ormsgpack() -> bool:
    """True when the real ormsgpack is importable; otherwise installs the placeholder."""
    try:
        import ormsgpack  # noqa: F401
    except ImportError as exc:
        log.debug("ormsgpack unavailable (%s); using the placeholder", exc)
        sys.modules["ormsgpack"] = _Unavailable("ormsgpack")
        return False
    return True


ensure_ormsgpack()
