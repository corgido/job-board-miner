"""Ashby: the public posting API, with pay where the board states it."""
from . import common
from .common import _date, role, text_of, tidy


def read(slug):
    data = common._json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        places = [j.get("location")] + [s.get("location") for s in j.get("secondaryLocations") or []]
        comp = j.get("compensation") or {}
        out.append(role("ashby", slug, j["id"], j.get("title"), places, j.get("workplaceType"), j.get("jobUrl"),
                        _date(j.get("publishedAt")), comp.get("compensationTierSummary") or "",
                        text=tidy(j.get("descriptionPlain") or text_of(j.get("descriptionHtml")))))
    return out
