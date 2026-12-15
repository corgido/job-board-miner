"""SmartRecruiters: the postings come in pages of 100, without their texts. `full_text` asks for one
role's text when a person wants to read it."""
from . import common
from .common import _date, role, text_of, tidy


def read(slug):
    out, offset = [], 0
    while True:
        data = common._json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&offset={offset}")
        content = data.get("content") or []
        for j in content:
            loc = j.get("location") or {}
            name = loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"), loc.get("country")) if x)
            workplace = "remote" if loc.get("remote") else "hybrid" if loc.get("hybrid") else ""
            out.append(role("smartrecruiters", slug, j["id"], j.get("name"), [name], workplace,
                            f"https://jobs.smartrecruiters.com/{slug}/{j['id']}", _date(j.get("releasedDate")),
                            detail=j.get("ref") or ""))
        offset += len(content)
        if not content or offset >= int(data.get("totalFound") or 0):
            return out   # an unknown company also answers with no roles


def full_text(r):
    data = common._json(r["detail"])
    sections = (data.get("jobAd") or {}).get("sections") or {}
    parts = [(s.get("title") or "") + "\n" + text_of(s.get("text"))
             for s in (sections.get(k) or {} for k in ("companyDescription", "jobDescription", "qualifications",
                                                        "additionalInformation")) if s.get("text")]
    return tidy("\n\n".join(parts))
