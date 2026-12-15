"""Greenhouse: boards-api.greenhouse.io, one JSON answer for the whole board."""
import re

from . import common
from .common import _date, role, text_of


def read(slug, content=True):
    data = common._json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs" + ("?content=true" if content else ""))
    out = []
    for j in data.get("jobs", []):
        name = (j.get("location") or {}).get("name") or ""
        places = [p for p in re.split(r"\s*[|;]\s*", name) if p]
        offices = [o.get("name") or o.get("location") for o in j.get("offices") or []]
        workplace = name if not places else ""
        for m in j.get("metadata") or []:
            if any(w in str(m.get("name", "")).lower() for w in ("location type", "workplace")):
                workplace = m.get("value") if isinstance(m.get("value"), str) else workplace
        out.append(role("greenhouse", slug, j["id"], j.get("title"), places + offices, workplace or name,
                        j.get("absolute_url"), _date(j.get("first_published") or j.get("updated_at")),
                        text=text_of(j.get("content"))))
    return out
