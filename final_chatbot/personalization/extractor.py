import hashlib
import json
from typing import Any, Dict, List, Optional

from .schemas import (
    NormalizedEvent,
    PreferenceObservation,
    PreferenceObservationBatch,
    RecommendationRound,
    SessionIntent,
)
from .taxonomy import normalize_facet


def normalize_intent_decision(intent: SessionIntent) -> SessionIntent:
    """Kiểm tra output hành động mà không áp checklist category/location."""
    # SessionIntent's model validator handles consistency. Revalidate because
    # structured-output adapters may return a model that callers later mutate.
    intent = SessionIntent.model_validate(intent.model_dump())
    if intent.decision == "clarify" and not intent.clarification_question:
        intent.clarification_question = (
            "Bạn có thể nói thêm một chi tiết quan trọng để mình tìm đúng hơn không?"
        )
    if intent.decision == "answer" and not intent.direct_answer:
        intent.direct_answer = (
            "Mình hiểu đây chưa phải yêu cầu tìm địa điểm. Bạn có thể nói rõ "
            "điều bạn muốn mình hỗ trợ thêm nhé."
        )
    return intent


def _stable_observation_id(
    user_id: str,
        facet: str,
    value: Any,
    direction: str,
    evidence_event_ids: List[str],
) -> str:
    """Tạo ID determinisitic từ bằng chứng để cùng observation không bị lặp.

    Input: các thành phần nhận diện observation. Output: ID ``obs_*`` băm
    SHA-256 rút gọn, ổn định giữa các lần chạy với cùng dữ liệu.
    """
    source = json.dumps(
        [user_id, facet, value, direction, sorted(evidence_event_ids)],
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
        normalized_facet = normalize_facet(observation.facet)
        if normalized_facet:
            observation.facet = normalized_facet
        observation.observation_id = _stable_observation_id(
            observation.user_id,
            observation.facet,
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
        decision="clarify",
        is_clear=False,
        search_query=None,
        clarification_question=(
            "Mình chưa phân tích được yêu cầu. Bạn vui lòng cho biết "
            "loại địa điểm và khu vực muốn tìm."
        ),
        missing_fields=[],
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
    ``SessionIntent`` có quyết định search/clarify/answer. Khi lỗi LLM, trả
    intent an toàn để luồng chat hỏi lại thay vì tự đoán.
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    prompt = """
    Bạn là bộ trích xuất session intent cho chatbot gợi ý địa điểm.

    Hãy xây dựng session intent từ message hiện tại VÀ recent conversation.
    Nếu user đang trả lời câu hỏi ở lượt trước, giữ lại venue_type/location
    và các thông tin đã biết trong recent conversation.

    Không dùng checklist cố định. Tự chọn đúng một decision:
    - search: yêu cầu hiện tại đã đủ để tạo một Google Maps query hữu ích.
    - clarify: còn mơ hồ đến mức tìm ngay có khả năng trả sai loại kết quả;
      chỉ hỏi một câu về chi tiết có ảnh hưởng lớn nhất.
    - answer: message là hội thoại/câu hỏi không cần tìm Google Maps.

    Location, loại địa điểm, ngân sách, thời gian hay mục đích đều KHÔNG phải
    field bắt buộc tuyệt đối. Ví dụ "quán cà phê gần tôi" có thể search nếu
    query giữ nguyên ý "near me"; "ăn gì đó ngon" có thể cần clarify.

    Nếu decision=search, search_query phải là query ngắn nhưng đủ nghĩa cho
    Google Maps và có thể chứa các tín hiệu quan trọng/searchable. Nếu
    decision=clarify, trả clarification_question. Nếu decision=answer, trả
    direct_answer.

    requirements là danh sách tiêu chí tự do có evidence_quote, phân loại
    priority=hard hoặc soft theo đúng lời user. Không cần ánh xạ taxonomy.

    Không biến session intent thành sở thích dài hạn.
    Không tự thêm dữ liệu không có bằng chứng.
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
        return normalize_intent_decision(intent)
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
    - facet là một nhãn ngắn, ổn định, mô tả chiều ý nghĩa (ví dụ
      atmosphere, amenity, cuisine, price_sensitivity, occasion, liked_venue).
      Facet là schema mở: không bị giới hạn bởi danh sách có sẵn.
    - value giữ nội dung cụ thể mà user thích/không thích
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
                    facet="liked_venue",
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


def extract_repeated_request_observations(
    llm: Any,
    user_id: str,
    user_events: List[NormalizedEvent],
    limit: int = 3,
) -> List[PreferenceObservation]:
    """Tìm sở thích gián tiếp từ ít nhất ba user request có nghĩa tương tự.

    Input: LLM, user ID và chỉ user-text events theo thời gian. Output: tối đa
    ``limit`` long-term observation source ``repeated_request``. Không tự tạo
    observation từ bot text; validator vẫn kiểm quote/event trước khi profile
    được cập nhật.
    """
    if len(user_events) < 3:
        return []

    from langchain_core.messages import HumanMessage, SystemMessage

    history = [
        {
            "event_id": event.event_id,
            "text": str(event.payload.get("text") or ""),
            "timestamp": event.timestamp,
        }
        for event in user_events
        if str(event.payload.get("text") or "").strip()
    ]
    if len(history) < 3:
        return []

    prompt = """
    Bạn là bộ aggregate preference từ lịch sử YÊU CẦU của một user.

    Hãy chỉ tạo observation khi cùng một nhu cầu/hành vi xuất hiện với nghĩa
    tương tự ở ít nhất BA user events khác nhau. User không cần dùng từ "thích"
    hay "ưu tiên"; ví dụ ba lần tìm chỗ ít ồn để làm việc có thể là một pattern.

    Không tạo preference từ một event đơn lẻ. Không suy ra từ bot response,
    candidate được hiển thị, hay thông tin không có trong user text. Không tạo
    repeated observation nếu một evidence event đã phát biểu preference dài hạn
    trực tiếp như "mình luôn thích..." hoặc "mình ưu tiên..."; trường hợp đó đã
    được extractor từng message xử lý.

    Mỗi observation phải:
    - có facet ngắn, ổn định nhưng schema mở; value mô tả nhu cầu lặp lại;
    - source=repeated_request và scope=long_term;
    - có ít nhất 3 evidence_event_ids từ danh sách được cung cấp;
    - có evidence_quotes nguyên văn tương ứng với TỪNG event ID;
    - chỉ nêu điều được các câu user cùng hỗ trợ, không tự thêm dữ liệu.

    Nếu không có pattern đủ mạnh, trả observations rỗng.
    """
    structured = llm.with_structured_output(PreferenceObservationBatch)
    batch = structured.invoke(
        [
            SystemMessage(content=prompt),
            HumanMessage(
                content=json.dumps(
                    {"user_id": user_id, "user_events": history},
                    ensure_ascii=False,
                )
            ),
        ]
    )
    observations = []
    for observation in batch.observations[:max(1, limit)]:
        observation.user_id = user_id
        observation.source = "repeated_request"
        observation.scope = "long_term"
        observation.context = {
            **observation.context,
            "aggregation": "repeated_user_requests",
        }
        observations.append(observation)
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
    Mỗi observation dùng facet ngắn, ổn định nhưng schema mở; phải trỏ tới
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
                Historical rounds:
                {json.dumps(history, ensure_ascii=False)}
                """
            ),
        ]
    )
    for observation in batch.observations:
        observation.user_id = user_id
    return ensure_observation_ids(batch.observations)
