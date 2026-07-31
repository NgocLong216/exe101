import re
from typing import Dict, List, Optional

from .schemas import NormalizedEvent, RecommendationRound


SELECTION_PHRASES = (
    "chọn",
    "chốt",
    "lưu",
    "save",
    "quán này",
    "địa điểm này",
    "đi quán",
)


def referenced_candidate_index(text: str) -> Optional[int]:
    """Đọc chỉ số 0-based của candidate được nhắc trong text, hoặc ``None``."""
    lowered = text.lower()
    named_patterns = {
        0: ("quán đầu", "địa điểm đầu", "đầu tiên", "first", "số 1", "thứ 1"),
        1: ("quán thứ 2", "địa điểm thứ 2", "second", "số 2", "thứ 2"),
        2: ("quán thứ 3", "địa điểm thứ 3", "third", "số 3", "thứ 3"),
    }
    for index, patterns in named_patterns.items():
        if any(pattern in lowered for pattern in patterns):
            return index
    match = re.search(r"\b(?:số|so|thứ|thu)\s*(\d+)\b", lowered)
    return int(match.group(1)) - 1 if match else None


def is_selection_message(text: str) -> bool:
    """Kiểm tra text có động từ thể hiện chọn/lưu địa điểm hay không."""
    lowered = text.lower()
    return any(phrase in lowered for phrase in SELECTION_PHRASES)


def build_recommendation_rounds(
    events: List[NormalizedEvent],
) -> List[RecommendationRound]:
    """Gom interaction events thành từng vòng yêu cầu → bot trả lời → map.

    Input: event đã normalize, có thứ tự thời gian. Output: recommendation
    rounds. Map luôn chỉ là impression; chỉ tin nhắn user nêu rõ ý định và vị
    trí candidate mới được ghi là explicit selection.
    """
    rounds: List[RecommendationRound] = []
    active_by_group: Dict[str, RecommendationRound] = {}

    def finish(group_id: str) -> None:
        """Đóng vòng đang mở của group và thêm nó khi có dữ liệu bot/candidate."""
        current = active_by_group.pop(group_id, None)
        if current and (current.bot_responses or current.shown_candidates):
            rounds.append(current)

    for event in events:
        group_id = event.group_id or ""
        active = active_by_group.get(group_id)

        if event.event_type == "user_text":
            text = str(event.payload.get("text") or "").strip()

            if (
                active
                and active.user_id == event.user_id
                and active.shown_candidates
                and is_selection_message(text)
            ):
                index = referenced_candidate_index(text)
                if index is not None and 0 <= index < len(active.shown_candidates):
                    active.explicit_selection = active.shown_candidates[index]
                    active.selection_evidence_event_id = event.event_id
                finish(group_id)
                if "@bot" not in text.lower():
                    continue
            else:
                finish(group_id)

            active_by_group[group_id] = RecommendationRound(
                round_id=f"round:{event.event_id}",
                group_id=group_id,
                user_id=event.user_id or "unknown",
                user_name=event.payload.get("sender_name"),
                started_at=event.timestamp,
                request_event_ids=[event.event_id],
                user_messages=[
                    {
                        "event_id": event.event_id,
                        "text": text,
                        "timestamp": event.timestamp,
                    }
                ],
            )
            continue

        active = active_by_group.get(group_id)
        if not active:
            continue

        if event.event_type == "bot_text":
            active.bot_response_event_ids.append(event.event_id)
            active.bot_responses.append(
                {
                    "event_id": event.event_id,
                    "text": event.payload.get("text") or "",
                    "timestamp": event.timestamp,
                }
            )
        elif event.event_type == "venue_impression":
            active.shown_candidates.append(
                {
                    "event_id": event.event_id,
                    **(event.payload.get("venue") or {}),
                }
            )

    for group_id in list(active_by_group):
        finish(group_id)

    return rounds
