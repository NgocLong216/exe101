import math
from datetime import datetime, timezone
from typing import List, Optional

from .schemas import PreferenceObservation, UserPreference
from .store import PersonalizationStore
from .taxonomy import SOURCE_WEIGHTS
from .validator import ValidationResult, validate_observation


def _parse_time(value: Optional[str]) -> datetime:
    """Đổi ISO timestamp sang datetime UTC; input thiếu/lỗi dùng thời điểm hiện tại."""
    if not value:
        return datetime.now(timezone.utc)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def _recency_decay(last_seen_at: Optional[str], observed_at: str) -> float:
    """Tính hệ số giảm dần theo thời gian giữa hai lần quan sát.

    Input: lần thấy trước và thời điểm observation mới. Output: số 0..1 với
    half-life xấp xỉ 180 ngày, để sở thích cũ giảm ảnh hưởng khi cập nhật.
    """
    previous = _parse_time(last_seen_at)
    current = _parse_time(observed_at)
    days = max((current - previous).total_seconds() / 86_400, 0.0)
    return math.exp(-days / 180.0)


def apply_observation(
    observation: PreferenceObservation,
    store: PersonalizationStore,
) -> ValidationResult:
    """Xác thực rồi ghi một observation vào profile có trọng số.

    Input: observation và store. Output: ``ValidationResult``. Observation
    không hợp lệ/session-only vẫn được audit; observation được chấp nhận mới
    cập nhật điểm profile theo nguồn, confidence, chiều thích/không thích và
    recency. Insert trùng trả trạng thái ``duplicate``.
    """
    result = validate_observation(observation, store)
    if not result.can_update_profile:
        inserted = store.save_observation(
            result.observation,
            result.status,
            result.reason,
        )
        if not inserted:
            return ValidationResult(
                "duplicate",
                "observation_already_processed",
                result.observation,
            )
        return result

    def build_preference(
        current: Optional[UserPreference],
    ) -> UserPreference:
        """Tạo snapshot preference mới từ bản hiện có và một evidence hợp lệ."""
        source_weight = SOURCE_WEIGHTS.get(observation.source, 0.0)
        signed_direction = (
            -1.0 if observation.direction == "negative" else 1.0
        )
        evidence_weight = (
            signed_direction
            * observation.strength
            * observation.confidence
            * source_weight
        )

        old_score = current.score if current else 0.0
        decay = _recency_decay(
            current.last_seen_at if current else None,
            observation.observed_at,
        )
        score = max(
            -1.0,
            min(1.0, old_score * decay + evidence_weight * 0.45),
        )

        old_confidence = current.confidence if current else 0.0
        confidence = max(
            old_confidence * 0.90,
            observation.confidence * source_weight,
        )
        count = (current.observation_count if current else 0) + 1

        if abs(score) >= 0.35 and confidence >= 0.70:
            status = "active"
        elif abs(score) >= 0.10:
            status = "uncertain"
        else:
            status = "inactive"

        return UserPreference(
            user_id=observation.user_id,
            attribute=observation.attribute,
            value=observation.value,
            score=score,
            confidence=confidence,
            observation_count=count,
            first_seen_at=(
                current.first_seen_at
                if current
                else observation.observed_at
            ),
            last_seen_at=observation.observed_at,
            status=status,
        )

    applied = store.apply_accepted_observation(
        observation,
        build_preference,
    )
    if not applied:
        return ValidationResult(
            "duplicate",
            "observation_already_processed",
            result.observation,
        )
    return result


def apply_observations(
    observations: List[PreferenceObservation],
    store: PersonalizationStore,
) -> List[ValidationResult]:
    """Áp dụng lần lượt một batch observation.

    Input: list observation và store. Output: kết quả xác thực tương ứng từng
    observation, nhờ đó caller đếm được applied/rejected/session-only.
    """
    return [apply_observation(observation, store) for observation in observations]


def profile_prompt_summary(
    user_id: str,
    store: PersonalizationStore,
    limit: int = 8,
) -> str:
    """Tạo profile ngắn, an toàn để đưa vào prompt.

    Input: user ID, store, giới hạn số preference. Output: tối đa ``limit``
    dòng preference đủ điểm hoặc thông báo chưa có profile; không gửi evidence
    và lịch sử thô cho LLM.
    """
    preferences = store.list_preferences(
        user_id,
        minimum_abs_score=0.10,
    )[:limit]
    if not preferences:
        return "Không có profile người dùng"

    lines = []
    for preference in preferences:
        sentiment = "thích" if preference.score > 0 else "không thích"
        lines.append(
            f"- {sentiment} {preference.attribute} "
            f"(score={preference.score:.2f}, confidence={preference.confidence:.2f})"
        )
    return "\n".join(lines)
