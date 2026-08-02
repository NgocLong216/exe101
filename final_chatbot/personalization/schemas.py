from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


def utc_now_iso() -> str:
    """Trả thời điểm hiện tại dưới dạng ISO-8601 có timezone UTC."""
    return datetime.now(timezone.utc).isoformat()


class NormalizedEvent(BaseModel):
    event_id: str
    group_id: Optional[str] = None
    session_id: Optional[str] = None
    user_id: Optional[str] = None
    actor_type: Literal["user", "bot", "system", "unknown"] = "unknown"
    event_type: Literal[
        "user_text",
        "bot_text",
        "venue_impression",
        "venue_selected",
        "other",
    ]
    payload: Dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=utc_now_iso)


class RecommendationRound(BaseModel):
    round_id: str
    group_id: str
    user_id: str
    user_name: Optional[str] = None
    started_at: Optional[str] = None
    request_event_ids: List[str] = Field(default_factory=list)
    user_messages: List[Dict[str, Any]] = Field(default_factory=list)
    bot_response_event_ids: List[str] = Field(default_factory=list)
    bot_responses: List[Dict[str, Any]] = Field(default_factory=list)
    shown_candidates: List[Dict[str, Any]] = Field(default_factory=list)
    explicit_selection: Optional[Dict[str, Any]] = None
    selection_evidence_event_id: Optional[str] = None


class SessionIntent(BaseModel):
    is_clear: bool = False
    search_query: Optional[str] = None
    clarification_question: Optional[str] = None
    venue_type: Optional[str] = None
    location: Optional[str] = None
    group_size: Optional[int] = Field(default=None, ge=1)
    occasion: Optional[str] = None
    visit_time: Optional[str] = None
    budget: Optional[str] = None
    hard_constraints: List[str] = Field(default_factory=list)
    soft_preferences: List[str] = Field(default_factory=list)
    missing_fields: List[str] = Field(default_factory=list)
    evidence_event_ids: List[str] = Field(default_factory=list)

    @field_validator("hard_constraints", "soft_preferences")
    @classmethod
    def clean_string_list(cls, value: List[str]) -> List[str]:
        """Chuẩn hóa, bỏ rỗng và bỏ trùng constraint/preference từ LLM.

        Input: list chuỗi. Output: list lowercase giữ thứ tự xuất hiện đầu,
        giúp score/ranking không bị cùng một tiêu chí cộng nhiều lần.
        """
        seen = set()
        cleaned = []
        for item in value:
            normalized = str(item).strip().lower()
            if normalized and normalized not in seen:
                seen.add(normalized)
                cleaned.append(normalized)
        return cleaned


PreferenceSource = Literal[
    "explicit_statement",
    "explicit_selection",
    "repeated_request",
    "group_selection",
    "legacy_migration",
    "model_inference",
]


class PreferenceObservation(BaseModel):
    observation_id: Optional[str] = None
    user_id: str
    attribute: str
    value: Any = True
    direction: Literal["positive", "negative"] = "positive"
    strength: float = Field(default=0.5, ge=0.0, le=1.0)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    scope: Literal["long_term", "session"] = "session"
    source: PreferenceSource = "model_inference"
    evidence_event_ids: List[str] = Field(default_factory=list)
    evidence_quotes: Dict[str, str] = Field(
        description=(
            "Exact user-text quotes keyed by each evidence event ID"
        )
    )
    context: Dict[str, Any] = Field(default_factory=dict)
    observed_at: str = Field(default_factory=utc_now_iso)


class PreferenceObservationBatch(BaseModel):
    observations: List[PreferenceObservation] = Field(default_factory=list)
    selected_candidate_position: Optional[int] = Field(default=None, ge=1)


class UserPreference(BaseModel):
    user_id: str
    attribute: str
    value: Any = True
    score: float = Field(default=0.0, ge=-1.0, le=1.0)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    observation_count: int = Field(default=0, ge=0)
    first_seen_at: str
    last_seen_at: str
    status: Literal["active", "uncertain", "inactive"] = "uncertain"


class ScoreBreakdown(BaseModel):
    session_match: float = 0.0
    profile_match: float = 0.0
    distance_score: Optional[float] = None
    quality_score: float = 0.0
    novelty_score: float = 0.0
    final_score: float = 0.0
    matched_preferences: List[str] = Field(default_factory=list)
