from typing import Any, Dict, List

import requests


DEFAULT_MAP_CENTER = "@10.8231,106.6297,11z"


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Chuyển trường số SerpAPI sang float; lỗi hoặc thiếu trả ``default``."""
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    """Chuyển trường số SerpAPI sang int; lỗi hoặc thiếu trả ``default``."""
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return default


def _place_type(place: Dict[str, Any]) -> str:
    """Đọc loại địa điểm từ ``types`` (list) hoặc ``type`` (string)."""
    place_types = place.get("types")
    if isinstance(place_types, list):
        return ", ".join(place_types)
    return place.get("type") or ""


def normalize_serpapi_places(root: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Chuẩn hóa phản hồi Google Maps của SerpAPI thành candidate nội bộ.

    Input: JSON gốc từ SerpAPI. Output: list dict theo DTO chatbot. Kết quả
    thiếu cả vĩ độ/kinh độ bị bỏ vì frontend không thể hiển thị trên bản đồ;
    extensions được tách thành ``atmosphere`` và ``amenities``.
    """
    results = root.get("local_results")
    if results is None and root.get("place_results"):
        results = [root["place_results"]]

    places: List[Dict[str, Any]] = []
    for raw_place in results or []:
        gps = raw_place.get("gps_coordinates") or {}
        lat = gps.get("latitude")
        lng = gps.get("longitude")
        if lat is None or lng is None:
            continue

        atmosphere: List[str] = []
        amenities: List[str] = []
        for extension in raw_place.get("extensions") or []:
            if not isinstance(extension, dict):
                continue
            for key, value in extension.items():
                if not isinstance(value, list):
                    continue
                if key == "atmosphere":
                    atmosphere.extend(value)
                elif key == "amenities":
                    amenities.extend(value)

        places.append(
            {
                "placeId": raw_place.get("place_id"),
                "name": raw_place.get("title"),
                "address": raw_place.get("address"),
                "lat": lat,
                "lng": lng,
                "rating": _safe_float(raw_place.get("rating")),
                "reviews": _safe_int(raw_place.get("reviews")),
                "hours": raw_place.get("hours", ""),
                "price": raw_place.get("price") or raw_place.get("price_range"),
                "atmosphere": atmosphere,
                "amenities": amenities,
                "thumbnail": raw_place.get("thumbnail"),
                "type": _place_type(raw_place),
            }
        )
    return places


def fetch_serpapi_candidates(
    query: str,
    api_key: str,
    timeout: int = 30,
    latitude: Any = None,
    longitude: Any = None,
) -> List[Dict[str, Any]]:
    """Gọi Google Maps engine của SerpAPI và chuẩn hóa kết quả.

    Input: query rộng, API key, timeout giây. Output: candidate nội bộ; lỗi
    mạng hoặc HTTP được ``requests`` ném lên để node gọi quyết định phản hồi.
    """
    params = {
        "engine": "google_maps",
        "q": query,
        "api_key": api_key,
        "ll": DEFAULT_MAP_CENTER,
    }
    if latitude is not None and longitude is not None:
        params["ll"] = f"@{latitude},{longitude},14z"

    response = requests.get(
        "https://serpapi.com/search.json",
        params=params,
        timeout=timeout,
    )
    response.raise_for_status()
    return normalize_serpapi_places(response.json())
