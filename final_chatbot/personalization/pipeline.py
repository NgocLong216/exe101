import hashlib
import json
from collections import defaultdict
from typing import Any, Dict, List

from .extractor import extract_historical_preference_observations
from .log_adapter import load_firebase_events
from .profile_updater import apply_observations
from .round_builder import build_recommendation_rounds
from .schemas import RecommendationRound
from .store import PersonalizationStore


def _batch_id(
    user_id: str,
    rounds: List[RecommendationRound],
    model_version: str,
) -> str:
    """Tạo ID batch lịch sử ổn định từ user, model và toàn bộ event liên quan."""
    event_ids = sorted(
        event_id
        for round_data in rounds
        for event_id in (
            [
                *round_data.request_event_ids,
                *round_data.bot_response_event_ids,
            ]
            + [
                str(candidate.get("event_id"))
                for candidate in round_data.shown_candidates
                if candidate.get("event_id")
            ]
            + (
                [round_data.selection_evidence_event_id]
                if round_data.selection_evidence_event_id
                else []
            )
        )
    )
    raw = json.dumps(
        [user_id, model_version, event_ids],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return "history_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def ingest_firebase_export(
    export_path: str,
    store: PersonalizationStore,
    llm: Any,
    model_version: str = "gemini-profile-v1",
    batch_size: int = 25,
) -> Dict[str, Any]:
    """Xây SQLite personalization từ một export Firebase giữ nguyên.

    Input: file export, SQLite store, LLM, phiên bản model và batch size.
    Output: thống kê ingest/extraction. LLM trích có cấu trúc theo từng user;
    facet mở và evidence được backend xác thực, batch hoàn tất được lưu để lần
    chạy sau idempotent và không gọi lại LLM cho cùng lịch sử.
    """
    events = load_firebase_events(export_path)
    inserted_events = sum(1 for event in events if store.record_event(event))
    rounds = build_recommendation_rounds(events)

    rounds_by_user: Dict[str, List[RecommendationRound]] = defaultdict(list)
    for round_data in rounds:
        if round_data.user_id and round_data.user_id != "unknown":
            rounds_by_user[round_data.user_id].append(round_data)

    applied = 0
    rejected = 0
    session_only = 0
    llm_batches = 0
    skipped_batches = 0
    extraction_errors = 0
    extraction_error_messages: List[str] = []

    for user_id, user_rounds in rounds_by_user.items():
        for start in range(0, len(user_rounds), max(batch_size, 1)):
            batch_rounds = user_rounds[start:start + max(batch_size, 1)]
            batch_id = _batch_id(user_id, batch_rounds, model_version)
            if store.extraction_batch_completed(batch_id):
                skipped_batches += 1
                continue

            try:
                observations = extract_historical_preference_observations(
                    llm,
                    user_id,
                    batch_rounds,
                )
                llm_batches += 1
                for result in apply_observations(observations, store):
                    if result.can_update_profile:
                        applied += 1
                    elif result.status == "rejected":
                        rejected += 1
                    elif result.status == "session_only":
                        session_only += 1

                event_ids = [
                    event_id
                    for round_data in batch_rounds
                    for event_id in round_data.request_event_ids
                ]
                store.mark_extraction_batch_completed(
                    batch_id,
                    user_id,
                    "firebase_history",
                    event_ids,
                    model_version,
                )
            except Exception as error:
                extraction_errors += 1
                extraction_error_messages.append(
                    f"{type(error).__name__}: {error}"
                )

    return {
        "source_events": len(events),
        "inserted_events": inserted_events,
        "recommendation_rounds": len(rounds),
        "llm_batches": llm_batches,
        "skipped_llm_batches": skipped_batches,
        "extraction_errors": extraction_errors,
        "extraction_error_messages": extraction_error_messages,
        "applied_observations": applied,
        "session_only_observations": session_only,
        "rejected_observations": rejected,
    }
