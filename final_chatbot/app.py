from fastapi import FastAPI

from models import (
    ChatRequest,
    ChatResponse
)

from memory import sessions

from agent import run_agent
from personalization.store import get_personalization_store

app = FastAPI()

@app.get("/")
def health():
    """Kiểm tra tiến trình API.

    Input: không có. Output: ``{status: ok}``; endpoint không truy cập LLM,
    SerpAPI hay database nên phù hợp cho health check.
    """
    return {"status": "ok"}

@app.post(
    "/chat",
    response_model=ChatResponse
)
def chat(req: ChatRequest):
    """Xử lý một lượt chat HTTP.

    Input: ``ChatRequest`` gồm sessionId, message và userId tùy chọn. Output:
    ``ChatResponse``; tạo state cho session mới, gọi ``run_agent`` rồi lưu lại
    state mới trong bộ nhớ tiến trình.
    """

    session_id = req.sessionId
    user_id = req.userId or session_id

    if session_id not in sessions:

        sessions[session_id] = {

            "messages": [],

            "summary": "",

            "last_results": []
        }

    state = sessions[session_id]

    response, new_state = run_agent(
        state,
        req.message,
        user_id,
        session_id,
        req.userProfile,
        req.latitude,
        req.longitude,
    )

    sessions[session_id] = new_state

    return response


@app.get("/personalization/{user_id}")
def get_personalization(user_id: str):
    """Trả profile sở thích đã tổng hợp.

    Input: ``user_id`` từ URL. Output: JSON gồm ID và preference SQLite đã
    chuẩn hóa; không trả nội dung hội thoại thô.
    """
    preferences = get_personalization_store().list_preferences(user_id)
    return {
        "userId": user_id,
        "preferences": [
            preference.model_dump()
            for preference in preferences
        ],
    }


@app.get("/personalization/{user_id}/audit")
def get_personalization_audit(user_id: str):
    """Trả profile kèm bằng chứng audit.

    Input: ``user_id``. Output: preferences và observations, gồm trạng thái
    xác thực/đoạn trích evidence, phục vụ kiểm tra cá nhân hóa.
    """
    store = get_personalization_store()
    return {
        "userId": user_id,
        "preferences": [
            preference.model_dump()
            for preference in store.list_preferences(user_id)
        ],
        "observations": store.list_observations(user_id),
    }


@app.delete("/personalization/{user_id}")
def delete_personalization(user_id: str):
    """Xóa dữ liệu cá nhân hóa do chatbot tạo.

    Input: ``user_id``. Output: trạng thái và số session mở đã bỏ. Hàm chỉ xóa
    SQLite/in-memory của chatbot, không thay đổi nguồn log gốc.
    """
    get_personalization_store().delete_user_data(user_id)
    session_ids = [
        session_id
        for session_id, state in sessions.items()
        if state.get("user_id") == user_id
    ]
    for session_id in session_ids:
        sessions.pop(session_id, None)
    return {
        "status": "deleted",
        "userId": user_id,
        "deletedActiveSessions": len(session_ids),
        "sourceLogsUntouched": True,
    }
