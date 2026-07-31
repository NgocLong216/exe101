import hashlib
import json
from typing import Any, Dict, List, Optional

from .schemas import (
    PreferenceObservation,
    PreferenceObservationBatch,
    RecommendationRound,
    SessionIntent,
)
from .taxonomy import ATTRIBUTE_TERMS


CLARIFICATION_QUESTIONS = {
    "venue_type": "Bạn muốn tìm loại địa điểm nào?",
    "location": "Bạn muốn tìm ở khu vực nào?",
}


def require_complete_search_brief(intent: SessionIntent) -> SessionIntent:
    """Require a place type and area; let the LLM judge all other details."""
    missing = []
    if not intent.venue_type:
        missing.append("venue_type")
    if not intent.location:
        missing.append("location")
    # The LLM may expose its own semantic gaps (for example ``preference`` or
    # ``occasion``). Preserve those instead of imposing a fixed form.
    for field in intent.missing_fields:
        if field not in missing:
            missing.append(field)
    intent.missing_fields = missing
    if missing:
        intent.is_clear = False
        intent.search_query = None
        if missing[0] in CLARIFICATION_QUESTIONS:
            intent.clarification_question = CLARIFICATION_QUESTIONS[missing[0]]
    elif intent.is_clear:
        # SerpAPI is deliberately queried broadly.  Visit details are used by
        # the controlled backend ranking/filtering step, never appended here.
        intent.search_query = f"{intent.venue_type} {intent.location}"
    else:
        intent.search_query = None
    return intent


def _stable_observation_id(
    user_id: str,
    attribute: str,
    value: Any,
    direction: str,
    evidence_event_ids: List[str],
) -> str:
    """Tạo ID determinisitic từ bằng chứng để cùng observation không bị lặp.

    Input: các thành phần nhận diện observation. Output: ID ``obs_*`` băm
    SHA-256 rút gọn, ổn định giữa các lần chạy với cùng dữ liệu.
    """
    source = json.dumps(
        [user_id, attribute, value, direction, sorted(evidence_event_ids)],
        ensure_ascii=False,
        sort_keys=True,
    )
    return "obs_" + hashlib.sha256(source.encode("utf-8")).hexdigest()[:24]


def ensure_observation_ids(
    observations: List[PreferenceObservation],
) -> List[PreferenceObservation]:
    """Gán stable ID cho từng observation.

    Input: observations do LLM tạo. Output: chính list đó sau khi bổ sung
    ``observation_id``; phục vụ insert idempotent vào SQLite.
    """
    for observation in observations:
        observation.observation_id = _stable_observation_id(
            observation.user_id,
            observation.attribute,
            observation.value,
            observation.direction,
            observation.evidence_event_ids,
        )
    return observations


def safe_session_intent_failure(
    evidence_event_id: Optional[str] = None,
) -> SessionIntent:
    """Tạo intent an toàn khi LLM không trả được structured output.

    Input: event ID tùy chọn. Output: intent ``is_clear=False`` yêu cầu loại
    địa điểm và khu vực; chatbot nhờ vậy hỏi lại thay vì tìm kiếm mơ hồ.
    """
    return SessionIntent(
        is_clear=False,
        search_query=None,
        clarification_question=(
            "Mình chưa phân tích được yêu cầu. Bạn vui lòng cho biết "
            "loại địa điểm và khu vực muốn tìm."
        ),
        missing_fields=["venue_type", "location"],
        evidence_event_ids=[evidence_event_id] if evidence_event_id else [],
    )


def extract_session_intent(
    llm: Any,
    user_message: str,
    evidence_event_id: str,
    recent_context: str = "",
    previous_summary: str = "",
) -> SessionIntent:
    """Dùng LLM trích intent tạm thời từ tin hiện tại và ngữ cảnh.

    Input: LLM, user message, event ID, ngữ cảnh gần và summary cũ. Output:
    ``SessionIntent`` đã kiểm tra tối thiểu venue/location. Khi lỗi LLM, trả
    intent an toàn để luồng chat vẫn tiếp tục được.
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    prompt = """
    Bạn là bộ trích xuất session intent cho chatbot gợi ý địa điểm.

    Hãy xây dựng session intent từ message hiện tại VÀ recent conversation.
    Nếu user đang trả lời câu hỏi ở lượt trước, giữ lại venue_type/location
    và các thông tin đã biết trong recent conversation.

    venue_type và location là hai thông tin tối thiểu bắt buộc.
    Với các đặc điểm còn lại (không gian, tiện ích, mục đích, ngân sách,
    số người, thời điểm...), tự đánh giá bằng ngữ cảnh xem user đã nói đủ để
    đưa gợi ý hữu ích chưa. Không dùng checklist cố định và không hỏi những
    thông tin không cần thiết. Nếu cần hỏi thêm, chỉ hỏi một câu tự nhiên về
    chi tiết có ảnh hưởng nhiều nhất đến gợi ý.

    Quy tắc ra quyết định quan trọng: nếu mới chỉ có venue_type và location
    (ví dụ: "cà phê quận 1") mà chưa có bất kỳ tín hiệu nào về nhu cầu,
    mục đích hoặc đặc tính mong muốn, hãy đặt is_clear=false. Đặt
    missing_fields=["preference"] và hỏi một câu ngắn, mở, chẳng hạn:
    "Bạn ưu tiên không gian để làm việc, trò chuyện hay check-in?".
    Khi user đã nêu ít nhất một tín hiệu hữu ích, hãy tự đánh giá theo toàn bộ
    hội thoại xem có cần hỏi thêm hay có thể tìm kiếm; không yêu cầu người
    dùng trả lời theo một biểu mẫu cố định.
    - hard_constraints: điều bắt buộc
    - soft_preferences: tiêu chí ưu tiên

    Không biến session intent thành sở thích dài hạn.
    Không tự thêm dữ liệu không có bằng chứng.
    search_query chỉ gồm loại địa điểm và khu vực.
    Nếu thiếu venue_type hoặc location, đặt is_clear=false và hỏi cụ thể.
    evidence_event_ids phải chứa ID message hiện tại.
    """
    try:
        structured = llm.with_structured_output(SessionIntent)
        intent = structured.invoke(
            [
                SystemMessage(content=prompt),
                HumanMessage(
                    content=f"""
                    Previous conversation summary:
                    {previous_summary or "Không có"}

                    Recent conversation:
                    {recent_context or "Không có"}

                    Current evidence event id:
                    {evidence_event_id}

                    Current user request:
                    {user_message}
                    """
                ),
            ]
        )
        intent.evidence_event_ids = [evidence_event_id]
        return require_complete_search_brief(intent)
    except Exception:
        return safe_session_intent_failure(evidence_event_id)


def extract_preference_observations(
    llm: Any,
    user_id: str,
    user_message: str,
    evidence_event_id: str,
    last_results: Optional[List[Dict[str, Any]]] = None,
) -> List[PreferenceObservation]:
    """Trích preference có bằng chứng từ đúng một tin nhắn người dùng.

    Input: LLM, user/message/event ID và candidate vừa hiện (nếu có). Output:
    observation có quote/event ID hoặc list rỗng. Lựa chọn candidate rõ ràng
    được thêm ``venue.liked``; ID được gán ổn định trước khi lưu.
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    prompt = """
    Bạn là preference observation extractor.

    Hãy hiểu ngữ nghĩa của message, không dò keyword.

    Chỉ tạo long_term observation khi có bằng chứng rõ về sở thích bền vững,
    điều user tránh, hoặc lựa chọn địa điểm rõ ràng. Một yêu cầu cho hôm nay
    chỉ là scope=session. Không dùng lời bot làm bằng chứng.

    Mỗi observation phải:
    - dùng attribute thuộc taxonomy được cung cấp
    - giữ evidence_event_ids là message ID hiện tại
    - evidence_quotes phải chứa một đoạn trích nguyên văn từ user message,
      key là đúng evidence event ID
    - có strength, confidence, source và direction
    - explicit_statement chỉ khi ý nghĩa câu thể hiện preference rõ
    - model_inference không được đặt scope=long_term

    Nếu user chọn một candidate, trả selected_candidate_position theo vị trí
    1-based. Có thể tạo observation source=explicit_selection cho thuộc tính
    của candidate nếu lựa chọn đủ rõ.

    Nếu không có preference có bằng chứng, trả danh sách rỗng.
    """
    taxonomy = sorted(ATTRIBUTE_TERMS)
    candidates = [
        {
            "position": position,
            "placeId": place.get("placeId"),
            "name": place.get("name"),
            "type": place.get("type"),
            "atmosphere": place.get("atmosphere") or [],
            "amenities": place.get("amenities") or [],
        }
        for position, place in enumerate(last_results or [], start=1)
    ]
    structured = llm.with_structured_output(PreferenceObservationBatch)
    batch = structured.invoke(
        [
            SystemMessage(content=prompt),
            HumanMessage(
                content=f"""
                User id: {user_id}
                Evidence event id: {evidence_event_id}
                Allowed taxonomy: {json.dumps(taxonomy, ensure_ascii=False)}
                Last shown candidates: {json.dumps(candidates, ensure_ascii=False)}
                User message: {user_message}
                """
            ),
        ]
    )

    observations = []
    for observation in batch.observations:
        observation.user_id = user_id
        observation.evidence_event_ids = [evidence_event_id]
        observations.append(observation)

    selected_place = None
    if batch.selected_candidate_position is not None:
        index = batch.selected_candidate_position - 1
        if 0 <= index < len(last_results or []):
            selected_place = (last_results or [])[index]

    if selected_place:
        selected_value = selected_place.get("placeId") or selected_place.get("name")
        if selected_value:
            observations.append(
                PreferenceObservation(
                    user_id=user_id,
                    attribute="venue.liked",
                    value=selected_value,
                    direction="positive",
                    strength=0.65,
                    confidence=0.85,
                    scope="long_term",
                    source="explicit_selection",
                    evidence_event_ids=[evidence_event_id],
                    evidence_quotes={evidence_event_id: user_message},
                    context={"venue": selected_place},
                )
            )

    return ensure_observation_ids(observations)


def extract_historical_preference_observations(
    llm: Any,
    user_id: str,
    rounds: List[RecommendationRound],
) -> List[PreferenceObservation]:
    """Trích preference dài hạn từ các vòng gợi ý lịch sử.

    Input: LLM, user ID và recommendation rounds đã xây dựng từ log. Output:
    observations có stable ID; LLM chỉ được dùng tin user và bằng chứng chọn
    rõ ràng, không xem candidate được hiển thị như một lượt thích tự động.
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    history = []
    for round_data in rounds:
        history.append(
            {
                "round_id": round_data.round_id,
                "user_messages": round_data.user_messages,
                "shown_candidates": [
                    {
                        "position": position,
                        "event_id": candidate.get("event_id"),
                        "placeId": candidate.get("placeId"),
                        "name": candidate.get("name"),
                    }
                    for position, candidate in enumerate(
                        round_data.shown_candidates,
                        start=1,
                    )
                ],
                "selection_evidence_event_id": (
                    round_data.selection_evidence_event_id
                ),
                "explicit_selection": round_data.explicit_selection,
            }
        )

    prompt = """
    Bạn là bộ phân tích profile từ lịch sử tương tác địa điểm.
    Hãy hiểu ngữ nghĩa toàn bộ lịch sử của duy nhất một user; không dùng
    keyword matching.

    Chỉ sinh long_term observation khi:
    - user phát biểu rõ preference positive/negative; hoặc
    - cùng một nhu cầu xuất hiện nhất quán ở ít nhất 3 event khác nhau; hoặc
    - user chọn rõ một candidate đã được hiển thị.

    Yêu cầu một lần phải là scope=session và sẽ không cập nhật profile.
    Không dùng nội dung bot làm evidence. Map chỉ là impression.
    Mỗi long_term observation phải dùng attribute trong taxonomy, trỏ tới
    đúng event ID và kèm evidence_quotes nguyên văn cho từng event ID.
    repeated_request phải có ít nhất 3 evidence event IDs.
    Không suy diễn location trong một request thành location preference dài hạn.
    Nếu không đủ bằng chứng, trả observations rỗng.
    """
    structured = llm.with_structured_output(PreferenceObservationBatch)
    batch = structured.invoke(
        [
            SystemMessage(content=prompt),
            HumanMessage(
                content=f"""
                User id: {user_id}
                Allowed taxonomy:
                {json.dumps(sorted(ATTRIBUTE_TERMS), ensure_ascii=False)}

                Historical rounds:
                {json.dumps(history, ensure_ascii=False)}
                """
            ),
        ]
    )
    for observation in batch.observations:
        observation.user_id = user_id
    return ensure_observation_ids(batch.observations)
