import re
from typing import Any, Dict, Iterable, Optional


ATTRIBUTE_TERMS: Dict[str, set[str]] = {
    "category.cafe": {"cà phê", "cafe", "coffee"},
    "category.bbq": {"quán nướng", "đồ nướng", "bbq", "lẩu nướng"},
    "category.buffet": {"buffet"},
    "category.japanese": {
        "đồ nhật",
        "nhà hàng nhật",
        "nhật bản",
        "sushi",
        "izakaya",
        "japanese",
    },
    "category.vegetarian": {"quán chay", "đồ chay", "buffet chay", "món chay"},
    "category.milk_tea": {"trà sữa", "milk tea"},
    "category.brunch": {"brunch"},
    "amenity.wifi": {"wifi", "wi-fi", "wi fi", "mạng ổn"},
    "amenity.restroom": {"nhà vệ sinh", "restroom", "toilet"},
    "amenity.bar": {"quầy bar", "bar tại chỗ", "bar on site"},
    "atmosphere.cozy": {"ấm cúng", "cozy", "cosy"},
    "atmosphere.quiet": {"yên tĩnh", "quiet", "ít ồn"},
    "atmosphere.romantic": {"lãng mạn", "romantic"},
    "atmosphere.upscale": {"sang trọng", "upscale"},
    "atmosphere.trendy": {"hợp xu hướng", "trendy", "trending"},
    "atmosphere.casual": {"thoải mái", "casual"},
    "atmosphere.japanese_anime": {"anime", "hầu gái", "maid"},
    "constraint.high_rating": {"rating cao", "đánh giá cao", "rated cao"},
    "constraint.many_reviews": {"nhiều đánh giá", "nhiều review"},
    "constraint.affordable": {
        "giá phải chăng",
        "giá rẻ",
        "bình dân",
        "affordable",
    },
}

LOCATION_TERMS: Dict[str, set[str]] = {
    "location.district_1": {"quận 1", "q1", "district 1"},
    "location.district_3": {"quận 3", "q3", "district 3"},
    "location.district_7": {"quận 7", "q7", "district 7"},
    "location.thu_duc": {"thủ đức", "thu duc"},
    "location.saigon_center": {
        "trung tâm sài gòn",
        "trung tâm saigon",
        "gần trung tâm",
    },
}

ATTRIBUTE_TERMS.update(LOCATION_TERMS)

SOURCE_WEIGHTS = {
    "explicit_statement": 1.0,
    "explicit_selection": 0.75,
    "repeated_request": 0.40,
    "group_selection": 0.30,
    "legacy_migration": 0.30,
    "model_inference": 0.20,
}

MIN_UPDATE_CONFIDENCE = 0.80
UNCERTAIN_CONFIDENCE = 0.55


def normalize_text(value: str) -> str:
    """Chuẩn hóa text để so sánh: lowercase, ép string và gộp whitespace."""
    return re.sub(r"\s+", " ", str(value or "").lower()).strip()


def canonical_attribute(attribute: str) -> Optional[str]:
    """Ánh xạ attribute/từ đồng nghĩa về khóa taxonomy chuẩn.

    Input: chuỗi do LLM hoặc caller cung cấp. Output: khóa chuẩn như
    ``amenity.wifi`` hoặc ``None`` khi không thuộc taxonomy, để backend chặn
    preference ngoài miền cho phép.
    """
    normalized = normalize_text(attribute).replace(" ", "_")
    if normalized in ATTRIBUTE_TERMS or normalized == "venue.liked":
        return normalized

    raw = normalize_text(attribute)
    for canonical, terms in ATTRIBUTE_TERMS.items():
        if raw == canonical or raw in terms:
            return canonical
    return None


def attribute_terms(attribute: str, value: Any = True) -> Iterable[str]:
    """Trả các term dùng để so candidate với một attribute chuẩn.

    Input: attribute và value. Output: term taxonomy; ``venue.liked`` dùng
    chính ID/tên venue làm term thay vì một danh sách từ cố định.
    """
    if attribute == "venue.liked":
        return [normalize_text(str(value))]
    return ATTRIBUTE_TERMS.get(attribute, set())


def place_search_text(place: Dict[str, Any]) -> str:
    """Gộp các trường có thể tìm kiếm của candidate thành một chuỗi chuẩn hóa."""
    return normalize_text(
        " ".join(
            [
                str(place.get("name") or ""),
                str(place.get("address") or ""),
                str(place.get("type") or ""),
                str(place.get("price") or ""),
                " ".join(place.get("atmosphere") or []),
                " ".join(place.get("amenities") or []),
            ]
        )
    )


def attribute_matches_place(
    attribute: str,
    value: Any,
    place: Dict[str, Any],
) -> bool:
    """Kiểm tra một preference có bằng chứng metadata trong candidate không.

    Input: attribute chuẩn, value và dict địa điểm. Output: ``True`` nếu ID/tên
    venue hoặc ít nhất một term taxonomy xuất hiện trong candidate; dùng bởi
    bộ rank và filter, không phải để suy luận profile mới.
    """
    text = place_search_text(place)
    if attribute == "venue.liked":
        place_id = str(place.get("placeId") or "")
        place_name = normalize_text(str(place.get("name") or ""))
        expected = normalize_text(str(value))
        return bool(expected and (expected == place_id or expected == place_name))

    return any(term in text for term in attribute_terms(attribute, value))
