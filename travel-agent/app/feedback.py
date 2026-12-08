"""Agent 9: Persistent Anonymized Feedback & Monitoring Service.

- Persists strictly anonymized passenger crowd/boarding observations
  (route_id, stop_id, time, crowd, could_board) in local SQLite (`FEEDBACK_DB_PATH`,
  default `data/feedback.sqlite3`) without storing personal or sensitive user data.
- Aggregates user-submitted observations by route and stop and generates conservative,
  deduplicated alerts only when sufficient observational evidence exists.
- Processes optional simulated live delay, cancellation, and crowd_surge events
  clearly tagged as [SIMULATED]. Does NOT perform live public transit tracking.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol

from dotenv import load_dotenv

from app.schemas import (
    AlertItem,
    CrowdFeedback,
    MonitoringInput,
    MonitoringResponse,
)

load_dotenv()
logger = logging.getLogger("travel_agent.feedback")

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_FEEDBACK_DB_PATH = "data/feedback.sqlite3"
HIGH_CROWD_LEVELS = frozenset({"High", "Packed"})


class FeedbackStorageError(RuntimeError):
    """Raised when feedback persistence or retrieval fails."""


@dataclass(frozen=True)
class MonitoringConfig:
    """Conservative local heuristic thresholds for feedback-derived alerts.

    NOTE: These defaults are local prototype heuristics only, NOT official
    public transport service standards.
    """

    min_observations_for_alert: int = 2
    high_crowd_ratio_threshold: float = 0.60
    could_not_board_count_threshold: int = 2


def _normalize_timestamp(dt: datetime) -> str:
    aware = dt.astimezone(IST) if dt.tzinfo is not None else dt.replace(tzinfo=IST)
    return aware.isoformat()


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(IST) if parsed.tzinfo is not None else parsed.replace(tzinfo=IST)


def _public_record(row: dict[str, Any], include_metadata: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "route_id": row["route_id"],
        "stop_id": row["stop_id"],
        "time": row["time"],
        "crowd": row["crowd"],
        "could_board": bool(row["could_board"]),
    }
    if include_metadata:
        out["source"] = row.get("source", "user_submitted")
    return out


class FeedbackRepository(Protocol):
    """Minimal repository contract for anonymized crowd feedback storage."""

    def initialize(self) -> None: ...

    def save(self, feedback: CrowdFeedback, source: str = "user_submitted") -> tuple[dict[str, Any], bool]: ...

    def list_observations(
        self,
        *,
        route_id: str | None = None,
        stop_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]: ...


class InMemoryFeedbackRepository:
    """Optional in-memory repository suitable only for isolated ephemeral tests."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._rows: list[dict[str, Any]] = []
        self._seen_keys: set[tuple[str, str, str, str, bool]] = set()

    def initialize(self) -> None:
        return None

    def save(self, feedback: CrowdFeedback, source: str = "user_submitted") -> tuple[dict[str, Any], bool]:
        ts = _normalize_timestamp(feedback.time)
        dedupe_key = (feedback.route_id, feedback.stop_id, ts, feedback.crowd, feedback.could_board)
        row = {
            "route_id": feedback.route_id,
            "stop_id": feedback.stop_id,
            "time": ts,
            "crowd": feedback.crowd,
            "could_board": bool(feedback.could_board),
            "source": source,
        }
        with self._lock:
            if dedupe_key in self._seen_keys:
                return dict(row), False
            self._seen_keys.add(dedupe_key)
            self._rows.append(row)
        return dict(row), True

    def list_observations(
        self,
        *,
        route_id: str | None = None,
        stop_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        since_dt = _parse_timestamp(_normalize_timestamp(since)) if since is not None else None
        until_dt = _parse_timestamp(_normalize_timestamp(until)) if until is not None else None
        with self._lock:
            items = list(self._rows)

        filtered: list[dict[str, Any]] = []
        for row in items:
            if route_id is not None and row["route_id"] != route_id:
                continue
            if stop_id is not None and row["stop_id"] != stop_id:
                continue
            obs_dt = _parse_timestamp(row["time"])
            if since_dt is not None and obs_dt < since_dt:
                continue
            if until_dt is not None and obs_dt > until_dt:
                continue
            filtered.append(dict(row))

        filtered.sort(key=lambda r: _parse_timestamp(r["time"]))
        return filtered[: max(1, min(limit, 5000))]


class SQLiteFeedbackRepository:
    """Thread-safe local SQLite repository for anonymized crowd feedback."""

    _CREATE_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS feedback_observations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        route_id TEXT NOT NULL,
        stop_id TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        crowd TEXT NOT NULL,
        could_board INTEGER NOT NULL CHECK (could_board IN (0, 1)),
        source TEXT NOT NULL DEFAULT 'user_submitted',
        created_at TEXT NOT NULL,
        UNIQUE(route_id, stop_id, observed_at, crowd, could_board)
    );
    """

    _CREATE_INDEX_SQL = """
    CREATE INDEX IF NOT EXISTS idx_feedback_route_stop_time
    ON feedback_observations (route_id, stop_id, observed_at);
    """

    def __init__(self, db_path: Path | str | None = None) -> None:
        raw_path = str(db_path) if db_path is not None else os.getenv("FEEDBACK_DB_PATH", DEFAULT_FEEDBACK_DB_PATH)
        self.db_path = raw_path.strip() or DEFAULT_FEEDBACK_DB_PATH
        self._is_memory = self.db_path == ":memory:"
        self._lock = threading.RLock()
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        if not self._is_memory:
            parent = Path(self.db_path).parent
            if parent and str(parent) != ".":
                parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000;")
        if not self._is_memory:
            conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def initialize(self) -> None:
        with self._lock:
            conn: sqlite3.Connection | None = None
            try:
                conn = self._connect()
                with conn:
                    conn.execute(self._CREATE_TABLE_SQL)
                    conn.execute(self._CREATE_INDEX_SQL)
            except (sqlite3.Error, OSError) as exc:
                raise FeedbackStorageError(f"Failed to initialize feedback database '{self.db_path}': {exc}") from exc
            finally:
                if conn is not None:
                    conn.close()

    def save(self, feedback: CrowdFeedback, source: str = "user_submitted") -> tuple[dict[str, Any], bool]:
        observed_at = _normalize_timestamp(feedback.time)
        created_at = _normalize_timestamp(datetime.now(IST))
        insert_sql = """
        INSERT OR IGNORE INTO feedback_observations
            (route_id, stop_id, observed_at, crowd, could_board, source, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?);
        """
        params = (
            feedback.route_id,
            feedback.stop_id,
            observed_at,
            feedback.crowd,
            1 if feedback.could_board else 0,
            source,
            created_at,
        )
        with self._lock:
            conn: sqlite3.Connection | None = None
            try:
                conn = self._connect()
                with conn:
                    conn.execute(self._CREATE_TABLE_SQL)
                    cursor = conn.execute(insert_sql, params)
                    created = cursor.rowcount > 0
            except (sqlite3.Error, OSError) as exc:
                raise FeedbackStorageError(f"Failed to save feedback observation: {exc}") from exc
            finally:
                if conn is not None:
                    conn.close()

        row = {
            "route_id": feedback.route_id,
            "stop_id": feedback.stop_id,
            "time": observed_at,
            "crowd": feedback.crowd,
            "could_board": bool(feedback.could_board),
            "source": source,
        }
        return row, created

    def list_observations(
        self,
        *,
        route_id: str | None = None,
        stop_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 5000))
        clauses: list[str] = []
        params: list[Any] = []
        if route_id is not None:
            clauses.append("route_id = ?")
            params.append(route_id.strip())
        if stop_id is not None:
            clauses.append("stop_id = ?")
            params.append(stop_id.strip())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query_sql = (
            "SELECT route_id, stop_id, observed_at, crowd, could_board, source "
            f"FROM feedback_observations {where_sql} ORDER BY id ASC LIMIT ?;"
        )
        params.append(safe_limit)

        with self._lock:
            conn: sqlite3.Connection | None = None
            try:
                conn = self._connect()
                rows = conn.execute(query_sql, tuple(params)).fetchall()
            except (sqlite3.Error, OSError) as exc:
                raise FeedbackStorageError(f"Failed to read feedback observations: {exc}") from exc
            finally:
                if conn is not None:
                    conn.close()

        since_dt = _parse_timestamp(_normalize_timestamp(since)) if since is not None else None
        until_dt = _parse_timestamp(_normalize_timestamp(until)) if until is not None else None

        results: list[dict[str, Any]] = []
        for r in rows:
            obs_time = str(r["observed_at"])
            try:
                obs_dt = _parse_timestamp(obs_time)
            except ValueError:
                continue
            if since_dt is not None and obs_dt < since_dt:
                continue
            if until_dt is not None and obs_dt > until_dt:
                continue
            results.append(
                {
                    "route_id": str(r["route_id"]),
                    "stop_id": str(r["stop_id"]),
                    "time": obs_time,
                    "crowd": str(r["crowd"]),
                    "could_board": bool(r["could_board"]),
                    "source": str(r["source"]),
                }
            )
        results.sort(key=lambda item: _parse_timestamp(item["time"]))
        return results


class FeedbackAndMonitoringService:
    """Anonymized crowd feedback persistence and evidence-based monitoring processor."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        repository: FeedbackRepository | None = None,
        config: MonitoringConfig | None = None,
    ) -> None:
        self.config = config or MonitoringConfig()
        self._init_error: str | None = None
        if repository is not None:
            self.repository: FeedbackRepository = repository
        else:
            try:
                self.repository = SQLiteFeedbackRepository(db_path=db_path)
            except FeedbackStorageError as exc:
                logger.warning("Feedback repository initialization deferred after error: %s", exc)
                self._init_error = str(exc)
                self._failed_db_path = db_path
                self.repository = self._make_deferred_repo(db_path)

    def _make_deferred_repo(self, db_path: Path | str | None) -> FeedbackRepository:
        class _DeferredBrokenRepo:
            def __init__(self, path: Path | str | None, err: str) -> None:
                self._path = path
                self._err = err

            def initialize(self) -> None:
                SQLiteFeedbackRepository(db_path=self._path)

            def save(self, feedback: CrowdFeedback, source: str = "user_submitted") -> tuple[dict[str, Any], bool]:
                raise FeedbackStorageError(self._err)

            def list_observations(
                self,
                *,
                route_id: str | None = None,
                stop_id: str | None = None,
                since: datetime | None = None,
                until: datetime | None = None,
                limit: int = 500,
            ) -> list[dict[str, Any]]:
                raise FeedbackStorageError(self._err)

        return _DeferredBrokenRepo(db_path, self._init_error or "Feedback database unavailable")

    def save_feedback_with_status(self, payload: CrowdFeedback | dict) -> tuple[dict[str, Any], bool]:
        """Validate anonymized feedback and persist it; returns (public_row, created)."""
        fb = payload if isinstance(payload, CrowdFeedback) else CrowdFeedback.model_validate(payload)
        saved_row, created = self.repository.save(fb, source="user_submitted")
        return _public_record(saved_row), created

    def save_feedback(self, payload: CrowdFeedback | dict) -> dict[str, Any]:
        """Validate and persistently save strictly anonymized crowd feedback fields."""
        public_row, _created = self.save_feedback_with_status(payload)
        return public_row

    def get_feedback_records(
        self,
        *,
        route_id: str | None = None,
        stop_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        include_metadata: bool = False,
    ) -> list[dict[str, Any]]:
        rows = self.repository.list_observations(
            route_id=route_id,
            stop_id=stop_id,
            since=since,
            until=until,
        )
        return [_public_record(r, include_metadata=include_metadata) for r in rows]

    @staticmethod
    def summarize_observations(observations: list[dict[str, Any]]) -> dict[str, Any]:
        total = len(observations)
        notice = (
            "Derived from persisted user-submitted crowd observations only; "
            "this is NOT a live public transit telemetry feed."
        )
        if total == 0:
            return {
                "total": 0,
                "total_observations": 0,
                "boarded_rate": None,
                "high_crowd_count": 0,
                "could_not_board_count": 0,
                "by_route": {},
                "by_stop": {},
                "by_route_stop": [],
                "by_crowd": {},
                "source": "user_submitted",
                "is_live_transit": False,
                "notice": notice,
            }

        boarded_total = sum(1 for row in observations if row["could_board"])
        high_crowd_total = sum(1 for row in observations if row["crowd"] in HIGH_CROWD_LEVELS)
        could_not_board_total = total - boarded_total
        overall_crowd = dict(Counter(row["crowd"] for row in observations))

        by_route_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        by_stop_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        by_pair_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

        for row in observations:
            by_route_groups[row["route_id"]].append(row)
            by_stop_groups[row["stop_id"]].append(row)
            by_pair_groups[(row["route_id"], row["stop_id"])].append(row)

        def _group_stats(items: list[dict[str, Any]]) -> dict[str, Any]:
            n = len(items)
            boarded = sum(1 for r in items if r["could_board"])
            high_cnt = sum(1 for r in items if r["crowd"] in HIGH_CROWD_LEVELS)
            return {
                "count": n,
                "boarded_rate": round(boarded / n, 2),
                "high_crowd_count": high_cnt,
                "could_not_board_count": n - boarded,
                "by_crowd": dict(Counter(r["crowd"] for r in items)),
                "latest_observation_at": items[-1]["time"],
            }

        by_route = {
            rid: {
                **_group_stats(items),
                "stop_ids": sorted({r["stop_id"] for r in items}),
            }
            for rid, items in sorted(by_route_groups.items())
        }
        by_stop = {
            sid: {
                **_group_stats(items),
                "route_ids": sorted({r["route_id"] for r in items}),
            }
            for sid, items in sorted(by_stop_groups.items())
        }
        by_route_stop = [
            {
                "route_id": rid,
                "stop_id": sid,
                **_group_stats(items),
            }
            for (rid, sid), items in sorted(by_pair_groups.items())
        ]

        return {
            "total": total,
            "total_observations": total,
            "boarded_rate": round(boarded_total / total, 2),
            "high_crowd_count": high_crowd_total,
            "could_not_board_count": could_not_board_total,
            "by_route": by_route,
            "by_stop": by_stop,
            "by_route_stop": by_route_stop,
            "by_crowd": overall_crowd,
            "source": "user_submitted",
            "is_live_transit": False,
            "notice": notice,
        }

    def get_feedback_summary(
        self,
        *,
        route_id: str | None = None,
        stop_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> dict[str, Any]:
        observations = self.repository.list_observations(
            route_id=route_id,
            stop_id=stop_id,
            since=since,
            until=until,
        )
        return self.summarize_observations(observations)

    def generate_feedback_alerts(self, observations: list[dict[str, Any]]) -> list[AlertItem]:
        """Derive deduplicated alerts from persisted observations only when threshold evidence exists."""
        if not observations:
            return []

        cfg = self.config
        by_pair: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for row in observations:
            by_pair[(row["route_id"], row["stop_id"])].append(row)

        alerts: list[AlertItem] = []
        seen_keys: set[tuple[str, str | None, str | None, str]] = set()

        def _add_unique_alert(alert: AlertItem) -> None:
            key = (alert.type, alert.route_id, alert.stop_id, alert.source)
            if key not in seen_keys:
                seen_keys.add(key)
                alerts.append(alert)

        for (rid, sid), items in sorted(by_pair.items()):
            n = len(items)
            if n < cfg.min_observations_for_alert:
                continue

            high_cnt = sum(1 for r in items if r["crowd"] in HIGH_CROWD_LEVELS)
            cant_board_cnt = sum(1 for r in items if not r["could_board"])
            high_ratio = high_cnt / n

            if cant_board_cnt >= cfg.could_not_board_count_threshold:
                reason = (
                    f"{cant_board_cnt} of {n} user-submitted observations reported inability to board "
                    f"at stop {sid} on route {rid} (threshold >= {cfg.could_not_board_count_threshold})."
                )
                _add_unique_alert(
                    AlertItem(
                        type="repeated_unable_to_board",
                        route_id=rid,
                        stop_id=sid,
                        severity="high",
                        source="user_feedback",
                        observation_count=n,
                        reason=reason,
                        message=f"[USER FEEDBACK] Repeated boarding failures reported on {rid} at {sid} ({cant_board_cnt}/{n} reports).",
                        suggested_action="consider_alternate_route",
                    )
                )

            if high_cnt >= cfg.min_observations_for_alert and high_ratio >= cfg.high_crowd_ratio_threshold:
                reason = (
                    f"{high_cnt} of {n} user-submitted observations ({round(high_ratio * 100)}%) reported "
                    f"High/Packed crowding at stop {sid} on route {rid}."
                )
                _add_unique_alert(
                    AlertItem(
                        type="persistent_high_crowd",
                        route_id=rid,
                        stop_id=sid,
                        severity="medium",
                        source="user_feedback",
                        observation_count=n,
                        reason=reason,
                        message=f"[USER FEEDBACK] Sustained crowding reported on {rid} at {sid} ({high_cnt}/{n} High/Packed reports).",
                        suggested_action="wait_next_bus",
                    )
                )

        # Route-level boarding problem across multiple distinct stops when single-stop counts were below stop threshold
        by_route: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in observations:
            by_route[row["route_id"]].append(row)

        for rid, items in sorted(by_route.items()):
            n = len(items)
            distinct_stops = {r["stop_id"] for r in items}
            cant_board_cnt = sum(1 for r in items if not r["could_board"])
            if (
                len(distinct_stops) >= 2
                and n >= cfg.min_observations_for_alert
                and cant_board_cnt >= cfg.could_not_board_count_threshold
                and not any(a.type == "repeated_unable_to_board" and a.route_id == rid for a in alerts)
            ):
                reason = (
                    f"{cant_board_cnt} of {n} user-submitted observations across {len(distinct_stops)} stops "
                    f"on route {rid} reported inability to board."
                )
                _add_unique_alert(
                    AlertItem(
                        type="repeated_unable_to_board",
                        route_id=rid,
                        stop_id=None,
                        severity="high",
                        source="user_feedback",
                        observation_count=n,
                        reason=reason,
                        message=f"[USER FEEDBACK] Repeated boarding failures reported along route {rid} ({cant_board_cnt}/{n} reports).",
                        suggested_action="consider_alternate_route",
                    )
                )

        return alerts

    def get_monitoring_report(
        self,
        *,
        route_id: str | None = None,
        stop_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> MonitoringResponse:
        """Read persisted feedback safely and return summary + evidence-based alerts."""
        try:
            observations = self.repository.list_observations(
                route_id=route_id,
                stop_id=stop_id,
                since=since,
                until=until,
            )
        except FeedbackStorageError as exc:
            logger.warning("Monitoring failed to read feedback DB: %s", exc)
            return MonitoringResponse(
                alerts=[],
                feedback_saved=False,
                status="degraded",
                summary=self.summarize_observations([]),
                warnings=["feedback_storage_unavailable"],
                is_live_transit=False,
            )

        summary = self.summarize_observations(observations)
        alerts = self.generate_feedback_alerts(observations)
        status = "empty" if summary["total_observations"] == 0 else "ok"
        return MonitoringResponse(
            alerts=alerts,
            feedback_saved=False,
            status=status,
            summary=summary,
            warnings=[],
            is_live_transit=False,
        )

    def process_monitoring(self, payload: MonitoringInput | dict) -> MonitoringResponse:
        """Process simulated live events, optional feedback submission, and stored feedback."""
        req = payload if isinstance(payload, MonitoringInput) else MonitoringInput.model_validate(payload)
        warnings: list[str] = []
        feedback_saved = False
        status = "ok"

        if req.feedback is not None:
            try:
                _row, created = self.save_feedback_with_status(req.feedback)
                feedback_saved = True
                if not created:
                    warnings.append("duplicate_feedback_ignored")
            except FeedbackStorageError as exc:
                logger.warning("Feedback save failed during monitoring: %s", exc)
                warnings.append("feedback_save_failed")
                status = "degraded"

        alerts: list[AlertItem] = []
        seen_keys: set[tuple[str, str | None, str | None, str]] = set()

        def _append_unique(alert: AlertItem) -> None:
            key = (alert.type, alert.route_id, alert.stop_id, alert.source)
            if key not in seen_keys:
                seen_keys.add(key)
                alerts.append(alert)

        for event in req.live_events:
            if event.type == "delay":
                delay_min = event.delay_min or 0
                action = "rebook" if delay_min >= 10 else "monitor"
                _append_unique(
                    AlertItem(
                        type="delay",
                        route_id=event.route_id,
                        severity="high" if delay_min >= 10 else "medium",
                        source="simulated_event",
                        reason=f"Simulated delay event of {delay_min} min on route {event.route_id}.",
                        message=f"[SIMULATED] Route {event.route_id} delayed by {delay_min} min.",
                        suggested_action=action,
                    )
                )
            elif event.type == "cancellation":
                _append_unique(
                    AlertItem(
                        type="cancellation",
                        route_id=event.route_id,
                        severity="high",
                        source="simulated_event",
                        reason=f"Simulated cancellation event on route {event.route_id}.",
                        message=f"[SIMULATED] Service on route {event.route_id} cancelled.",
                        suggested_action="rebook",
                    )
                )
            elif event.type == "crowd_surge":
                _append_unique(
                    AlertItem(
                        type="crowd_surge",
                        route_id=event.route_id,
                        severity="medium",
                        source="simulated_event",
                        reason=f"Simulated crowd surge event on route {event.route_id}.",
                        message=f"[SIMULATED] Crowd surge reported on route {event.route_id}.",
                        suggested_action="wait_next_bus",
                    )
                )

        summary: dict[str, Any] = {}
        try:
            observations = self.repository.list_observations()
            summary = self.summarize_observations(observations)
            for fb_alert in self.generate_feedback_alerts(observations):
                _append_unique(fb_alert)
        except FeedbackStorageError as exc:
            logger.warning("Monitoring could not read stored observations: %s", exc)
            warnings.append("feedback_storage_unavailable")
            status = "degraded"
            summary = self.summarize_observations([])

        return MonitoringResponse(
            alerts=alerts,
            feedback_saved=feedback_saved,
            status=status,
            summary=summary,
            warnings=warnings,
            is_live_transit=False,
        )


def run(
    payload: MonitoringInput | dict,
    service: FeedbackAndMonitoringService | None = None,
) -> MonitoringResponse:
    """Agent 9 entry point returning MonitoringResponse."""
    svc = service or FeedbackAndMonitoringService()
    return svc.process_monitoring(payload)
