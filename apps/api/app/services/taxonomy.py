"""Phase 1 category taxonomy.

Keep aligned with packages/contracts/src/taxonomy.ts (single source for TS).
"""

from __future__ import annotations

CATEGORY_IDS = ("links", "images", "texts", "pdfs")
CONTENT_TYPES = ("link", "image", "text", "pdf")
CATEGORY_BY_CONTENT_TYPE = {
    "link": "links",
    "image": "images",
    "text": "texts",
    "pdf": "pdfs",
}
LINK_SOURCE_SECTIONS = ("linkedin", "youtube", "x", "instagram", "websites", "others")
LINK_SOURCE_SECTION_LABELS = {
    "linkedin": "LinkedIn",
    "youtube": "YouTube",
    "x": "X",
    "instagram": "Instagram",
    "websites": "Websites",
    "others": "Others",
}
