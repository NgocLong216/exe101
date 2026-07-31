import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from .schemas import NormalizedEvent


DEFAULT_BOT_UIDS = {"wego_ai", "bot", "assistant", "chatbot"}


def timestamp_to_iso(timestamp: Any) -> str:
    """Đổi timestamp giây/mili-giây từ Firebase sang ISO UTC; lỗi dùng hiện tại."""
    try:
        numeric = int(timestamp)
        if numeric > 10_000_000_000:
            numeric = numeric / 1000
        return datetime.fromtimestamp(numeric, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return datetime.now(timezone.utc).isoformat()


def normalize_firebase_message(
    group_id: str,
    message_id: str,
    message: Dict[str, Any],
    bot_uids: Optional[Set[str]] = None,
) -> NormalizedEvent:
    """Chuẩn hóa một Firebase message thành event chatbot bất biến.

    Input: group/message ID, payload Firebase và tập bot ID tùy chọn. Output:
    ``NormalizedEvent`` phân loại user text, bot text hoặc map impression;
    không ghi/sửa JSON nguồn.
    """
    known_bots = {uid.lower() for uid in (bot_uids or DEFAULT_BOT_UIDS)}
    sender_uid = str(message.get("senderUid") or "")
    message_type = str(message.get("type") or "").lower()
    is_bot = sender_uid.lower() in known_bots or message_type in {"ai-text", "map"}

    if message_type == "text" and not is_bot:
        event_type = "user_text"
    elif message_type == "ai-text" or (message_type == "text" and is_bot):
        event_type = "bot_text"
    elif message_type == "map":
        event_type = "venue_impression"
    else:
        event_type = "other"

    payload: Dict[str, Any] = {
        "message_type": message_type,
        "sender_name": message.get("senderName"),
    }
    if message.get("text") is not None:
        payload["text"] = str(message.get("text") or "")
    if message_type == "map":
        map_data = message.get("mapData") or {}
        payload["venue"] = {
            "placeId": map_data.get("placeId") or map_data.get("place_id"),
            "name": map_data.get("title"),
            "address": map_data.get("description"),
            "lat": map_data.get("lat"),
            "lng": map_data.get("lng"),
            "thumbnail": map_data.get("imageUri"),
        }

    return NormalizedEvent(
        event_id=message_id,
        group_id=group_id,
        user_id=None if is_bot else sender_uid or None,
        actor_type="bot" if is_bot else ("user" if sender_uid else "unknown"),
        event_type=event_type,
        payload=payload,
        timestamp=timestamp_to_iso(message.get("timestamp")),
    )


def load_firebase_events(
    export_path: str,
    bot_uids: Optional[Set[str]] = None,
) -> List[NormalizedEvent]:
    """Đọc export Firebase thành event đã sort mà không thay đổi file nguồn.

    Input: đường dẫn JSON và bot IDs tùy chọn. Output: event theo timestamp,
    sau khi duyệt đúng cấu trúc ``group_chats → group → message``.
    """
    with open(export_path, "r", encoding="utf-8") as handle:
        data = json.load(handle)

    events: List[NormalizedEvent] = []
    for group_id, messages in (data.get("group_chats") or {}).items():
        if not isinstance(messages, dict):
            continue
        for message_id, message in messages.items():
            if isinstance(message, dict):
                events.append(
                    normalize_firebase_message(
                        str(group_id),
                        str(message_id),
                        message,
                        bot_uids,
                    )
                )
    return sorted(events, key=lambda event: (event.timestamp, event.event_id))
