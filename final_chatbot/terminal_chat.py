"""Interactive terminal client for testing the chatbot without FastAPI.

Requires the same .env values as the API: GOOGLE_API_KEY and SERP_API_KEY.
Run: python terminal_chat.py --user-id demo-user
"""

import argparse
import json
import sys
from typing import Any, Dict, List

from agent import run_agent
from personalization.store import get_personalization_store


def _configure_utf8_console() -> None:
    """Giúp PowerShell/cmd cũ in được tiếng Việt thay vì lỗi CP1252."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")


def _print_places(places: List[Dict[str, Any]]) -> None:
    if not places:
        return
    print("\nĐịa điểm trả về:")
    for position, place in enumerate(places, start=1):
        score = place.get("personalizationScore")
        rating = place.get("rating")
        address = place.get("address") or "Không có địa chỉ"
        print(f"{position}. {place.get('name') or 'Không rõ tên'}")
        print(f"   {address} | rating={rating if rating is not None else 'N/A'}"
              f" | score={score if score is not None else 'N/A'}")
        matched = (
            place.get("scoreBreakdown", {}).get("matched_preferences", [])
        )
        if matched:
            print(f"   Profile match: {', '.join(matched)}")


def _print_profile(user_id: str) -> None:
    preferences = get_personalization_store().list_preferences(user_id)
    if not preferences:
        print("\nChưa có preference đã lưu.")
        return
    print("\nProfile hiện tại:")
    for preference in preferences:
        sentiment = "thích" if preference.score >= 0 else "không thích"
        print(
            f"- {sentiment} [{preference.facet}] {preference.value} "
            f"(score={preference.score:.2f}, confidence={preference.confidence:.2f}, "
            f"status={preference.status})"
        )


def _print_audit(user_id: str) -> None:
    observations = get_personalization_store().list_observations(user_id)
    if not observations:
        print("\nChưa có observation để audit.")
        return
    print("\nAudit observations (mới nhất trước):")
    for observation in observations[:10]:
        print(
            f"- [{observation['validation_status']}] "
            f"{observation['facet']}={observation['value']} "
            f"| source={observation['source']} "
            f"| reason={observation['validation_reason'] or '-'}"
        )
        for quote in observation["evidence_quotes"].values():
            print(f"  evidence: \"{quote}\"")


def _print_last_ranking(state: Dict[str, Any]) -> None:
    places = state.get("last_results") or []
    if not places:
        print("\nChưa có kết quả tìm kiếm trong session này.")
        return
    print("\nRanking breakdown của lượt tìm gần nhất:")
    for position, place in enumerate(places, start=1):
        breakdown = place.get("scoreBreakdown") or {}
        print(
            f"{position}. {place.get('name') or 'Không rõ tên'} "
            f"| final={breakdown.get('final_score', 'N/A')}"
            f" | session={breakdown.get('session_match', 'N/A')}"
            f" | profile={breakdown.get('profile_match', 'N/A')}"
        )
        matched = breakdown.get("matched_preferences") or []
        if matched:
            print(f"   profile facets matched: {', '.join(matched)}")


def main() -> None:
    _configure_utf8_console()
    parser = argparse.ArgumentParser(
        description="Chat trực tiếp với location recommender từ terminal."
    )
    parser.add_argument("--user-id", default="terminal-user")
    parser.add_argument("--session-id", default="terminal-session")
    args = parser.parse_args()

    state: Dict[str, Any] = {
        "messages": [],
        "summary": "",
        "last_results": [],
    }

    print("Terminal chatbot đã sẵn sàng.")
    print("Lệnh: /profile, /audit, /last, /reset, /quit")
    while True:
        try:
            message = input("\nBạn: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nĐã kết thúc.")
            break

        if not message:
            continue
        if message == "/quit":
            print("Đã kết thúc.")
            break
        if message == "/profile":
            _print_profile(args.user_id)
            continue
        if message == "/audit":
            _print_audit(args.user_id)
            continue
        if message == "/last":
            _print_last_ranking(state)
            continue
        if message == "/reset":
            state = {"messages": [], "summary": "", "last_results": []}
            print("Đã xóa context tạm thời của session; profile SQLite vẫn giữ nguyên.")
            continue

        response, state = run_agent(
            state,
            message,
            args.user_id,
            args.session_id,
        )
        print(f"\nBot [{response['status']}]: {response['message']}")
        _print_places(response.get("places") or [])


if __name__ == "__main__":
    main()
