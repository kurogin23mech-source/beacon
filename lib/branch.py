from __future__ import annotations

import re
from typing import Optional


_SLUG_MAX_LEN = 40


def slugify_title(title: str) -> str:
    if not title:
        return "work"
    lowered = title.lower()
    slug = re.sub(r"[^\w]+", "-", lowered, flags=re.ASCII)
    slug = slug.replace("_", "-")
    slug = re.sub(r"-+", "-", slug).strip("-")
    if not slug:
        return "work"
    if len(slug) > _SLUG_MAX_LEN:
        slug = slug[:_SLUG_MAX_LEN].rstrip("-")
        if "-" in slug:
            slug = slug.rsplit("-", 1)[0] if len(slug.rsplit("-", 1)[0]) >= 10 else slug
    return slug or "work"


def ms_branch_name(ms_id: str, title: Optional[str] = "") -> str:
    digits = re.findall(r"\d+", ms_id or "")
    n = digits[0] if digits else "0"
    slug = slugify_title(title or "")
    return f"ms-{n}-{slug}"


__all__ = ["ms_branch_name", "slugify_title"]
