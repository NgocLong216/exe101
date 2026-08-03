from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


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


class SearchRequirement(BaseModel):
    """Một tiêu chí tìm kiếm tự do, không phụ thuộc taxonomy cố định."""

    text: str = Field(min_length=1, max_length=300)
    priority: Literal["hard", "soft"] = "soft"
    evidence_quote: Optional[str] = None

    @field_validator("text")
    @classmethod
    def clean_required_text(cls, value: str) -> str:
        cleaned = " ".join(str(value).split()).strip()
        if not cleaned:
            raise ValueError("requirement text cannot be empty")
        return cleaned

    @field_validator("evidence_quote")
    @classmethod
    def clean_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return " ".join(str(value).split()).strip() or None


class SessionIntent(BaseModel):
    decision: Literal["search", "clarify", "answer"] = "clarify"
    # Compatibility field for callers that have not migrated to ``decision``.
    # It is derived in ``normalize_decision`` and is never the source of truth.
    is_clear: bool = False
    search_query: Optional[str] = None
    clarification_question: Optional[str] = None
    direct_answer: Optional[str] = None
    venue_type: Optional[str] = None
    location: Optional[str] = None
    group_size: Optional[int] = Field(default=None, ge=1)
    occasion: Optional[str] = None
    visit_time: Optional[str] = None
    budget: Optional[str] = None
    hard_constraints: List[str] = Field(default_factory=list)
    soft_preferences: List[str] = Field(default_factory=list)
    requirements: List[SearchRequirement] = Field(default_factory=list)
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

    @model_validator(mode="before")
    @classmethod
    def accept_legacy_clear_flag(cls, data: Any) -> Any:
        """Đọc SessionIntent cũ nhưng không dùng clear flag cho output mới."""
        if isinstance(data, dict) and "decision" not in data:
            copied = dict(data)
            if copied.get("is_clear") and copied.get("search_query"):
                copied["decision"] = "search"
            data = copied
        return data

    @model_validator(mode="after")
    def normalize_decision(self) -> "SessionIntent":
        """Đồng bộ schema mới với các field cũ mà không áp checklist cố định."""
        if not self.requirements:
            self.requirements = [
                *[
                    SearchRequirement(text=item, priority="hard")
                    for item in self.hard_constraints
                ],
                *[
                    SearchRequirement(text=item, priority="soft")
                    for item in self.soft_preferences
                ],
            ]
        else:
            self.hard_constraints = [
                item.text for item in self.requirements if item.priority == "hard"
            ]
            self.soft_preferences = [
                item.text for item in self.requirements if item.priority == "soft"
            ]

        self.search_query = (
            " ".join(self.search_query.split()).strip()
            if self.search_query
            else None
        )
        if self.decision == "search" and self.search_query:
            self.is_clear = True
            self.clarification_question = None
            self.direct_answer = None
        elif self.decision == "search":
            self.decision = "clarify"
            self.is_clear = False
            self.clarification_question = (
                self.clarification_question
                or "Bạn có thể mô tả rõ hơn địa điểm hoặc nhu cầu muốn tìm không?"
            )
        else:
            self.is_clear = False
            self.search_query = None
        return self


PreferenceSource = Literal[
    "explicit_statement",
    "explicit_selection",
    "repeated_request",
    "group_selection",
    "legacy_migration",
    "model_inference",
]


class PreferenceObservation(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    observation_id: Optional[str] = None
    user_id: str
    facet: str = Field(
        validation_alias=AliasChoices("facet", "attribute"),
        min_length=1,
        max_length=80,
    )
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
    model_config = ConfigDict(populate_by_name=True)

    user_id: str
    facet: str = Field(
        validation_alias=AliasChoices("facet", "attribute"),
        min_length=1,
        max_length=80,
    )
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
