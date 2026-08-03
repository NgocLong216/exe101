import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

from .schemas import (
    NormalizedEvent,
    PreferenceObservation,
    SessionIntent,
    UserPreference,
    utc_now_iso,
)


DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "personalization.db"
_store = None
_store_lock = threading.Lock()


def _json(value: Any) -> str:
    """Serialize value thành JSON compact, stable-key để lưu/so sánh SQLite."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def preference_value_key(value: Any) -> str:
    """Tạo khóa JSON ổn định cho phần value của composite preference key."""
    return _json(value)


def _observation_context(observation: PreferenceObservation) -> Dict[str, Any]:
    """Gộp context và evidence quotes trước khi persist một observation."""
    context = dict(observation.context)
    context["evidence_quotes"] = dict(observation.evidence_quotes)
    return context


class PersonalizationStore:
    """Cổng SQLite cho dữ liệu cá nhân hóa, không bao giờ ghi lại Firebase log."""

    def __init__(self, db_path: Optional[str] = None):
        """Mở store tại ``db_path``/biến môi trường/default và tạo schema nếu cần."""
        configured_path = db_path or os.getenv("PERSONALIZATION_DB_PATH")
        self.db_path = str(Path(configured_path) if configured_path else DEFAULT_DB_PATH)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Cấp một transaction SQLite an toàn.

        Output: context manager connection WAL; block thành công được commit,
        block lỗi rollback rồi ném lại exception, tránh cập nhật nửa chừng.
        """
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        """Tạo toàn bộ bảng/index sidecar nếu chúng chưa tồn tại.

        Input/output: không có giá trị trả về. Schema tách event, observation,
        profile, session và log recommendation để audit/khôi phục được.
        """
        with self.connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS interaction_events (
                    event_id TEXT PRIMARY KEY,
                    group_id TEXT,
                    session_id TEXT,
                    user_id TEXT,
                    actor_type TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    ingested_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_events_user_time
                ON interaction_events(user_id, timestamp);

                CREATE TABLE IF NOT EXISTS preference_observations (
                    observation_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    attribute TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    strength REAL NOT NULL,
                    confidence REAL NOT NULL,
                    scope TEXT NOT NULL,
                    source TEXT NOT NULL,
                    evidence_event_ids_json TEXT NOT NULL,
                    context_json TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    validation_status TEXT NOT NULL,
                    validation_reason TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_observations_user_attribute
                ON preference_observations(user_id, attribute);

                CREATE TABLE IF NOT EXISTS user_preferences (
                    user_id TEXT NOT NULL,
                    attribute TEXT NOT NULL,
                    value_key TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    score REAL NOT NULL,
                    confidence REAL NOT NULL,
                    observation_count INTEGER NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    PRIMARY KEY (user_id, attribute, value_key)
                );

                CREATE TABLE IF NOT EXISTS session_states (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    intent_json TEXT NOT NULL,
                    constraints_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS recommendation_logs (
                    request_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    request_event_id TEXT,
                    intent_json TEXT NOT NULL,
                    candidates_json TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    selected_venue_id TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_recommendations_user_time
                ON recommendation_logs(user_id, created_at);

                CREATE TABLE IF NOT EXISTS profile_versions (
                    version_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    observation_id TEXT,
                    profile_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS extraction_batches (
                    batch_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    event_ids_json TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def record_event(self, event: NormalizedEvent) -> bool:
        """Lưu event nguồn nếu chưa có.

        Input: ``NormalizedEvent``. Output: ``True`` khi insert mới, ``False``
        khi event ID đã có; đây là nền tảng idempotency cho runtime và rebuild.
        """
        with self.connection() as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO interaction_events (
                    event_id, group_id, session_id, user_id, actor_type,
                    event_type, payload_json, timestamp, ingested_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.group_id,
                    event.session_id,
                    event.user_id,
                    event.actor_type,
                    event.event_type,
                    _json(event.payload),
                    event.timestamp,
                    utc_now_iso(),
                ),
            )
            return cursor.rowcount == 1

    def event_exists(self, event_id: str, user_id: Optional[str] = None) -> bool:
        """Kiểm tra evidence event tồn tại, tùy chọn ràng buộc đúng user."""
        query = "SELECT 1 FROM interaction_events WHERE event_id = ?"
        params: List[Any] = [event_id]
        if user_id:
            query += " AND user_id = ?"
            params.append(user_id)
        with self.connection() as connection:
            return connection.execute(query, params).fetchone() is not None

    def get_event(self, event_id: str) -> Optional[NormalizedEvent]:
        """Đọc event theo ID; trả ``None`` nếu không tồn tại."""
        with self.connection() as connection:
            row = connection.execute(
                """
                SELECT * FROM interaction_events
                WHERE event_id = ?
                """,
                (event_id,),
            ).fetchone()
        if not row:
            return None
        return NormalizedEvent(
            event_id=row["event_id"],
            group_id=row["group_id"],
            session_id=row["session_id"],
            user_id=row["user_id"],
            actor_type=row["actor_type"],
            event_type=row["event_type"],
            payload=json.loads(row["payload_json"]),
            timestamp=row["timestamp"],
        )

    def list_user_text_events(
        self,
        user_id: str,
        limit: int = 30,
    ) -> List[NormalizedEvent]:
        """Lấy các user-text event mới nhất để aggregate preference gián tiếp.

        Input: user ID và giới hạn số event. Output: user message theo thứ tự
        cũ đến mới; không trả bot text để LLM không thể dùng lời bot làm evidence.
        """
        safe_limit = max(1, min(int(limit), 100))
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM interaction_events
                WHERE user_id = ?
                  AND actor_type = 'user'
                  AND event_type = 'user_text'
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (user_id, safe_limit),
            ).fetchall()
        events = [
            NormalizedEvent(
                event_id=row["event_id"],
                group_id=row["group_id"],
                session_id=row["session_id"],
                user_id=row["user_id"],
                actor_type=row["actor_type"],
                event_type=row["event_type"],
                payload=json.loads(row["payload_json"]),
                timestamp=row["timestamp"],
            )
            for row in rows
        ]
        return list(reversed(events))

    def save_observation(
        self,
        observation: PreferenceObservation,
        validation_status: str,
        validation_reason: Optional[str] = None,
    ) -> bool:
        """Lưu observation cùng kết quả validation mà không cập nhật profile.

        Input: observation đã có stable ID, status/reason. Output: ``True`` khi
        insert hoặc nâng accepted từ bản cũ, ``False`` khi đã xử lý; dùng cho
        rejected, uncertain, session-only và audit.
        """
        if not observation.observation_id:
            raise ValueError("observation_id is required before persistence")
        with self.connection() as connection:
            existing = connection.execute(
                """
                SELECT validation_status FROM preference_observations
                WHERE observation_id = ?
                """,
                (observation.observation_id,),
            ).fetchone()
            if existing:
                if (
                    existing["validation_status"] != "accepted"
                    and validation_status == "accepted"
                ):
                    connection.execute(
                        """
                        UPDATE preference_observations
                        SET validation_status = ?, validation_reason = ?
                        WHERE observation_id = ?
                        """,
                        (
                            validation_status,
                            validation_reason,
                            observation.observation_id,
                        ),
                    )
                    return True
                return False

            cursor = connection.execute(
                """
                INSERT INTO preference_observations (
                    observation_id, user_id, attribute, value_json, direction,
                    strength, confidence, scope, source,
                    evidence_event_ids_json, context_json, observed_at,
                    validation_status, validation_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    observation.observation_id,
                    observation.user_id,
                    observation.facet,
                    _json(observation.value),
                    observation.direction,
                    observation.strength,
                    observation.confidence,
                    observation.scope,
                    observation.source,
                    _json(observation.evidence_event_ids),
                    _json(_observation_context(observation)),
                    observation.observed_at,
                    validation_status,
                    validation_reason,
                ),
            )
            return cursor.rowcount == 1

    def apply_accepted_observation(
        self,
        observation: PreferenceObservation,
        preference_builder: Callable[
            [Optional[UserPreference]],
            UserPreference,
        ],
    ) -> bool:
        """Áp dụng observation hợp lệ, profile và version trong một transaction.

        Input: observation accepted và callback tạo preference từ bản hiện có.
        Output: ``True`` khi áp dụng mới, ``False`` nếu đã applied. ``BEGIN
        IMMEDIATE`` ngăn lost update khi các request đồng thời ghi cùng user.
        """
        if not observation.observation_id:
            raise ValueError("observation_id is required before persistence")

        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing_observation = connection.execute(
                """
                SELECT validation_status FROM preference_observations
                WHERE observation_id = ?
                """,
                (observation.observation_id,),
            ).fetchone()
            if (
                existing_observation
                and existing_observation["validation_status"] == "applied"
            ):
                return False

            values = (
                observation.observation_id,
                observation.user_id,
                observation.facet,
                _json(observation.value),
                observation.direction,
                observation.strength,
                observation.confidence,
                observation.scope,
                observation.source,
                _json(observation.evidence_event_ids),
                _json(_observation_context(observation)),
                observation.observed_at,
                "accepted",
                None,
            )
            connection.execute(
                """
                INSERT INTO preference_observations (
                    observation_id, user_id, attribute, value_json, direction,
                    strength, confidence, scope, source,
                    evidence_event_ids_json, context_json, observed_at,
                    validation_status, validation_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(observation_id) DO UPDATE SET
                    validation_status = excluded.validation_status,
                    validation_reason = excluded.validation_reason
                """,
                values,
            )

            current_row = connection.execute(
                """
                SELECT * FROM user_preferences
                WHERE user_id = ? AND attribute = ? AND value_key = ?
                """,
                (
                    observation.user_id,
                    observation.facet,
                    preference_value_key(observation.value),
                ),
            ).fetchone()
            current = (
                self._row_to_preference(current_row)
                if current_row
                else None
            )
            preference = preference_builder(current)
            connection.execute(
                """
                INSERT INTO user_preferences (
                    user_id, attribute, value_key, value_json, score,
                    confidence, observation_count, first_seen_at,
                    last_seen_at, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, attribute, value_key) DO UPDATE SET
                    value_json = excluded.value_json,
                    score = excluded.score,
                    confidence = excluded.confidence,
                    observation_count = excluded.observation_count,
                    last_seen_at = excluded.last_seen_at,
                    status = excluded.status
                """,
                (
                    preference.user_id,
                    preference.facet,
                    preference_value_key(preference.value),
                    _json(preference.value),
                    preference.score,
                    preference.confidence,
                    preference.observation_count,
                    preference.first_seen_at,
                    preference.last_seen_at,
                    preference.status,
                ),
            )
            connection.execute(
                """
                UPDATE preference_observations
                SET validation_status = 'applied'
                WHERE observation_id = ?
                """,
                (observation.observation_id,),
            )

            rows = connection.execute(
                """
                SELECT * FROM user_preferences
                WHERE user_id = ?
                ORDER BY ABS(score) DESC, last_seen_at DESC
                """,
                (observation.user_id,),
            ).fetchall()
            snapshot = [
                self._row_to_preference(row).model_dump()
                for row in rows
            ]
            connection.execute(
                """
                INSERT INTO profile_versions (
                    user_id, observation_id, profile_json, created_at
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    observation.user_id,
                    observation.observation_id,
                    _json(snapshot),
                    utc_now_iso(),
                ),
            )
            return True

    def get_preference(
        self,
        user_id: str,
        facet: str,
        value: Any,
    ) -> Optional[UserPreference]:
        """Đọc một preference theo user, facet và value; không có trả None."""
        with self.connection() as connection:
            row = connection.execute(
                """
                SELECT * FROM user_preferences
                WHERE user_id = ? AND attribute = ? AND value_key = ?
                """,
                (user_id, facet, preference_value_key(value)),
            ).fetchone()
        return self._row_to_preference(row) if row else None

    def upsert_preference(self, preference: UserPreference) -> None:
        """Ghi đè/ghi mới một preference đã tổng hợp (helper quản trị/migration)."""
        with self.connection() as connection:
            connection.execute(
                """
                INSERT INTO user_preferences (
                    user_id, attribute, value_key, value_json, score,
                    confidence, observation_count, first_seen_at,
                    last_seen_at, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, attribute, value_key) DO UPDATE SET
                    value_json = excluded.value_json,
                    score = excluded.score,
                    confidence = excluded.confidence,
                    observation_count = excluded.observation_count,
                    last_seen_at = excluded.last_seen_at,
                    status = excluded.status
                """,
                (
                    preference.user_id,
                    preference.facet,
                    preference_value_key(preference.value),
                    _json(preference.value),
                    preference.score,
                    preference.confidence,
                    preference.observation_count,
                    preference.first_seen_at,
                    preference.last_seen_at,
                    preference.status,
                ),
            )

    def list_preferences(
        self,
        user_id: str,
        minimum_abs_score: float = 0.0,
        statuses: tuple[str, ...] = ("active", "uncertain"),
    ) -> List[UserPreference]:
        """Lấy preference theo độ mạnh và status.

        Input: user ID, ngưỡng điểm tuyệt đối, các status cho phép. Output: list
        sort theo ảnh hưởng và recency giảm dần, dùng bởi ranker/prompt/API.
        """
        placeholders = ",".join("?" for _ in statuses)
        params: List[Any] = [user_id, minimum_abs_score, *statuses]
        with self.connection() as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM user_preferences
                WHERE user_id = ?
                  AND ABS(score) >= ?
                  AND status IN ({placeholders})
                ORDER BY ABS(score) DESC, last_seen_at DESC
                """,
                params,
            ).fetchall()
        return [self._row_to_preference(row) for row in rows]

    def list_observations(self, user_id: str) -> List[Dict[str, Any]]:
        """Lấy audit trail observation của user, mới nhất trước.

        Output: dict đã tách evidence quotes khỏi context để endpoint audit trả
        đúng bằng chứng, trạng thái và lý do validation.
        """
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM preference_observations
                WHERE user_id = ?
                ORDER BY observed_at DESC
                """,
                (user_id,),
            ).fetchall()

        observations = []
        for row in rows:
            context = json.loads(row["context_json"])
            observations.append(
                {
                    "observation_id": row["observation_id"],
                    "facet": row["attribute"],
                    "value": json.loads(row["value_json"]),
                    "direction": row["direction"],
                    "strength": row["strength"],
                    "confidence": row["confidence"],
                    "scope": row["scope"],
                    "source": row["source"],
                    "evidence_event_ids": json.loads(
                        row["evidence_event_ids_json"]
                    ),
                    "evidence_quotes": context.pop("evidence_quotes", {}),
                    "context": context,
                    "observed_at": row["observed_at"],
                    "validation_status": row["validation_status"],
                    "validation_reason": row["validation_reason"],
                }
            )
        return observations

    def save_profile_version(
        self,
        user_id: str,
        observation_id: Optional[str],
    ) -> None:
        """Chụp một phiên bản profile hiện tại cho audit/rollback thủ công."""
        snapshot = [
            preference.model_dump()
            for preference in self.list_preferences(user_id)
        ]
        with self.connection() as connection:
            connection.execute(
                """
                INSERT INTO profile_versions (
                    user_id, observation_id, profile_json, created_at
                ) VALUES (?, ?, ?, ?)
                """,
                (user_id, observation_id, _json(snapshot), utc_now_iso()),
            )

    def save_session_intent(
        self,
        session_id: str,
        user_id: str,
        intent: SessionIntent,
        expires_at: str,
    ) -> None:
        """Lưu intent tạm thời của session với hạn dùng caller cung cấp.

        Input: session/user, intent, ISO expiry. Output: không có; session ID
        được upsert để mỗi lượt phản ánh yêu cầu mới nhất.
        """
        with self.connection() as connection:
            connection.execute(
                """
                INSERT INTO session_states (
                    session_id, user_id, intent_json, constraints_json,
                    updated_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    intent_json = excluded.intent_json,
                    constraints_json = excluded.constraints_json,
                    updated_at = excluded.updated_at,
                    expires_at = excluded.expires_at
                """,
                (
                    session_id,
                    user_id,
                    _json(intent.model_dump()),
                    _json(intent.hard_constraints),
                    utc_now_iso(),
                    expires_at,
                ),
            )

    def log_recommendation(
        self,
        request_id: str,
        user_id: str,
        session_id: str,
        request_event_id: Optional[str],
        intent: SessionIntent,
        candidates: List[Dict[str, Any]],
        model_version: str = "weighted-mvp-v1",
    ) -> None:
        """Ghi candidate đã gợi ý và intent để audit/đo novelty ở lượt sau."""
        with self.connection() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO recommendation_logs (
                    request_id, user_id, session_id, request_event_id,
                    intent_json, candidates_json, model_version,
                    selected_venue_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (
                    request_id,
                    user_id,
                    session_id,
                    request_event_id,
                    _json(intent.model_dump()),
                    _json(candidates),
                    model_version,
                    utc_now_iso(),
                ),
            )

    def extraction_batch_completed(self, batch_id: str) -> bool:
        """Trả liệu batch historical extraction đã hoàn tất để bỏ qua khi chạy lại."""
        with self.connection() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM extraction_batches
                WHERE batch_id = ? AND status = 'completed'
                """,
                (batch_id,),
            ).fetchone()
        return row is not None

    def mark_extraction_batch_completed(
        self,
        batch_id: str,
        user_id: str,
        source: str,
        event_ids: List[str],
        model_version: str,
    ) -> None:
        """Đánh dấu batch history đã hoàn tất sau khi mọi observation đã xử lý."""
        with self.connection() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO extraction_batches (
                    batch_id, user_id, source, event_ids_json,
                    model_version, status, created_at
                ) VALUES (?, ?, ?, ?, ?, 'completed', ?)
                """,
                (
                    batch_id,
                    user_id,
                    source,
                    _json(event_ids),
                    model_version,
                    utc_now_iso(),
                ),
            )

    def venue_exposure_count(self, user_id: str, venue_id: str) -> int:
        """Đếm số lần venue đã xuất hiện trong recommendation log của user."""
        if not venue_id:
            return 0
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT candidates_json FROM recommendation_logs
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchall()
        count = 0
        for row in rows:
            for candidate in json.loads(row["candidates_json"]):
                candidate_id = candidate.get("placeId") or candidate.get("name")
                if str(candidate_id) == str(venue_id):
                    count += 1
        return count

    def delete_user_data(self, user_id: str) -> None:
        """Xóa toàn bộ dữ liệu sidecar của một user, không tác động log nguồn."""
        with self.connection() as connection:
            for table in (
                "interaction_events",
                "preference_observations",
                "user_preferences",
                "session_states",
                "recommendation_logs",
                "profile_versions",
                "extraction_batches",
            ):
                connection.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))

    def clear_all_derived_data(self) -> None:
        """Xóa mọi dữ liệu sidecar chatbot; source logs bên ngoài vẫn nguyên vẹn."""
        with self.connection() as connection:
            for table in (
                "interaction_events",
                "preference_observations",
                "user_preferences",
                "session_states",
                "recommendation_logs",
                "profile_versions",
                "extraction_batches",
            ):
                connection.execute(f"DELETE FROM {table}")

    @staticmethod
    def _row_to_preference(row: sqlite3.Row) -> UserPreference:
        """Đổi một sqlite row ``user_preferences`` thành Pydantic model."""
        return UserPreference(
            user_id=row["user_id"],
            facet=row["attribute"],
            value=json.loads(row["value_json"]),
            score=row["score"],
            confidence=row["confidence"],
            observation_count=row["observation_count"],
            first_seen_at=row["first_seen_at"],
            last_seen_at=row["last_seen_at"],
            status=row["status"],
        )


def get_personalization_store() -> PersonalizationStore:
    """Trả singleton store thread-safe cho runtime.

    Output: cùng một ``PersonalizationStore`` sau lần khởi tạo đầu, giúp các
    endpoint/node dùng chung cấu hình DB mà không đua tạo store.
    """
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = PersonalizationStore()
    return _store
