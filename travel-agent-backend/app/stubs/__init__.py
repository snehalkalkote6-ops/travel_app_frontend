"""Rule-based stand-ins for the ML models. Same input and output as /predict/<model>.

Never delete a stub: it is also the fallback when the real model is down, slow or off-contract.
"""

from __future__ import annotations

from collections.abc import Callable

from app.stubs import (
    crowd_stub,
    delay_stub,
    eta_stub,
    fare_stub,
    lastmile_stub,
    rank_stub,
    safety_stub,
)
from app.stubs._base import Items

StubFn = Callable[[Items], Items]

STUBS: dict[str, StubFn] = {
    "crowd": crowd_stub.predict,
    "delay": delay_stub.predict,
    "eta": eta_stub.predict,
    "safety": safety_stub.predict,
    "lastmile": lastmile_stub.predict,
    "fare": fare_stub.predict,
    "rank": rank_stub.predict,
}

MODEL_VERSIONS: dict[str, str] = {
    "crowd": crowd_stub.MODEL_VERSION,
    "delay": delay_stub.MODEL_VERSION,
    "eta": eta_stub.MODEL_VERSION,
    "safety": safety_stub.MODEL_VERSION,
    "lastmile": lastmile_stub.MODEL_VERSION,
    "fare": fare_stub.MODEL_VERSION,
    "rank": rank_stub.MODEL_VERSION,
}

__all__ = ["MODEL_VERSIONS", "STUBS", "StubFn"]
