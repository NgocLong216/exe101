import json
import os
import re
import uuid

from datetime import datetime, timedelta, timezone
from typing import (
    TypedDict,
    Annotated,
    Any,
    Dict,
    Optional,
    List
)

from dotenv import load_dotenv

from pydantic import (
    BaseModel,
    Field
)

from langchain_google_genai import (
    ChatGoogleGenerativeAI
)

from langchain_core.messages import (
    AnyMessage,
    HumanMessage,
    AIMessage,
    SystemMessage,
    RemoveMessage
)

from langgraph.graph import (
    StateGraph,
    START,
    END
)

from langgraph.graph.message import (
    add_messages
)

from personalization.explainer import build_explanation_context
from personalization.candidate_generator import fetch_serpapi_candidates
from personalization.extractor import (
    extract_preference_observations,
    extract_repeated_request_observations,
    extract_session_intent,
)
from personalization.profile_updater import (
    apply_observations,
    profile_prompt_summary,
)
from personalization.ranker import rank_places as controlled_rank_places
from personalization.schemas import NormalizedEvent, SessionIntent, UserPreference
from personalization.store import get_personalization_store

# =====================================================
# ENV
# =====================================================

load_dotenv()

GOOGLE_API_KEY = os.getenv(
    "GOOGLE_API_KEY"
)

SERP_API_KEY = os.getenv(
    "SERP_API_KEY"
)

GEMINI_MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-3-flash-preview"
)

if GOOGLE_API_KEY:
    os.environ["GOOGLE_API_KEY"] = GOOGLE_API_KEY

# =====================================================
# LLM
# =====================================================

_llm = None


def get_llm():
    """Trả về Gemini client dùng chung.

    Input: không có. Output: một ``ChatGoogleGenerativeAI`` được tạo lười và
    cache trong module, tránh khởi tạo lại client ở mỗi node graph.
    """
    global _llm

    if _llm is None:
        _llm = ChatGoogleGenerativeAI(
            model=GEMINI_MODEL,
            temperature=0,
            thinking_level="low",
        )

    return _llm

def content_text(content: Any) -> str:
    """Normalize Gemini 2.x strings and Gemini 3 content blocks to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return str(content or "")
# =====================================================
# PYDANTIC MODELS
# =====================================================

class GpsCoordinates(BaseModel):

    latitude: Optional[float] = None

    longitude: Optional[float] = None


class LocalResult(BaseModel):

    position: Optional[int] = None

    title: Optional[str] = None

    address: Optional[str] = None

    gps_coordinates: Optional[
        GpsCoordinates
    ] = None

    rating: Optional[float] = None

    type: Optional[str] = None


class SearchParameters(BaseModel):

    q: Optional[str] = None

    location: Optional[str] = None


class SerpApiResponse(BaseModel):

    search_parameters: Optional[
        SearchParameters
    ] = None

    local_results: Optional[
        List[LocalResult]
    ] = Field(default_factory=list)


class AgentExtraction(BaseModel):

    decision: str = Field(
        default="clarify",
        description="search, clarify hoặc answer"
    )

    is_clear: bool = Field(
        description="Query đủ rõ chưa"
    )

    rewritten_query: Optional[str] = Field(
        default=None,
        description="Query rewrite"
    )

    clarification_question: Optional[str] = Field(
        default=None,
        description="Câu hỏi hỏi thêm"
    )

    direct_answer: Optional[str] = Field(
        default=None,
        description="Câu trả lời trực tiếp khi không cần tìm địa điểm"
    )

    category: Optional[str] = Field(
        default=None,
        description="Loại địa điểm chính user muốn tìm, ví dụ quán cà phê, nhà hàng Nhật, quán ăn"
    )

    location: Optional[str] = Field(
        default=None,
        description="Khu vực hoặc địa chỉ chính user muốn tìm"
    )

    preferences: List[str] = Field(
        default_factory=list,
        description="Sở thích hoặc tiêu chí phụ do AI rút ra từ query user"
    )

    missing_fields: List[str] = Field(
        default_factory=list,
        description="Các thông tin còn thiếu trước khi search, ví dụ category, location"
    )

    extracted_json: Optional[
        SerpApiResponse
    ] = None


# =====================================================
# STATE
# =====================================================

class AgentState(TypedDict):

    messages: Annotated[
        list[AnyMessage],
        add_messages
    ]

    summary: str

    current_extraction: Optional[
        AgentExtraction
    ]

    real_api_response: Optional[dict]

    profile_summary: Optional[str]

    last_results: List[dict]

    current_intent: Optional[SessionIntent]

    user_latitude: Optional[float]

    user_longitude: Optional[float]

    user_id: Optional[str]

    session_id: Optional[str]

    current_event_id: Optional[str]

    external_preferences: List[UserPreference]


def preferences_from_backend_profile(
        user_id: str,
        profile: Optional[Dict[str, Any]],
) -> List[UserPreference]:
    """Convert the Supabase-backed legacy profile into v2 ranking preferences.

    These preferences are request-scoped and are not persisted into SQLite because
    their original evidence remains owned by Firebase/Supabase.
    """
    if not profile:
        return []

    raw_values: List[tuple[str, Any]] = [
        ("external_tag", value) for value in (profile.get("tags") or [])
    ]
    hobbies = profile.get("hobby_preferences") or {}
    if isinstance(hobbies, dict):
        raw_values.extend(
            ("destination_preference", value)
            for value in (hobbies.get("destinations") or [])
        )
        raw_values.extend(
            ("vibe_preference", value)
            for value in (hobbies.get("vibes") or [])
        )

    now = datetime.now(timezone.utc).isoformat()
    preferences: List[UserPreference] = []
    seen = set()
    for facet, raw_value in raw_values:
        key = (facet, json.dumps(raw_value, ensure_ascii=False, sort_keys=True))
        if raw_value in (None, "") or key in seen:
            continue
        seen.add(key)
        preferences.append(UserPreference(
            user_id=user_id,
            facet=facet,
            value=raw_value,
            score=0.30,
            confidence=0.80,
            observation_count=1,
            first_seen_at=now,
            last_seen_at=now,
            status="active",
        ))

    for place in (profile.get("liked_places") or [])[:5]:
        if not isinstance(place, dict):
            continue
        venue = place.get("placeId") or place.get("name")
        key = ("liked_venue", str(venue))
        if not venue or key in seen:
            continue
        seen.add(key)
        preferences.append(UserPreference(
            user_id=user_id,
            facet="liked_venue",
            value=venue,
            score=0.30,
            confidence=0.80,
            observation_count=1,
            first_seen_at=now,
            last_seen_at=now,
            status="active",
        ))
    return preferences


def combined_preferences(state: AgentState, store) -> List[UserPreference]:
    """Merge SQLite preferences with the request-scoped Supabase profile."""
    stored = store.list_preferences(
        state.get("user_id") or "anonymous",
        minimum_abs_score=0.10,
    )
    result = list(stored)
    existing = {(item.facet, json.dumps(item.value, sort_keys=True)) for item in stored}
    for item in state.get("external_preferences") or []:
        key = (item.facet, json.dumps(item.value, sort_keys=True))
        if key not in existing:
            result.append(item)
            existing.add(key)
    return result

def get_search_query(extraction: AgentExtraction) -> Optional[str]:
    """Lấy query tìm kiếm từ extraction.

    Input: ``AgentExtraction``. Output: ``rewritten_query`` ưu tiên,
    ``search_parameters.q`` tương thích ngược, hoặc ``None`` nếu chưa đủ dữ kiện.
    """
    if extraction.rewritten_query:
        return extraction.rewritten_query

    if (
        extraction.extracted_json
        and extraction.extracted_json.search_parameters
    ):
        return extraction.extracted_json.search_parameters.q

    return None


def get_place_type(place: dict) -> str:
    """Chuẩn hóa loại địa điểm.

    Input: dict candidate. Output: chuỗi ``types`` được ghép lại hoặc trường
    ``type``; dùng để xử lý được cả hai cấu trúc dữ liệu SerpAPI.
    """
    place_types = place.get("types")

    if isinstance(place_types, list):
        return ", ".join(place_types)

    return place.get("type") or ""


def profile_keywords(profile_summary: Optional[str]) -> List[str]:
    """Tách token có ích từ tóm tắt profile cũ.

    Input: text profile hoặc ``None``. Output: token dài từ ba ký tự trở lên
    sau khi bỏ các từ nhãn chung. Hàm này chỉ phục vụ bộ rank tương thích cũ.
    """
    if not profile_summary:
        return []

    ignored = {
        "tags",
        "liked",
        "places",
        "khong",
        "không",
        "profile",
        "nguoi",
        "người",
        "dung",
        "dùng"
    }


NEARBY_PATTERN = re.compile(
    r"\b(gần đây|gần tôi|quanh đây|xung quanh|nearby|near by|near me|around me)\b",
    re.IGNORECASE,
)


def requests_nearby_search(text: str) -> bool:
    """Nhận diện yêu cầu tìm quanh vị trí hiện tại bằng tiếng Việt/Anh."""
    return bool(NEARBY_PATTERN.search(text))

    words = re.findall(
        r"[\wÀ-ỹ]+",
        profile_summary.lower()
    )

    return [
        word
        for word in words
        if len(word) >= 3 and word not in ignored
    ]


def safe_float(value, default: float = 0.0) -> float:
    """Ép một giá trị API sang ``float``; trả ``default`` nếu thiếu hoặc lỗi."""
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return default


def safe_int(value, default: int = 0) -> int:
    """Ép một giá trị API sang ``int``; trả ``default`` nếu thiếu hoặc lỗi."""
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return default


def compact_place_for_prompt(place: dict) -> dict:
    """
    Input:
        place: dict địa điểm đã được normalize từ SerpAPI hoặc mock data.

    Output:
        dict chỉ giữ các field cần cho LLM viết câu trả lời.

    Mục đích:
        Giảm token prompt. Frontend vẫn nhận place đầy đủ, nhưng LLM không cần
        nhìn các field nặng như thumbnail, lat, lng, placeId.
    """
    return {
        "name": place.get("name"),
        "address": place.get("address"),
        "rating": place.get("rating"),
        "reviews": place.get("reviews"),
        "hours": place.get("hours"),
        "type": place.get("type"),
        "atmosphere": (place.get("atmosphere") or [])[:4],
        "amenities": (place.get("amenities") or [])[:4]
    }


def compact_places_for_prompt(
        places: Optional[List[dict]],
        limit: int = 3
) -> List[dict]:
    """
    Input:
        places: danh sách địa điểm đầy đủ.
        limit: số địa điểm tối đa gửi vào prompt.

    Output:
        List[dict] đã compact bằng compact_place_for_prompt().

    Mục đích:
        Chỉ gửi top N địa điểm vào LLM để tiết kiệm token. Các địa điểm còn lại
        vẫn có thể được trả về API response nếu cần render ở UI.
    """
    return [
        compact_place_for_prompt(place)
        for place in (places or [])[:limit]
    ]


def compact_json(data: dict) -> str:
    """
    Input:
        data: dict bất kỳ cần nhúng vào prompt.

    Output:
        JSON string không indent và không escape tiếng Việt.

    Mục đích:
        Dùng separators=(',', ':') để giảm token so với json.dumps(..., indent=2).
    """
    return json.dumps(
        data,
        ensure_ascii=False,
        separators=(",", ":")
    )


def short_profile_summary(profile_summary: Optional[str]) -> str:
    """
    Input:
        profile_summary: text profile đã build từ profiles.json.

    Output:
        Chuỗi profile ngắn, tối đa vài dòng đầu.

    Mục đích:
        Không đưa toàn bộ lịch sử dài vào prompt. LLM chỉ cần sở thích/chỗ đã
        thích gần nhất để cá nhân hóa câu trả lời.
    """
    if not profile_summary:
        return "Không có profile người dùng"

    lines = [
        line.strip()
        for line in profile_summary.splitlines()
        if line.strip()
    ]

    return "\n".join(lines[:8]) or "Không có profile người dùng"


def normalize_user_text(text: str) -> str:
    """
    Input:
        text: câu user nhập, có thể bắt đầu bằng @bot.

    Output:
        Text đã bỏ @bot và normalize khoảng trắng.

    Mục đích:
        Chuẩn hóa text nếu cần dùng lại trước khi đưa vào các bước xử lý query.
    """
    return re.sub(
        r"\s+",
        " ",
        text.replace("@bot", " ")
    ).strip()


def ensure_search_requirements(
        extraction: AgentExtraction
) -> AgentExtraction:
    """Đồng bộ decision mà không bắt buộc category/location cố định."""
    if extraction.decision == "search" and extraction.rewritten_query:
        extraction.is_clear = True
        extraction.clarification_question = None
        extraction.direct_answer = None
        return extraction

    extraction.is_clear = False
    extraction.rewritten_query = None
    if extraction.decision == "answer":
        extraction.missing_fields = []
        extraction.clarification_question = None
        if not extraction.direct_answer:
            extraction.direct_answer = (
                "Mình có thể hỗ trợ tìm và so sánh địa điểm khi bạn cần nhé."
            )
        return extraction

    extraction.decision = "clarify"
    if not extraction.clarification_question:
        extraction.clarification_question = (
            "Bạn có thể nói thêm một chi tiết quan trọng để mình tìm đúng hơn không?"
        )
    return extraction


def rank_places(
        places: List[dict],
        profile_summary: Optional[str],
        current_preferences: Optional[List[str]] = None
) -> List[dict]:
    """
    Input:
        places: danh sách địa điểm đã normalize từ SerpAPI hoặc mock data.
        profile_summary: sở thích/lịch sử user ở dạng text ngắn.
        current_preferences: các preference tức thời do LLM rút ra từ query user.

    Output:
        Danh sách places đã sort theo điểm phù hợp giảm dần.

        Mục đích:
        Cá nhân hóa kết quả sau khi đã search rộng. Công thức điểm hiện tại:
        rating + review_score + profile_match_score + current_preference_score.
        Nhờ vậy q vẫn rộng nhưng kết quả ưu tiên đúng nhu cầu phụ của user.
    """
    keywords = profile_keywords(profile_summary)
    current_keywords = [
        keyword.lower()
        for keyword in (current_preferences or [])
        if keyword
    ]

    def score(place: dict) -> float:
        """Tính điểm legacy cho một place từ rating, review và từ khóa profile.

        Input: candidate dict. Output: điểm số thực; hàm lồng này chỉ được dùng
        làm ``key`` cho ``sorted`` trong ``rank_places`` cũ.
        """
        rating = safe_float(place.get("rating"))
        reviews = safe_int(place.get("reviews"))
        text = " ".join([
            str(place.get("name") or ""),
            str(place.get("address") or ""),
            str(place.get("type") or ""),
            " ".join(place.get("atmosphere") or []),
            " ".join(place.get("amenities") or [])
        ]).lower()

        preference_score = sum(
            0.35
            for keyword in keywords
            if keyword in text
        )

        current_preference_score = sum(
            0.9
            for keyword in current_keywords
            if keyword in text
        )

        review_score = min(reviews / 1000, 1.5)

        return rating + review_score + preference_score + current_preference_score

    return sorted(
        places,
        key=score,
        reverse=True
    )


def place_reference_index(user_message: str) -> Optional[int]:
    """Tìm vị trí 0-based mà người dùng nhắc tới.

    Input: câu nhắn người dùng. Output: index candidate cho các cách nói như
    “số 2”, “quán đầu”, hoặc ``None`` nếu không xác định được.
    """
    lowered = user_message.lower()
    patterns = {
        0: ["quán đầu", "địa điểm đầu", "place đầu", "first", "số 1", "thứ 1"],
        1: ["quán thứ 2", "địa điểm thứ 2", "place thứ 2", "second", "số 2"],
        2: ["quán thứ 3", "địa điểm thứ 3", "place thứ 3", "third", "số 3"]
    }

    for index, phrases in patterns.items():
        if any(phrase in lowered for phrase in phrases):
            return index

    match = re.search(r"\b(?:so|số|thu|thứ)\s*(\d+)\b", lowered)
    if match:
        return int(match.group(1)) - 1

    return None


def resolve_liked_place_reference(
        user_message: str,
        liked_place: Optional[dict],
        last_results: Optional[List[dict]]
) -> Optional[dict]:
    """Gắn candidate được người dùng chọn vào observation thích địa điểm.

    Input: câu hiện tại, venue LLM đã trích và danh sách vừa gợi ý. Output:
    bản sao candidate tham chiếu (giữ ``reason``), hoặc venue gốc khi không
    xác định được một vị trí hợp lệ.
    """
    if not last_results:
        return liked_place

    index = place_reference_index(user_message)
    if index is None or index < 0 or index >= len(last_results):
        return liked_place

    selected = dict(last_results[index])
    if liked_place and liked_place.get("reason"):
        selected["reason"] = liked_place.get("reason")

    return selected


# =====================================================
# MEMORY SUMMARY
# =====================================================

def summarize_memory(state: AgentState):
    """Nén lịch sử hội thoại dài.

    Input: state có messages và summary cũ. Output: patch rỗng khi tối đa 6
    tin; nếu dài hơn, trả summary mới và ``RemoveMessage`` để chỉ giữ hai tin
    gần nhất, nhờ đó prompt không tăng vô hạn.
    """

    messages = state["messages"]

    summary = state.get(
        "summary",
        ""
    )

    if len(messages) <= 6:
        return {}

    old_messages = messages[:-2]

    prompt = f"""
    Đây là summary cũ:
    {summary}

    Hãy tóm tắt ngắn gọn
    conversation dưới đây:

    {
        chr(10).join(
            [
                f"{m.type}: {m.content}"
                for m in old_messages
            ]
        )
    }
    """

    response = get_llm().invoke([
        HumanMessage(content=prompt)
    ])

    delete_messages = [

        RemoveMessage(id=m.id)

        for m in old_messages

        if m.id
    ]

    return {
        "summary": content_text(response.content),
        "messages": delete_messages
    }


# =====================================================
# ANALYZE USER QUERY
# =====================================================

def analyze_and_extract(state: AgentState):
    """Phân tích tin nhắn cuối thành session intent có cấu trúc.

    Input: state chứa ngữ cảnh gần, summary, user/session ID. Output:
    ``current_intent`` và ``current_extraction``; intent hợp lệ cũng được lưu
    trong SQLite với hạn dùng hai giờ.
    """

    messages = state["messages"]

    user_query = messages[-1].content

    has_user_location = (
        state.get("user_latitude") is not None
        and state.get("user_longitude") is not None
    )
    if requests_nearby_search(content_text(user_query)) and not has_user_location:
        clarification = (
            "Mình cần quyền truy cập vị trí hiện tại để tìm các địa điểm gần bạn. "
            "Bạn hãy bật chia sẻ vị trí rồi thử lại nhé."
        )
        return {
            "current_intent": SessionIntent(
                decision="clarify",
                is_clear=False,
                clarification_question=clarification,
                missing_fields=["current_location"],
                evidence_event_ids=[
                    state.get("current_event_id") or "unknown-event"
                ],
            ),
            "current_extraction": AgentExtraction(
                decision="clarify",
                is_clear=False,
                clarification_question=clarification,
                missing_fields=["current_location"],
            ),
        }

    summary = state.get(
        "summary",
        ""
    )

    recent_context = "\n".join(
        [f"{m.type}: {m.content}" for m in messages[-4:]]
    )
    intent = extract_session_intent(
        get_llm(),
        user_query,
        state.get("current_event_id") or "unknown-event",
        recent_context,
        summary,
    )
    response = AgentExtraction(
        decision=intent.decision,
        is_clear=intent.is_clear,
        rewritten_query=intent.search_query,
        clarification_question=intent.clarification_question,
        direct_answer=intent.direct_answer,
        category=intent.venue_type,
        location=intent.location,
        preferences=[item.text for item in intent.requirements],
        missing_fields=intent.missing_fields,
    )

    session_id = state.get("session_id")
    user_id = state.get("user_id")
    if session_id and user_id:
        expires_at = (
            datetime.now(timezone.utc) + timedelta(hours=2)
        ).isoformat()
        get_personalization_store().save_session_intent(
            session_id,
            user_id,
            intent,
            expires_at,
        )

    return {
        "current_intent": intent,
        "current_extraction": ensure_search_requirements(response),
    }


# =====================================================
# FETCH SERPAPI
# =====================================================

def fetch_real_data_from_api(
        state: AgentState
):
    """Tìm địa điểm thật và xếp hạng theo hồ sơ đã xác thực.

    Input: state có extraction/intent. Output: ``real_api_response`` và
    ``last_results``. Hàm không gọi SerpAPI khi yêu cầu chưa rõ hay thiếu key;
    khi thành công, candidate được normalize, rank và giới hạn năm kết quả.
    """

    extraction = state[
        "current_extraction"
    ]

    if extraction.decision != "search" or not extraction.is_clear:

        return {
            "real_api_response": None
        }

    query = get_search_query(
        extraction
    )

    if not query:
        return {
            "real_api_response": {
                "error": "Missing search query",
                "local_results": []
            },
            "last_results": []
        }

    if not SERP_API_KEY:
        return {
            "real_api_response": {
                "error": "Missing SERP_API_KEY",
                "local_results": []
            },
            "last_results": []
        }

    print("\nSEARCH START")

    try:
        nearby_search = requests_nearby_search(
            content_text(state["messages"][-1].content)
        )
        places = fetch_serpapi_candidates(
            query,
            SERP_API_KEY,
            latitude=state.get("user_latitude") if nearby_search else None,
            longitude=state.get("user_longitude") if nearby_search else None,
        )

        intent = state.get("current_intent") or SessionIntent(
            decision="search",
            is_clear=extraction.is_clear,
            search_query=query,
            venue_type=extraction.category,
            location=extraction.location,
            soft_preferences=extraction.preferences,
            evidence_event_ids=[
                state.get("current_event_id") or "unknown-event"
            ],
        )
        user_id = state.get("user_id") or "anonymous"
        personalization_store = get_personalization_store()
        structured_preferences = combined_preferences(
            state,
            personalization_store,
        )
        places = controlled_rank_places(
            places,
            intent,
            structured_preferences,
            user_id,
            personalization_store,
            get_llm(),
        )[:5]

        print(
            f"FOUND {len(places)}"
        )

        return {
            "real_api_response": {
                "search_query": query,
                "local_results": places
            },
            "last_results": places
        }

    except Exception as e:

        print("SEARCH ERROR")

        return {
            "real_api_response": {
                "error": str(e),
                "local_results": []
            },
            "last_results": []
        }


# =====================================================
# FINAL RESPONSE
# =====================================================

def provide_additional_info(
        state: AgentState
):
    """Tạo phản hồi cuối ở dạng AI message.

    Input: state có extraction, kết quả tìm và profile. Output: patch state
    chứa message; các nhánh thiếu dữ kiện, lỗi tìm hoặc không có kết quả đều
    trả lời tiếng Việt an toàn thay vì đưa dữ liệu rỗng vào LLM.
    """

    extraction = state[
        "current_extraction"
    ]

    intent = state.get("current_intent")
    if intent and intent.decision == "answer":
        return {
            "messages": [
                AIMessage(content=intent.direct_answer or extraction.direct_answer or "")
            ]
        }

    # NEED MORE INFO
    if extraction.decision == "clarify" or not extraction.is_clear:

        question = (
            extraction
            .clarification_question
            or
            "Mình cần thêm thông tin để tìm địa điểm phù hợp. Bạn có thể cho biết rõ hơn về loại địa điểm, khu vực hoặc mục đích sử dụng không?"
        )

        return {
            "messages": [
                AIMessage(content=question)
            ]
        }

    # FINAL AI RESPONSE

    real_data = state.get(
        "real_api_response",
        {}
    ) or {}

    user_query = state["messages"][-1].content

    search_query = get_search_query(
        extraction
    )

    if not real_data.get("local_results"):
        no_result_text = (
            f"Mình đã tìm kiếm với yêu cầu: \"{search_query}\" nhưng hiện tại chưa tìm được địa điểm phù hợp từ Google Maps. "
            "Bạn có thể thử lại với thêm thông tin về khu vực, loại địa điểm, hoặc ưu tiên rating/giá cả."   
        )
        return {
            "messages": [
                AIMessage(content=no_result_text)
            ]
        }

    sys_prompt = """
    Bạn là AI recommend địa điểm.

    Dựa trên top candidates đã được backend xếp hạng, hãy tổng hợp câu trả lời
    rõ ràng và hữu ích. Giữ nguyên thứ tự candidates; không tự xếp hạng lại.

    Hãy trình bày:
    1. Tóm tắt yêu cầu của user.
    2. Nêu ít nhất 2-3 địa điểm đề xuất, mỗi địa điểm gồm tên, địa chỉ, rating và lý do phù hợp.
    3. Chỉ dùng relevant_preferences được backend cung cấp để giải thích cá nhân hóa.
    4. Nếu dữ liệu thiếu, hãy thông báo rõ và đề nghị user bổ sung thông tin.

    Không bịa dữ liệu, không dùng full chat history và không thêm địa điểm mới.
    """

    intent = state.get("current_intent") or SessionIntent(
        decision="search",
        is_clear=True,
        search_query=search_query,
        venue_type=extraction.category,
        location=extraction.location,
        soft_preferences=extraction.preferences,
    )
    personalization_store = get_personalization_store()
    structured_preferences = combined_preferences(
        state,
        personalization_store,
    )
    explanation_context = build_explanation_context(
        intent,
        real_data.get("local_results") or [],
        structured_preferences,
        3,
    )

    ai_response = get_llm().invoke([

        SystemMessage(
            content=sys_prompt
        ),

        HumanMessage(
            content=f"""
            Original user request:
            {user_query}

            Search query: {search_query}

            Controlled ranking context:
            {explanation_context}
            """
        )
    ])

    return {
        "messages": [
            AIMessage(
                content=content_text(ai_response.content)
            )
        ]
    }


# =====================================================
# ROUTER
# =====================================================

def should_continue(state: AgentState):
    """Chọn nhánh tiếp theo của LangGraph.

    Input: state sau phân tích. Output: ``search`` khi intent đủ rõ, hoặc
    ``respond`` để hỏi thông tin làm rõ.
    """

    extraction = state.get(
        "current_extraction"
    )

    if extraction and extraction.decision != "search":
        return "ask_user"

    return "search"


# =====================================================
# BUILD GRAPH
# =====================================================

builder = StateGraph(
    AgentState
)

builder.add_node(
    "summarize_memory",
    summarize_memory
)

builder.add_node(
    "analyze_and_extract",
    analyze_and_extract
)

builder.add_node(
    "fetch_real_data_from_api",
    fetch_real_data_from_api
)

builder.add_node(
    "provide_additional_info",
    provide_additional_info
)

builder.add_edge(
    START,
    "summarize_memory"
)

builder.add_edge(
    "summarize_memory",
    "analyze_and_extract"
)

builder.add_conditional_edges(
    "analyze_and_extract",
    should_continue,
    {
        "ask_user":
            "provide_additional_info",

        "search":
            "fetch_real_data_from_api"
    }
)

builder.add_edge(
    "fetch_real_data_from_api",
    "provide_additional_info"
)

builder.add_edge(
    "provide_additional_info",
    END
)

agent_app = builder.compile()

def run_agent(
        current_state: dict,
        user_message: str,
        user_id: str,
        session_id: Optional[str] = None,
        user_profile: Optional[Dict[str, Any]] = None,
        user_latitude: Optional[float] = None,
        user_longitude: Optional[float] = None,
):
    """Chạy một lượt chat và cập nhật state phiên.

    Input: state hiện tại, message, ``user_id`` và ``session_id`` tùy chọn.
    Output: tuple ``(response_dict, state_mới)``. Hàm ghi event người dùng,
    chạy graph, trích/xác thực sở thích sau phản hồi, lưu log gợi ý và chỉ trả
    các trường frontend cần. Profile chỉ dùng SQLite, không còn fallback JSON.
    """

    personalization_store = get_personalization_store()
    active_session_id = session_id or user_id
    request_event_id = f"msg_{uuid.uuid4().hex}"
    request_timestamp = datetime.now(timezone.utc).isoformat()
    previous_results = list(current_state.get("last_results", []))

    personalization_store.record_event(
        NormalizedEvent(
            event_id=request_event_id,
            session_id=active_session_id,
            user_id=user_id,
            actor_type="user",
            event_type="user_text",
            payload={"text": user_message},
            timestamp=request_timestamp,
        )
    )

    controlled_profile_summary = profile_prompt_summary(
        user_id,
        personalization_store,
    )

    external_preferences = preferences_from_backend_profile(
        user_id,
        user_profile,
    )
    current_state["profile_summary"] = controlled_profile_summary
    current_state["external_preferences"] = external_preferences
    current_state.setdefault("last_results", [])
    current_state["user_id"] = user_id
    current_state["session_id"] = active_session_id
    current_state["current_event_id"] = request_event_id
    current_state["user_latitude"] = user_latitude
    current_state["user_longitude"] = user_longitude

    state = current_state

    state["messages"].append(
        HumanMessage(
            content=user_message
        )
    )

    state = agent_app.invoke(state)

    last_message = content_text(
        state["messages"][-1].content
    )

    extraction = state.get(
        "current_extraction"
    )

    try:
        observations = extract_preference_observations(
            get_llm(),
            user_id,
            user_message,
            request_event_id,
            previous_results,
        )
        for observation in observations:
            if observation.facet == "liked_venue":
                selected_place = observation.context.get("venue")
                if not selected_place:
                    continue
                personalization_store.record_event(
                    NormalizedEvent(
                        event_id=f"selection:{request_event_id}",
                        session_id=active_session_id,
                        user_id=user_id,
                        actor_type="user",
                        event_type="venue_selected",
                        payload={
                            "evidence_event_id": request_event_id,
                            "venue": selected_place,
                        },
                        timestamp=request_timestamp,
                    )
                )
                break
        apply_observations(observations, personalization_store)
    except Exception as error:
        print(f"CONTROLLED PROFILE UPDATE ERROR: {type(error).__name__}")

    # A repeated request can be an implicit preference even when the user never
    # says "I like". Aggregate only after a search turn and keep the evidence
    # requirement in validator (three distinct user-text events).
    current_intent = state.get("current_intent")
    if current_intent and current_intent.decision == "search":
        try:
            recent_user_events = personalization_store.list_user_text_events(
                user_id,
                limit=30,
            )
            repeated_observations = extract_repeated_request_observations(
                get_llm(),
                user_id,
                recent_user_events,
            )
            apply_observations(repeated_observations, personalization_store)
        except Exception as error:
            print(
                "REPEATED PREFERENCE AGGREGATION ERROR: "
                f"{type(error).__name__}"
            )

    bot_event_id = f"msg_{uuid.uuid4().hex}"
    personalization_store.record_event(
        NormalizedEvent(
            event_id=bot_event_id,
            session_id=active_session_id,
            user_id=user_id,
            actor_type="bot",
            event_type="bot_text",
            payload={"text": last_message},
        )
    )

    real_data_for_log = state.get("real_api_response") or {}
    candidates_for_log = real_data_for_log.get("local_results") or []
    intent_for_log = state.get("current_intent")
    if candidates_for_log and intent_for_log:
        recommendation_request_id = f"req_{uuid.uuid4().hex}"
        for position, candidate in enumerate(candidates_for_log, start=1):
            personalization_store.record_event(
                NormalizedEvent(
                    event_id=(
                        f"impression:{recommendation_request_id}:{position}"
                    ),
                    session_id=active_session_id,
                    user_id=user_id,
                    actor_type="bot",
                    event_type="venue_impression",
                    payload={
                        "request_id": recommendation_request_id,
                        "position": position,
                        "venue": candidate,
                    },
                )
            )
        personalization_store.log_recommendation(
            request_id=recommendation_request_id,
            user_id=user_id,
            session_id=active_session_id,
            request_event_id=request_event_id,
            intent=intent_for_log,
            candidates=candidates_for_log,
        )

    # NEED MORE INFO

    if extraction and extraction.decision == "clarify":

        response = {
            "status":
                "NEED_MORE_INFO",

            "message":
                last_message,

            "places": []
        }

        return response, state

    # COMPLETED

    real_data = state.get(
        "real_api_response",
        {}
    )

    response = {
        "status":
            "COMPLETED",

        "message":
            last_message,

        "places":
            real_data.get(
                "local_results",
                []
            )
    }

    return response, state
