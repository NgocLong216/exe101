"""Seed a realistic, evidence-backed personalization profile for manual tests.

Run:
    python seed_mock_profile.py --user-id mock-personalization-user
    python seed_mock_profile.py --user-id mock-personalization-user --reset
"""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from personalization.extractor import ensure_observation_ids
from personalization.profile_updater import apply_observations
from personalization.schemas import NormalizedEvent, PreferenceObservation
from personalization.store import get_personalization_store


MOCK_SIGNALS: List[Dict[str, Any]] = [
    {
        "facet": "atmosphere",
        "value": "yên tĩnh, ít nhạc, dễ tập trung",
        "direction": "positive",
        "message": "Mình luôn thích quán yên tĩnh, ít nhạc để có thể tập trung.",
    },
    {
        "facet": "work_environment",
        "value": "wifi ổn định và có ổ cắm",
        "direction": "positive",
        "message": "Nếu đi làm việc thì mình ưu tiên wifi ổn định và có ổ cắm.",
    },
    {
        "facet": "accessibility",
        "value": "phù hợp xe lăn, lối đi rộng",
        "direction": "positive",
        "message": "Mình luôn cần địa điểm có lối đi rộng, phù hợp cho xe lăn.",
    },
    {
        "facet": "crowd_level",
        "value": "quá đông và chen chúc",
        "direction": "negative",
        "message": "Mình không thích quán quá đông và chen chúc.",
    },
    {
        "facet": "music_volume",
        "value": "nhạc lớn",
        "direction": "negative",
        "message": "Mình không thích những nơi mở nhạc quá lớn.",
    },
    {
        "facet": "price_preference",
        "value": "giá vừa phải, khoảng dưới 150 nghìn mỗi người",
        "direction": "positive",
        "message": "Mình thường ưu tiên chỗ giá vừa phải, dưới 150 nghìn một người.",
    },
]


def _configure_utf8_console() -> None:
    """Giúp PowerShell/cmd cũ in được tiếng Việt thay vì lỗi CP1252."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    _configure_utf8_console()
    parser = argparse.ArgumentParser(
        description="Tạo mock personalization profile có evidence hợp lệ."
    )
    parser.add_argument("--user-id", default="mock-personalization-user")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Xóa dữ liệu personalization hiện có của user này trước khi seed.",
    )
    args = parser.parse_args()

    store = get_personalization_store()
    if args.reset:
        store.delete_user_data(args.user_id)

    base_time = datetime.now(timezone.utc) - timedelta(days=len(MOCK_SIGNALS))
    observations: List[PreferenceObservation] = []
    for index, signal in enumerate(MOCK_SIGNALS, start=1):
        event_id = f"mock:{args.user_id}:{index}"
        message = signal["message"]
        observed_at = (base_time + timedelta(days=index)).isoformat()
        store.record_event(
            NormalizedEvent(
                event_id=event_id,
                session_id="mock-personalization-session",
                user_id=args.user_id,
                actor_type="user",
                event_type="user_text",
                payload={"text": message},
                timestamp=observed_at,
            )
        )
        observations.append(
            PreferenceObservation(
                user_id=args.user_id,
                facet=signal["facet"],
                value=signal["value"],
                direction=signal["direction"],
                strength=0.95,
                confidence=0.92,
                scope="long_term",
                source="explicit_statement",
                evidence_event_ids=[event_id],
                evidence_quotes={event_id: message},
                observed_at=observed_at,
            )
        )

    selection_event_id = f"mock:{args.user_id}:selection"
    selection_message = "Mình chọn quán số 2 vì không gian yên tĩnh hơn."
    selection_time = datetime.now(timezone.utc).isoformat()
    store.record_event(
        NormalizedEvent(
            event_id=selection_event_id,
            session_id="mock-personalization-session",
            user_id=args.user_id,
            actor_type="user",
            event_type="user_text",
            payload={"text": selection_message},
            timestamp=selection_time,
        )
    )
    observations.append(
        PreferenceObservation(
            user_id=args.user_id,
            facet="liked_venue",
            value="mock-quiet-cafe",
            direction="positive",
            strength=0.80,
            confidence=0.88,
            scope="long_term",
            source="explicit_selection",
            evidence_event_ids=[selection_event_id],
            evidence_quotes={selection_event_id: selection_message},
            context={
                "venue": {
                    "placeId": "mock-quiet-cafe",
                    "name": "Mock Quiet Cafe",
                }
            },
            observed_at=selection_time,
        )
    )

    ensure_observation_ids(observations)
    results = apply_observations(observations, store)
    preferences = store.list_preferences(args.user_id)

    print(f"Seeded profile for user: {args.user_id}")
    print(
        "Results: "
        + ", ".join(result.status for result in results)
    )
    print("\nStored preferences:")
    for preference in preferences:
        print(
            f"- {preference.facet}: {preference.value} "
            f"({preference.score:.2f}, {preference.status})"
        )
    print("\nNext: python terminal_chat.py --user-id " + args.user_id)


if __name__ == "__main__":
    main()
