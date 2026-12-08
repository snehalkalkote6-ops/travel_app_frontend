"""ModelClient: one door to every ML model (Backend Guide section 10.1).

predict(model, items):
  1. USE_STUB_<MODEL> true  -> run the stub.
  2. otherwise POST {items} to MODEL_BASE_URL/predict/<model> with MODEL_TIMEOUT_MS per batch,
     validate the body against contracts/models/<model>.output.json and check one output per input.
  3. any failure (connection, timeout, HTTP error, bad JSON, schema violation, wrong length)
     -> log it, run the stub, continue. A model never kills a request (golden rule 4).
Whenever the stub answered, the result carries the matching warning code for the response.

MODEL_TIMEOUT_MS is a hard limit on the WHOLE call (DNS, connect, send, read, parse, validate),
not per connection phase: the HTTP round trip runs in a worker thread and predict() waits for it
at most that long, then falls back to the stub. A call that overran keeps running in its thread
until httpx's own (equal) phase timeouts fire; its answer is dropped. Without this, a refused
connection to "localhost" took over 600 ms on Windows (IPv6 then IPv4), so the default
MODEL_BASE_URL is 127.0.0.1. On this Windows PC a connect to a closed loopback port is not even
refused: Python's socket waits until its timeout, so every call to an absent ML server would cost
the full limit. After such a connection failure the server is therefore left alone for
UNREACHABLE_HOLD_S (the stub answers at once, error "ml server unreachable, held until ...");
the next call after that tries the server again.

Redis cache (crowd and safety; keys and lifetimes in app/data/model_cache.py, Backend Guide
section 5). predict() first reads every item's key in one MGET; only the misses go to the model,
and the model's answers for them are stored afterwards (one pipeline). A cached answer is
returned exactly as it was stored, model_version included. Rules that keep the cache honest:
- Only REAL model answers are cached. With USE_STUB_<MODEL>=true the cache is not used at all
  (a stub answers in microseconds; a cache could only make it slower), and a stub answer given
  as a fallback (server down, timeout, contract violation) is never stored.
- A remote answer whose model_version is a stub's (STUB_VERSIONS: the `ml` placeholder serves
  the stubs behind /predict; the ML server answers with its rules version when its model fails)
  is a stub answer too: the result gets the stub's warning code (stub_version=True,
  is_estimate) and those items are neither stored nor, if found, served.
- Every entry says where it came from: {"source": "model", "model_version": ..., "output": ...}.
  A read accepts only source "model", and only entries of the EXPECTED version: registry.json's
  current version for that model (REGISTRY_PATH, re-read whenever the file changes, see
  app/data/registry.py), else the version this process last saw the server answer with. With
  neither (a fresh process and no registry), nothing is served: the first batch goes to the
  model, and its answer sets the version. So switching a model from stub to real can never
  serve a stub answer (none was ever written, and entries of another source or of a stub
  version are ignored), and after a switch, a rollback or a restart an older version's
  entries are never served: the synced registry.json names the new version at once, and
  without a registry a restarted process trusts nothing until the server has answered.
  scripts/sync_models.ps1 also flushes crowd:* and safety:* (scripts/flush_model_cache.py).
- A Redis failure is a miss (ModelCache never raises and holds off after a failure), so the
  request runs exactly as without a cache. While the ML server is held as unreachable, cached
  answers are still served; only the misses fall back to the stub.
- predict(..., cache="bypass") skips the cache for that call (Agent 6 scores single trips whose
  inputs are finer than the hourly key); cache="refresh" (the warm-up job) skips the read and
  always stores. min_ttl_s lengthens the stored entries' lifetime (never shortens it): the
  warm-up passes the time left until the END of the hour it warms, so an entry written at
  07:50 for 08:00-09:00 lives until 09:00 instead of expiring at 08:50 (B6).
"""

from __future__ import annotations

import copy
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import TracebackType
from typing import Any, Literal

import httpx
from jsonschema import Draft202012Validator

from app.core.config import MODEL_NAMES, Settings, get_settings
from app.data.model_cache import MODEL_TTL_S, ModelCache, cache_key
from app.data.registry import current_version
from app.stubs import MODEL_VERSIONS, STUBS
from app.stubs._base import Items

log = logging.getLogger(__name__)

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "contracts" / "models"

# Warning code added to the response when the stub (or fallback) answered. eta shows through
# traffic_unavailable; lastmile and rank have no code (last_mile.is_estimate and the unchanged
# order already say it).
STUB_WARNING: dict[str, str | None] = {
    "crowd": "crowd_is_estimate",
    "delay": "delay_is_estimate",
    "safety": "safety_is_estimate",
    "fare": "fare_is_estimate",
    "eta": "traffic_unavailable",
    "lastmile": None,
    "rank": None,
}


UNREACHABLE_HOLD_S = 30.0  # after a connection failure: stubs only, no connection attempts
_CONNECTION_FAILURES = (httpx.ConnectError, httpx.ConnectTimeout, TimeoutError)
CACHE_SOURCE = "model"  # the only source ever written to, or accepted from, the cache
# model_versions of the rule-based stubs. A remote answer carrying one of them (the `ml`
# placeholder, or the ML server's own rules fallback, ML_HANDOVER section 2) is a stub answer:
# it gets the estimate warning and is never cached, exactly like the in-process stub.
STUB_VERSIONS = frozenset(MODEL_VERSIONS.values())

CacheUse = Literal["use", "bypass", "refresh"]


class ContractError(ValueError):
    """The remote response does not match contracts/models."""


class ServerUnreachable(ConnectionError):
    """The ML server failed to connect recently; held for UNREACHABLE_HOLD_S (no attempt made)."""


@cache
def load_schema(model: str, kind: str) -> dict[str, Any]:
    path = CONTRACTS_DIR / f"{model}.{kind}.json"
    schema: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return schema


@cache
def _validator(model: str, kind: str) -> Draft202012Validator:
    return Draft202012Validator(load_schema(model, kind))


def validate_payload(model: str, kind: str, payload: Any) -> None:
    """Raise ContractError listing the first violations of <model>.<kind>.json."""
    errors = sorted(_validator(model, kind).iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        detail = "; ".join(
            f"{'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}" for e in errors[:5]
        )
        raise ContractError(f"{model}.{kind} contract violated: {detail}")


@dataclass
class ModelResult:
    model: str
    items: Items
    used_stub: bool
    latency_ms: int
    error: str | None = None
    model_version: str | None = None
    warning: str | None = None
    cache_hits: int = 0  # items answered from Redis (no model call for them)
    # the server answered, but (some items) under a stub's model_version (STUB_VERSIONS)
    stub_version: bool = False

    @property
    def is_estimate(self) -> bool:
        """A stub's rules answered: in process (used_stub) or behind /predict (stub_version)."""
        return self.used_stub or self.stub_version

    @property
    def warnings(self) -> list[str]:
        return [self.warning] if self.warning else []


class ModelClient:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        base_url: str | None = None,
        timeout_ms: int | None = None,
        use_stub: dict[str, bool] | None = None,
        transport: httpx.BaseTransport | None = None,
        cache: ModelCache | None = None,
        registry_path: str | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self.base_url = (base_url or cfg.model_base_url).rstrip("/")
        self.timeout_ms = timeout_ms if timeout_ms is not None else cfg.model_timeout_ms
        self._use_stub = {**cfg.stub_flags(), **(use_stub or {})}
        self._http = httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(self.timeout_ms / 1000.0),
            transport=transport,
        )
        # One thread per in-flight remote call (the scoring agent sends 5 batches at once);
        # views made by copy.copy share it, so only the original client closes it.
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="model")
        # perf_counter() until which the server is left alone (shared by the views: one list, so
        # a view's failure holds the server for every request)
        self._held_until: list[float] = [0.0]
        # Redis cache for crowd and safety (None: no cache) and the model_version the server
        # last answered with per model; both shared by the views, like the hold above
        self.cache = cache
        self._live_versions: dict[str, str] = {}
        # registry.json naming each model's current version ("" = none): the cache guard
        self.registry_path = cfg.registry_path if registry_path is None else registry_path
        self.calls: list[ModelResult] = []  # feeds model_call_log once the DB layer exists

    # ------------------------------------------------------------------ lifecycle
    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._http.close()

    def __enter__(self) -> ModelClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # ------------------------------------------------------------------ API
    def use_stub(self, model: str) -> bool:
        return self._use_stub[model]

    def stubs_only(self) -> ModelClient:
        """A view of this client that answers every model with its stub (orchestrator fallback).

        Shares the HTTP pool and the `calls` log; close only the original client.
        """
        view = copy.copy(self)
        view._use_stub = dict.fromkeys(self._use_stub, True)
        return view

    def for_request(self) -> ModelClient:
        """A view for one request: same settings and HTTP pool, its own empty `calls` log.

        The API keeps one ModelClient for the app's lifetime (building one costs ~0.3 s of TLS
        setup) and gives every /v1/plan request a view, whose calls become model_call_log rows.
        Close only the original client.
        """
        view = copy.copy(self)
        view.calls = []
        return view

    def predict(
        self, model: str, items: Items, *, cache: CacheUse = "use", min_ttl_s: int = 0
    ) -> ModelResult:
        if model not in MODEL_NAMES:
            raise ValueError(f"unknown model {model!r}; expected one of {MODEL_NAMES}")
        started = time.perf_counter()
        error: str | None = None

        if not items:
            return self._record(ModelResult(model, [], used_stub=False, latency_ms=0))

        keys = self._cache_keys(model, items, cache)
        hits = self._cached(model, keys) if cache == "use" else {}
        todo = [item for n, item in enumerate(items) if n not in hits]

        fresh: Items = []
        used_stub = False
        stub_version = False
        if todo and self.use_stub(model):
            fresh, used_stub = STUBS[model](todo), True
        elif todo:
            try:
                fresh = self._call_remote_within_deadline(model, todo)
            except Exception as exc:  # noqa: BLE001 - any failure falls back, by design
                error = f"{type(exc).__name__}: {exc}"
                log.warning("model %s failed, using stub: %s", model, error)
                fresh, used_stub = STUBS[model](todo), True
            else:
                stub_version = any(_is_stub_version(out) for out in fresh)
                if stub_version:
                    log.info("model %s answered with a stub version: estimate, not cached", model)
                self._remember_version(model, fresh)
                self._store(
                    model, [k for n, k in enumerate(keys) if n not in hits], fresh, min_ttl_s
                )

        answers = iter(fresh)
        out = [hits[n] if n in hits else next(answers) for n in range(len(items))]
        latency_ms = int((time.perf_counter() - started) * 1000)
        return self._record(
            ModelResult(
                model=model,
                items=out,
                used_stub=used_stub,
                latency_ms=latency_ms,
                error=error,
                model_version=_version_of(out),
                warning=STUB_WARNING[model] if used_stub or stub_version else None,
                cache_hits=len(hits),
                stub_version=stub_version,
            )
        )

    # ------------------------------------------------------------------ cache
    def _cache_keys(self, model: str, items: Items, use: CacheUse) -> list[str | None]:
        """Section 5 key per item; all None when this call does not use the cache."""
        if (
            use == "bypass"
            or self.cache is None
            or model not in MODEL_TTL_S
            or self.use_stub(model)  # stub answers are never cached (module docstring)
        ):
            return [None] * len(items)
        return [cache_key(model, item) for item in items]

    def _cached(self, model: str, keys: list[str | None]) -> dict[int, dict[str, Any]]:
        """{position: output} for the items found in the cache, from real answers only."""
        wanted = [(n, k) for n, k in enumerate(keys) if k is not None]
        if not wanted or self.cache is None:
            return {}
        expected = self.expected_version(model)
        if expected is None:
            return {}  # no version known yet (fresh process, no registry): trust no entry
        entries = self.cache.get_many([k for _, k in wanted])
        hits: dict[int, dict[str, Any]] = {}
        for (n, _), entry in zip(wanted, entries, strict=True):
            if entry is None or entry.get("source") != CACHE_SOURCE:
                continue
            output = entry.get("output")
            if not isinstance(output, dict) or _is_stub_version(output):
                continue  # a stub's answer is never served from the cache (written by an old build)
            if output.get("model_version") != expected:
                continue  # written by another model version (before a switch or rollback)
            hits[n] = output
        if hits:
            try:
                validate_payload(model, "output", {"items": list(hits.values())})
            except ContractError as exc:
                log.warning("cached %s answers ignored: %s", model, exc)
                return {}
        return hits

    def _store(
        self, model: str, keys: list[str | None], outputs: Items, min_ttl_s: int = 0
    ) -> None:
        ttl = MODEL_TTL_S.get(model, 0)
        if self.cache is None or ttl <= 0:
            return
        ttl = max(ttl, min_ttl_s)  # section 5 lifetime, or longer for a warmed hour (B6)
        entries = [
            (key, _entry(out), ttl)
            for key, out in zip(keys, outputs, strict=True)
            if key is not None and not _is_stub_version(out)  # stub answers are never cached
        ]
        self.cache.set_many(entries)

    def expected_version(self, model: str) -> str | None:
        """The only model_version the cache may serve for `model` (module docstring)."""
        registered = current_version(self.registry_path, model) if self.registry_path else None
        return registered or self._live_versions.get(model)

    def _remember_version(self, model: str, outputs: Items) -> None:
        version = next(
            (str(o["model_version"]) for o in outputs if o.get("model_version") is not None
             and not _is_stub_version(o)),
            None,
        )  # fmt: skip
        if version is None:
            return
        if self._live_versions.get(model) != version:
            registered = current_version(self.registry_path, model) if self.registry_path else None
            if registered is not None and registered != version:
                log.warning(
                    "model %s answers as %s but registry.json says %s: its cache entries are "
                    "not served until the two agree",
                    model,
                    version,
                    registered,
                )
        self._live_versions[model] = version

    # ------------------------------------------------------------------ internals
    def _call_remote_within_deadline(self, model: str, items: Items) -> Items:
        """The whole remote call, or TimeoutError once MODEL_TIMEOUT_MS has passed.

        ServerUnreachable (no attempt at all) while a recent connection failure holds the server.
        """
        now = time.perf_counter()
        if now < self._held_until[0]:
            left = self._held_until[0] - now
            raise ServerUnreachable(f"ml server unreachable, held for another {left:.0f} s")
        future = self._pool.submit(self._call_remote, model, items)
        try:
            return future.result(timeout=self.timeout_ms / 1000.0)
        except TimeoutError as exc:
            future.cancel()  # a call still queued never starts; a running one is left to finish
            self._hold("no answer within the time limit")
            raise TimeoutError(f"no answer within {self.timeout_ms} ms") from exc
        except _CONNECTION_FAILURES as exc:
            self._hold(f"{type(exc).__name__}: {exc}")
            raise

    def _hold(self, why: str) -> None:
        self._held_until[0] = time.perf_counter() + UNREACHABLE_HOLD_S
        log.warning(
            "ml server %s: %s; answering from the stubs for the next %.0f s",
            self.base_url,
            why,
            UNREACHABLE_HOLD_S,
        )

    def _call_remote(self, model: str, items: Items) -> Items:
        response = self._http.post(f"/predict/{model}", json={"items": items})
        response.raise_for_status()
        payload = response.json()
        validate_payload(model, "output", payload)
        out: Items = payload["items"]
        if len(out) != len(items):
            raise ContractError(f"{model}: expected {len(items)} outputs, got {len(out)}")
        return out

    def _record(self, result: ModelResult) -> ModelResult:
        self.calls.append(result)
        log.info(
            "model=%s used_stub=%s version=%s latency_ms=%d n=%d cache_hits=%d",
            result.model,
            result.used_stub,
            result.model_version,
            result.latency_ms,
            len(result.items),
            result.cache_hits,
        )
        return result


def _entry(output: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": CACHE_SOURCE,
        "model_version": output.get("model_version"),
        "output": output,
    }


def _is_stub_version(output: dict[str, Any]) -> bool:
    return output.get("model_version") in STUB_VERSIONS


def _version_of(items: Items) -> str | None:
    if not items:
        return None
    version = items[0].get("model_version")
    return str(version) if version is not None else None
