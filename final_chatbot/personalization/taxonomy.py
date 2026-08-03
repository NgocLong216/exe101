"""Dynamic text normalization helpers for free-form personalization facets.

The original implementation contained an allow-list of venue attributes.  The
current pipeline intentionally accepts new facets while keeping their storage
keys stable and safe.
"""

import json
import re
import unicodedata
from typing import Any, Dict, Optional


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
    """Lowercase và gộp whitespace để so sánh evidence/text ổn định."""
    return re.sub(r"\s+", " ", str(value or "").lower()).strip()


def normalize_facet(value: str) -> Optional[str]:
    """Chuẩn hóa tên facet tự do thành khóa ASCII ổn định, không dùng allow-list."""
    raw = normalize_text(value)
    if not raw:
        return None
    ascii_value = "".join(
        character
        for character in unicodedata.normalize("NFKD", raw)
        if not unicodedata.combining(character)
    )
    normalized = re.sub(r"[^a-z0-9._]+", "_", ascii_value)
    normalized = re.sub(r"[_.]{2,}", "_", normalized).strip("_.")
    return normalized[:80] or None


def canonical_attribute(attribute: str) -> Optional[str]:
    """Alias tương thích: canonicalization giờ chỉ chuẩn hóa, không chặn facet mới."""
    return normalize_facet(attribute)


def preference_label(facet: str, value: Any) -> str:
    """Biểu diễn preference tự do để semantic ranker có thể hiểu."""
    if value is True:
        return facet.replace("_", " ").replace(".", " ")
    return (
        f"{facet.replace('_', ' ').replace('.', ' ')}: "
        f"{json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value}"
    )


def place_search_text(place: Dict[str, Any]) -> str:
    """Gộp metadata có thể tìm kiếm của candidate thành một chuỗi."""
    return normalize_text(
        " ".join(
            [
                str(place.get("placeId") or ""),
                str(place.get("name") or ""),
                str(place.get("address") or ""),
                str(place.get("type") or ""),
                str(place.get("price") or ""),
                str(place.get("hours") or ""),
                " ".join(place.get("atmosphere") or []),
                " ".join(place.get("amenities") or []),
            ]
        )
    )
