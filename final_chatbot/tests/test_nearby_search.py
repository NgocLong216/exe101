import unittest
from unittest.mock import Mock, patch

from agent import requests_nearby_search
from personalization.candidate_generator import fetch_serpapi_candidates


class NearbySearchTests(unittest.TestCase):
    def test_recognizes_vietnamese_and_english_nearby_phrases(self):
        for message in (
            "quán cà phê gần đây",
            "restaurants near by",
            "ATM nearby",
            "công viên quanh đây",
        ):
            with self.subTest(message=message):
                self.assertTrue(requests_nearby_search(message))

        self.assertFalse(requests_nearby_search("quán cà phê ở Quận 1"))

    @patch("personalization.candidate_generator.requests.get")
    def test_passes_map_center_to_serpapi_when_coordinates_exist(self, get):
        response = Mock()
        response.json.return_value = {"local_results": []}
        get.return_value = response

        fetch_serpapi_candidates(
            "coffee near me",
            "test-key",
            latitude=10.7769,
            longitude=106.7009,
        )

        params = get.call_args.kwargs["params"]
        self.assertEqual(params["ll"], "@10.7769,106.7009,14z")
        response.raise_for_status.assert_called_once_with()

    @patch("personalization.candidate_generator.requests.get")
    def test_uses_ho_chi_minh_city_center_when_coordinates_are_incomplete(self, get):
        response = Mock()
        response.json.return_value = {"local_results": []}
        get.return_value = response

        fetch_serpapi_candidates(
            "coffee",
            "test-key",
            latitude=10.7769,
        )

        self.assertEqual(
            get.call_args.kwargs["params"]["ll"],
            "@10.8231,106.6297,11z",
        )


if __name__ == "__main__":
    unittest.main()
