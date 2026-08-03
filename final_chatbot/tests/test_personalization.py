import tempfile
import unittest
from pathlib import Path

from personalization.extractor import (
    ensure_observation_ids,
    extract_repeated_request_observations,
)
from personalization.profile_updater import apply_observation
from personalization.ranker import (
    SemanticCandidateScore,
    SemanticRankingBatch,
    filter_hard_constraints,
    rank_places,
)
from personalization.schemas import (
    NormalizedEvent,
    PreferenceObservation,
    PreferenceObservationBatch,
    SearchRequirement,
    SessionIntent,
)
from personalization.store import PersonalizationStore


class FlexiblePersonalizationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = PersonalizationStore(
            str(Path(self.temp_dir.name) / "personalization-test.db")
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_search_does_not_require_category_or_location(self):
        intent = SessionIntent(
            decision="search",
            search_query="coffee near me open now",
        )
        self.assertTrue(intent.is_clear)
        self.assertIsNone(intent.venue_type)
        self.assertIsNone(intent.location)

    def test_answer_never_triggers_search(self):
        intent = SessionIntent(
            decision="answer",
            search_query="must be removed",
            direct_answer="Chào bạn!",
        )
        self.assertFalse(intent.is_clear)
        self.assertIsNone(intent.search_query)

    def test_new_facet_can_update_profile_without_allow_list(self):
        event_id = "event-wheelchair"
        message = "Mình luôn ưu tiên chỗ có lối đi cho xe lăn"
        self.store.record_event(
            NormalizedEvent(
                event_id=event_id,
                user_id="u1",
                actor_type="user",
                event_type="user_text",
                payload={"text": message},
            )
        )
        observation = PreferenceObservation(
                user_id="u1",
                facet="Wheelchair Accessibility",
                value="có lối đi cho xe lăn",
                direction="positive",
                strength=1.0,
                confidence=0.9,
                scope="long_term",
                source="explicit_statement",
                evidence_event_ids=[event_id],
                evidence_quotes={event_id: "luôn ưu tiên chỗ có lối đi cho xe lăn"},
        )
        ensure_observation_ids([observation])
        result = apply_observation(observation, self.store)
        self.assertEqual(result.status, "accepted")
        preference = self.store.list_preferences("u1")[0]
        self.assertEqual(preference.facet, "wheelchair_accessibility")
        self.assertEqual(preference.status, "active")

    def test_missing_rating_is_unknown_for_hard_minimum(self):
        intent = SessionIntent(
            decision="search",
            search_query="quán ăn",
            requirements=[
                SearchRequirement(text="rating ít nhất 4.5", priority="hard")
            ],
        )
        places = [
            {"name": "Unknown", "rating": None},
            {"name": "Low", "rating": 4.0},
            {"name": "High", "rating": 4.7},
        ]
        filtered = filter_hard_constraints(places, intent)
        self.assertEqual([place["name"] for place in filtered], ["Unknown", "High"])

    def test_open_requirement_participates_in_fallback_ranking(self):
        intent = SessionIntent(
            decision="search",
            search_query="quán cà phê",
            requirements=[
                SearchRequirement(text="wheelchair accessible", priority="soft")
            ],
        )
        places = [
            {
                "placeId": "a",
                "name": "Accessible Cafe",
                "amenities": ["wheelchair accessible"],
                "rating": 4.2,
                "reviews": 20,
            },
            {
                "placeId": "b",
                "name": "Another Cafe",
                "amenities": [],
                "rating": 4.2,
                "reviews": 20,
            },
        ]
        ranked = rank_places(places, intent, [], "u1", self.store)
        self.assertEqual(ranked[0]["placeId"], "a")

    def test_semantic_scorer_can_rank_free_form_meaning(self):
        class FakeStructured:
            def invoke(self, _messages):
                return SemanticRankingBatch(
                    scores=[
                        SemanticCandidateScore(position=1, session_match=0.2),
                        SemanticCandidateScore(position=2, session_match=1.0),
                    ]
                )

        class FakeLlm:
            def with_structured_output(self, _schema):
                return FakeStructured()

        intent = SessionIntent(
            decision="search",
            search_query="nơi phù hợp cho người nhạy cảm với âm thanh",
            requirements=[
                SearchRequirement(
                    text="không có âm thanh gây quá tải cảm giác",
                    priority="hard",
                )
            ],
        )
        places = [
            {"placeId": "a", "name": "A", "rating": 5.0, "reviews": 5000},
            {"placeId": "b", "name": "B", "rating": 4.0, "reviews": 10},
        ]
        ranked = rank_places(places, intent, [], "u1", self.store, FakeLlm())
        self.assertEqual(ranked[0]["placeId"], "b")

    def test_repeated_indirect_requests_create_evidence_backed_observation(self):
        messages = [
            "Tìm quán ngồi làm việc đừng quá ồn.",
            "Có cafe nào yên tĩnh để tập trung không?",
            "Mình cần chỗ ít nhạc để làm bài.",
        ]
        for position, message in enumerate(messages, start=1):
            self.store.record_event(
                NormalizedEvent(
                    event_id=f"event-{position}",
                    user_id="u1",
                    actor_type="user",
                    event_type="user_text",
                    payload={"text": message},
                )
            )

        class FakeStructured:
            def invoke(self, _messages):
                return PreferenceObservationBatch(
                    observations=[
                        PreferenceObservation(
                            user_id="ignored",
                            facet="work_environment",
                            value="yên tĩnh, ít nhạc để tập trung",
                            direction="positive",
                            strength=0.9,
                            confidence=0.9,
                            scope="session",
                            source="model_inference",
                            evidence_event_ids=["event-1", "event-2", "event-3"],
                            evidence_quotes={
                                "event-1": messages[0],
                                "event-2": messages[1],
                                "event-3": messages[2],
                            },
                        )
                    ]
                )

        class FakeLlm:
            def with_structured_output(self, _schema):
                return FakeStructured()

        observations = extract_repeated_request_observations(
            FakeLlm(),
            "u1",
            self.store.list_user_text_events("u1"),
        )
        self.assertEqual(observations[0].source, "repeated_request")
        self.assertEqual(observations[0].scope, "long_term")
        result = apply_observation(observations[0], self.store)
        self.assertEqual(result.status, "accepted")
        preference = self.store.list_preferences("u1", minimum_abs_score=0.0)[0]
        self.assertEqual(preference.facet, "work_environment")


if __name__ == "__main__":
    unittest.main()
