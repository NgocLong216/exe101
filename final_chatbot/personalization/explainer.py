import json
from typing import Any, Dict, List

from .schemas import SessionIntent, UserPreference


def build_explanation_context(
    intent: SessionIntent,
    candidates: List[Dict[str, Any]],
    preferences: List[UserPreference],
    limit: int = 3,
) -> str:
    """Đóng gói dữ liệu tối thiểu cho LLM giải thích gợi ý.

    Input: session intent, candidate đã xếp hạng và preference đã lưu. Output:
    chuỗi JSON compact gồm top ``limit`` cùng preference thực sự match; không
    gửi toàn bộ profile hoặc candidate không liên quan vào prompt.
    """
    relevant_attributes = {
        attribute
        for candidate in candidates[:limit]
        for attribute in (
            candidate.get("scoreBreakdown", {}).get("matched_preferences", [])
        )
    }
    relevant_preferences = [
        {
            "attribute": preference.attribute,
            "value": preference.value,
            "score": round(preference.score, 3),
            "confidence": round(preference.confidence, 3),
        }
        for preference in preferences
        if preference.attribute in relevant_attributes
    ]
    compact_candidates = [
        {
            "name": candidate.get("name"),
            "address": candidate.get("address"),
            "rating": candidate.get("rating"),
            "reviews": candidate.get("reviews"),
            "hours": candidate.get("hours"),
            "type": candidate.get("type"),
            "atmosphere": (candidate.get("atmosphere") or [])[:4],
            "amenities": (candidate.get("amenities") or [])[:4],
            "score_breakdown": candidate.get("scoreBreakdown"),
        }
        for candidate in candidates[:limit]
    ]
    return json.dumps(
        {
            "session_intent": intent.model_dump(),
            "relevant_preferences": relevant_preferences,
            "top_candidates": compact_candidates,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
