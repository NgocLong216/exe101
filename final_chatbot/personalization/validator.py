from dataclasses import dataclass
from typing import Optional

from .schemas import PreferenceObservation
from .store import PersonalizationStore
from .taxonomy import (
    MIN_UPDATE_CONFIDENCE,
    UNCERTAIN_CONFIDENCE,
    canonical_attribute,
    normalize_text,
)


@dataclass
class ValidationResult:
    status: str
    reason: Optional[str]
    observation: PreferenceObservation

    @property
    def can_update_profile(self) -> bool:
        """Trả ``True`` chỉ cho observation đã qua mọi kiểm tra và được accepted."""
        return self.status == "accepted"


def validate_observation(
    observation: PreferenceObservation,
    store: PersonalizationStore,
) -> ValidationResult:
    """Xác thực taxonomy, evidence và mức tin cậy của một observation.

    Input: observation do extractor tạo và store chứa event gốc. Output:
    ``ValidationResult`` với accepted/rejected/uncertain/session_only. Hàm đòi
    quote nguyên văn nằm trong user event, không cho model inference tự tạo
    preference dài hạn và yêu cầu ba event cho repeated request.
    """
    canonical = canonical_attribute(observation.attribute)
    if not canonical:
        return ValidationResult("rejected", "attribute_not_in_taxonomy", observation)
    observation.attribute = canonical

    if not observation.evidence_event_ids:
        return ValidationResult("rejected", "missing_evidence", observation)

    missing_evidence = [
        event_id
        for event_id in observation.evidence_event_ids
        if not store.event_exists(event_id, observation.user_id)
    ]
    if missing_evidence:
        return ValidationResult(
            "rejected",
            f"evidence_not_found:{','.join(missing_evidence)}",
            observation,
        )

    evidence_events = [
        store.get_event(event_id)
        for event_id in observation.evidence_event_ids
    ]
    for event_id, event in zip(observation.evidence_event_ids, evidence_events):
        if not event or event.actor_type != "user":
            return ValidationResult(
                "rejected",
                f"evidence_is_not_user_text:{event_id}",
                observation,
            )
        quote = normalize_text(observation.evidence_quotes.get(event_id, ""))
        event_text = normalize_text(str((event.payload or {}).get("text") or ""))
        if not quote:
            return ValidationResult(
                "rejected",
                f"missing_evidence_quote:{event_id}",
                observation,
            )
        if quote not in event_text:
            return ValidationResult(
                "rejected",
                f"evidence_quote_not_found:{event_id}",
                observation,
            )

    if (
        observation.source == "repeated_request"
        and len(set(observation.evidence_event_ids)) < 3
    ):
        return ValidationResult(
            "rejected",
            "repeated_request_requires_three_events",
            observation,
        )

    if observation.scope == "session":
        return ValidationResult("session_only", "temporary_intent", observation)

    if (
        observation.source == "model_inference"
        and observation.scope == "long_term"
    ):
        return ValidationResult(
            "rejected",
            "model_inference_cannot_create_long_term_preference",
            observation,
        )

    if observation.confidence < UNCERTAIN_CONFIDENCE:
        return ValidationResult("rejected", "confidence_too_low", observation)

    if observation.confidence < MIN_UPDATE_CONFIDENCE:
        return ValidationResult("uncertain", "below_update_threshold", observation)

    return ValidationResult("accepted", None, observation)
