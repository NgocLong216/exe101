import math
import re
from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple

from .schemas import ScoreBreakdown, SessionIntent, UserPreference
from .store import PersonalizationStore
from .taxonomy import (
    attribute_matches_place,
    canonical_attribute,
    normalize_text,
    place_search_text,
)


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Ép dữ liệu số từ API sang float, lỗi trả giá trị mặc định."""
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    """Ép dữ liệu số từ API sang int, lỗi trả giá trị mặc định."""
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return default


def _quality_score(place: Dict[str, Any]) -> float:
    """Chấm chất lượng 0..1 từ rating (75%) và số review log-scale (25%)."""
    rating = max(0.0, min(_safe_float(place.get("rating")) / 5.0, 1.0))
    reviews = max(_safe_int(place.get("reviews")), 0)
    review_score = min(math.log1p(reviews) / math.log1p(5000), 1.0)
    return 0.75 * rating + 0.25 * review_score


def _session_match(
    place: Dict[str, Any],
    intent: SessionIntent,
) -> float:
    """Tính tỉ lệ các tiêu chí của phiên hiện tại xuất hiện trong candidate."""
    criteria = [
        *intent.hard_constraints,
        *intent.soft_preferences,
    ]
    if not criteria:
        return 1.0
    text = place_search_text(place)
    matched = sum(
        1
        for criterion in criteria
        if normalize_text(criterion) in text
    )
    return matched / len(criteria)


def _profile_match(
    place: Dict[str, Any],
    preferences: List[UserPreference],
) -> Tuple[float, List[str]]:
    """Tính mức khớp profile và trả các attribute thực sự khớp.

    Input: candidate và preference đã xác thực. Output: score 0..1 cùng list
    attribute khớp; preference âm làm giảm điểm thay vì bị bỏ qua.
    """
    if not preferences:
        return 0.5, []

    matched: List[str] = []
    contribution = 0.0
    total_weight = sum(abs(preference.score) for preference in preferences) or 1.0
    for preference in preferences:
        if attribute_matches_place(
            preference.attribute,
            preference.value,
            place,
        ):
            contribution += preference.score
            matched.append(preference.attribute)

    normalized = 0.5 + 0.5 * (contribution / total_weight)
    return max(0.0, min(normalized, 1.0)), matched


def _novelty_score(
    place: Dict[str, Any],
    user_id: str,
    store: Optional[PersonalizationStore],
) -> float:
    """Giảm điểm candidate đã xuất hiện nhiều lần với cùng user."""
    if store is None:
        return 1.0
    venue_id = str(place.get("placeId") or place.get("name") or "")
    exposures = store.venue_exposure_count(user_id, venue_id)
    return 1.0 / (1.0 + 0.35 * exposures)


def _minimum_rating_constraint(intent: SessionIntent) -> Optional[float]:
    """Đọc ngưỡng rating có thể kiểm chứng từ hard constraint, nếu có."""
    for constraint in intent.hard_constraints:
        lowered = normalize_text(constraint)
        match = re.search(r"(?:rating|đánh giá)\s*(?:từ|>=|trên)?\s*(\d(?:\.\d)?)", lowered)
        if match:
            return float(match.group(1))
        if lowered in {"rating cao", "đánh giá cao"}:
            return 4.0
    return None


def filter_hard_constraints(
    places: List[Dict[str, Any]],
    intent: SessionIntent,
) -> List[Dict[str, Any]]:
    """Lọc chỉ các hard constraint có thể kiểm chứng từ dữ liệu candidate.

    Input: candidate và session intent. Output: list đã lọc. Metadata thiếu
    được coi là unknown chứ không phải không đáp ứng, tránh loại sai toàn bộ
    kết quả do Google Maps thiếu amenity/price/opening data.
    """
    minimum_rating = _minimum_rating_constraint(intent)
    filtered = places
    if minimum_rating is not None:
        filtered = [
            place
            for place in filtered
            if _safe_float(place.get("rating")) >= minimum_rating
        ]

    # Only filter a characteristic if it can actually be verified in at least
    # one returned candidate.  Google Maps often omits amenity/atmosphere
    # metadata, and missing data must not be treated as a negative match.
    for constraint in intent.hard_constraints:
        attribute = canonical_attribute(constraint)
        if not attribute:
            continue
        matching = [
            place for place in filtered
            if attribute_matches_place(attribute, True, place)
        ]
        if matching:
            filtered = matching
    return filtered


def rank_places(
    places: List[Dict[str, Any]],
    intent: SessionIntent,
    preferences: List[UserPreference],
    user_id: str,
    store: Optional[PersonalizationStore] = None,
) -> List[Dict[str, Any]]:
    """Xếp hạng candidate bằng nhu cầu phiên, profile, chất lượng và novelty.

    Input: candidate, intent, preference user, user ID và store tùy chọn.
    Output: bản sao candidate đã sort giảm dần, mỗi phần tử có
    ``personalizationScore`` và ``scoreBreakdown`` để API/LLM giải thích được.
    Trọng số hiện tại lần lượt là 45%, 25%, 20%, 10%.
    """
    filtered = filter_hard_constraints(places, intent)
    ranked: List[Dict[str, Any]] = []

    for place in filtered:
        session_score = _session_match(place, intent)
        profile_score, matched = _profile_match(place, preferences)
        quality = _quality_score(place)
        novelty = _novelty_score(place, user_id, store)
        final_score = (
            0.45 * session_score
            + 0.25 * profile_score
            + 0.20 * quality
            + 0.10 * novelty
        )
        breakdown = ScoreBreakdown(
            session_match=session_score,
            profile_match=profile_score,
            quality_score=quality,
            novelty_score=novelty,
            final_score=final_score,
            matched_preferences=matched,
        )
        enriched = deepcopy(place)
        enriched["personalizationScore"] = round(final_score, 6)
        enriched["scoreBreakdown"] = breakdown.model_dump()
        ranked.append(enriched)

    return sorted(
        ranked,
        key=lambda item: item["personalizationScore"],
        reverse=True,
    )
