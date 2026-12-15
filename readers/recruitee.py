"""Recruitee: each board on its own subdomain, with pay where the board states it."""
from . import common
from .common import _date, role, text_of, tidy


def read(slug):
    data = common._json(f"https://{slug}.recruitee.com/api/offers/")
    out = []
    for j in data.get("offers", []):
        if j.get("status") and j["status"] != "published":
            continue
        places = [j.get("location")] if j.get("location") else []
        places += [", ".join(x for x in (p.get("city"), p.get("country")) if x) for p in j.get("locations") or []]
        workplace = "remote" if j.get("remote") else "hybrid" if j.get("hybrid") else "on-site" if j.get("on_site") else ""
        band = j.get("salary") or {}
        pay = f"{band.get('min')} - {band.get('max')} {band.get('currency', '')}" if isinstance(band, dict) and band.get("min") else ""
        text = "\n\n".join(text_of(j.get(k)) for k in ("description", "requirements") if j.get(k))
        out.append(role("recruitee", slug, j["id"], j.get("title"), places, workplace, j.get("careers_url"),
                        _date(j.get("published_at") or j.get("created_at")), pay, text=tidy(text)))
    return out
