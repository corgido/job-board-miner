"""Lever: api.lever.co, or api.eu.lever.co for a board in the EU."""
from . import common
from .common import BoardError, _date, role, text_of, tidy


def read(slug):
    data, err = None, None
    for host in ("api.lever.co", "api.eu.lever.co"):   # a board lives on one of the two
        try:
            data = common._json(f"https://{host}/v0/postings/{slug}?mode=json")
            break
        except BoardError as e:
            err = e
    if not isinstance(data, list):
        raise err or BoardError(f"lever: unexpected answer for {slug}")
    out = []
    for j in data:
        cat = j.get("categories") or {}
        parts = [j.get("descriptionPlain") or text_of(j.get("description"))]
        for block in j.get("lists") or []:
            parts.append((block.get("text") or "") + "\n" + text_of(block.get("content")))
        parts.append(j.get("additionalPlain") or text_of(j.get("additional")))
        band = j.get("salaryRange") or {}
        pay = f"{band.get('min')} - {band.get('max')} {band.get('currency', '')}" if band.get("min") else ""
        out.append(role("lever", slug, j["id"], j.get("text"), cat.get("allLocations") or [cat.get("location")],
                        j.get("workplaceType"), j.get("hostedUrl"), _date(j.get("createdAt")), pay,
                        text=tidy("\n\n".join(p for p in parts if p))))
    return out
