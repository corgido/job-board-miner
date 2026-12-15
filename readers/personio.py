"""Personio: an XML feed, on jobs.personio.de or jobs.personio.com."""
import xml.etree.ElementTree as ET

from . import common
from .common import BoardError, _date, role, text_of, tidy


def read(slug, texts=True):
    """A Personio board, from its XML feed, English first. A role with no text there takes it from the default feed,
    in the language the role was written in. Reason: a role written only in German has no text in the English feed;
    on one board, none of 27 had any. `texts=False` skips that second request, for a check that needs only the count."""
    raw, host, err = None, None, None
    for tld in ("de", "com"):   # a board lives on one of the two
        try:
            raw, host = common.fetch(f"https://{slug}.jobs.personio.{tld}/xml?language=en"), f"{slug}.jobs.personio.{tld}"
            break
        except BoardError as e:
            err = e
    if raw is None:
        raise err
    positions = _positions(raw, slug)
    if texts and any(not p.findall("jobDescriptions/jobDescription") for p in positions):
        try:   # one more request, only for a board that needs it
            own = {(p.findtext("id") or "").strip(): p for p in _positions(common.fetch(f"https://{host}/xml"), slug)}
        except BoardError:
            own = {}
        positions = [p if p.findall("jobDescriptions/jobDescription") else own.get((p.findtext("id") or "").strip(), p)
                     for p in positions]
    out = []
    for p in positions:
        def t(tag):
            return (p.findtext(tag) or "").strip()
        places = [t("office")] + [(o.text or "").strip() for o in p.iterfind("additionalOffices/office")]
        parts = [(d.findtext("name") or "").strip() + "\n" + text_of(d.findtext("value") or "")
                 for d in p.iterfind("jobDescriptions/jobDescription")]
        out.append(role("personio", slug, t("id"), t("name"), places, "", f"https://{host}/job/{t('id')}?language=en",
                        _date(t("createdAt")), text=tidy("\n\n".join(parts))))
    return out


def _positions(raw, slug):
    try:
        return list(ET.fromstring(raw).iter("position"))
    except ET.ParseError:
        raise BoardError(f"personio: not XML for {slug}") from None
