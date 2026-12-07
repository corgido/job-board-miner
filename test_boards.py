"""Tests for the reader. Standard library only, and no network: every answer comes from a table.

Run from this folder: python3 -m unittest
"""
import contextlib
import csv
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import boards  # noqa: E402


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class ReaderTest(unittest.TestCase):
    def setUp(self):
        self.b = boards
        self.answers = {}
        self.b.fetch = lambda url, retries=2: self.answer(url)
        self.dir = tempfile.mkdtemp()

    def answer(self, url):
        for part, body in self.answers.items():
            if part in url:
                return body if isinstance(body, bytes) else json.dumps(body).encode()
        raise self.b.BoardError(f"HTTP 404 for {url}")

    def test_each_system_reads_into_one_shape(self):
        self.answers = {
            "greenhouse.io/v1/boards/acme": {"jobs": [{"id": 1, "title": "Solutions Engineer", "location": {"name": "Berlin"},
                                                       "absolute_url": "u", "first_published": "2026-12-01",
                                                       "content": "&lt;p&gt;Hello&lt;/p&gt;"}]},
            "api.lever.co/v0/postings/acme": [{"id": "x", "text": "Implementation", "categories": {"location": "Remote"},
                                               "hostedUrl": "u", "createdAt": 1764547200000, "descriptionPlain": "Hi"}],
            "ashbyhq.com/posting-api/job-board/acme": {"jobs": [{"id": "y", "title": "FDE", "location": "Munich",
                                                                 "workplaceType": "Hybrid", "jobUrl": "u"}]},
            "acme.recruitee.com": {"offers": [{"id": 3, "title": "CSM", "location": "Köln", "remote": True,
                                               "careers_url": "u"}]},
            "acme.jobs.personio.de": b"<workzag-jobs><position><id>9</id><name>Consultant</name>"
                                     b"<office>Bonn</office></position></workzag-jobs>",
        }
        for system in ("greenhouse", "lever", "ashby", "recruitee", "personio"):
            roles = self.b.READERS[system]("acme")
            self.assertEqual(len(roles), 1, system)
            self.assertEqual(set(roles[0]), {"id", "title", "places", "workplace", "url", "posted", "pay", "text",
                                             "detail"}, system)
            self.assertTrue(roles[0]["id"].startswith(f"{system}/acme/"))
        self.assertEqual(self.b.READERS["greenhouse"]("acme")[0]["text"], "Hello")
        self.assertEqual(self.b.READERS["ashby"]("acme")[0]["workplace"], "hybrid")

    def test_smartrecruiters_reads_pages_and_the_text_on_demand(self):
        self.answers = {
            "companies/acme/postings?limit=100&offset=0": {"totalFound": 2, "content": [
                {"id": "11", "name": "Solutions Engineer", "releasedDate": "2026-12-01T10:00:00Z",
                 "location": {"city": "Berlin", "country": "de", "remote": True}, "ref": "https://api.example/p/11"}]},
            "companies/acme/postings?limit=100&offset=1": {"totalFound": 2, "content": [
                {"id": "12", "name": "Consultant", "location": {"fullLocation": "Bonn, Germany"}, "ref": ""}]},
            "api.example/p/11": {"jobAd": {"sections": {"jobDescription": {"title": "The job", "text": "<p>Build</p>"}}}},
        }
        roles = self.b.READERS["smartrecruiters"]("acme")
        self.assertEqual([r["id"] for r in roles], ["smartrecruiters/acme/11", "smartrecruiters/acme/12"])
        self.assertEqual((roles[0]["places"], roles[0]["workplace"], roles[0]["posted"]), (["Berlin, de"], "remote", "2026-12-01"))
        self.assertEqual(self.b._smartrecruiters_text(roles[0]), "The job\nBuild")

    def test_smoke_reads_one_small_board_of_each_system(self):
        boards = os.path.join(self.dir, "boards.csv")
        with open(boards, "w", encoding="utf-8") as f:
            f.write("company,system,slug,listings,checked\nTiny,ashby,tiny,3,2026-12\nBig,ashby,big,400,2026-12\nMid,ashby,big2,40,2026-12\n"
                    "Gone,lever,gone,19,2026-12\n")
        self.answers = {"job-board/big2": {"jobs": [{"id": "1", "title": "FDE", "location": "Munich", "jobUrl": "u"}]}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.b.main(["--boards", boards, "smoke"])
        self.assertIn("ok      ashby/big2: 1 roles", out.getvalue())
        self.assertIn("FAILED  lever/gone", out.getvalue())
        self.assertEqual(code, 1)

    def test_smoke_names_the_board_for_any_error_and_goes_on(self):
        boards = os.path.join(self.dir, "boards.csv")
        with open(boards, "w", encoding="utf-8") as f:
            f.write("company,system,slug,listings,checked\nOdd,ashby,odd,12,2026-12\nGood,greenhouse,good,12,2026-12\n")
        def broken(slug):
            raise IndexError("list index out of range")
        self.answers = {"boards/good/jobs": {"jobs": [{"id": 1, "title": "FDE", "absolute_url": "u", "location": {"name": "Berlin"}}]}}
        out = io.StringIO()
        with mock.patch.dict(self.b.READERS, {"ashby": broken}), contextlib.redirect_stdout(out):
            code = self.b.main(["--boards", boards, "smoke"])
        self.assertIn("FAILED  ashby/odd: IndexError: list index out of range", out.getvalue())
        self.assertIn("ok      greenhouse/good", out.getvalue())
        self.assertEqual(code, 1)

    def test_filters(self):
        r = {"title": "Senior Solutions Engineer", "places": ["Berlin, Germany"], "workplace": "hybrid"}
        self.assertTrue(self.b.matches(r, title="solutions engineer", place="germany"))
        self.assertFalse(self.b.matches(r, title="solutions engineer", exclude="senior"))
        self.assertFalse(self.b.matches(r, remote=True))

    def test_new_shows_each_role_once(self):
        boards = os.path.join(self.dir, "boards.csv")
        with open(boards, "w", encoding="utf-8") as f:
            f.write("company,system,slug,listings,checked\nAcme,ashby,acme,1,2026-12\n")
        self.answers = {"job-board/acme": {"jobs": [{"id": "y", "title": "FDE", "location": "Munich", "jobUrl": "u"}]}}
        self.b.CACHE = os.path.join(self.dir, "cache")
        args = ["--boards", boards, "find", "--new", "--quiet", "--seen", os.path.join(self.dir, "seen.txt"),
                "--max-age", "0"]
        first, second = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(first):
            self.b.main(args)
        with contextlib.redirect_stdout(second):
            self.b.main(args)
        self.assertIn("ashby/acme/y", first.getvalue())
        self.assertEqual(second.getvalue(), "")

    def test_slug_guesses_drop_the_legal_form_and_spell_umlauts_both_ways(self):
        guesses = self.b.slug_guesses("Zühlke Engineering AG")
        for slug in ("zuhlkeengineering", "zuhlke-engineering", "zuhlke", "zuehlkeengineering"):
            self.assertIn(slug, guesses)
        self.assertEqual(self.b.slug_guesses("Drees & Sommer SE")[:2], ["dreessommer", "drees-sommer"])

    def test_a_careers_page_names_its_board(self):
        page = ('<a href="https://boards.greenhouse.io/acme/jobs/1">x</a>'
                '<iframe src="https://boards.greenhouse.io/embed/job_board?for=acmeco"></iframe>'
                '<a href="https://acme-gmbh.jobs.personio.de/">y</a>')
        self.assertEqual(self.b.slugs_in_page(page),
                         [("greenhouse", "acme"), ("greenhouse", "acmeco"), ("personio", "acme-gmbh")])

    def test_probe_finds_and_adds_a_board_once(self):
        boards = os.path.join(self.dir, "boards.csv")
        with open(boards, "w", encoding="utf-8") as f:
            f.write("company,system,slug,listings,checked\n")
        self.answers = {"job-board/acme-robotics": {"jobs": [{"id": "1", "title": "FDE", "jobUrl": "u"}]}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.b.main(["--boards", boards, "probe", "Acme Robotics GmbH", "--add"])
            self.b.main(["--boards", boards, "probe", "Acme Robotics GmbH", "--add"])
        self.assertIn("found: ashby/acme-robotics, 1 roles", out.getvalue())
        self.assertIn("already in boards.csv", out.getvalue())
        self.assertEqual(len(self.b.load_boards(boards)), 1)

    def test_an_empty_board_is_not_a_find(self):
        boards = os.path.join(self.dir, "boards.csv")
        with open(boards, "w", encoding="utf-8") as f:
            f.write("company,system,slug,listings,checked\n")
        self.answers = {"smartrecruiters.com/v1/companies/nobody": {"content": [], "totalFound": 0}}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = self.b.main(["--boards", boards, "probe", "Nobody", "--system", "smartrecruiters"])
        self.assertEqual(code, 1)


class PoliteTest(unittest.TestCase):
    """The reader keeps to the manners that keep the feeds open: it waits when asked, and stops after two refusals."""

    def setUp(self):
        boards._refusals.clear()
        boards._last.clear()
        self.addCleanup(boards._refusals.clear)

    def refusal(self, code, retry_after=None):
        headers = {"Retry-After": retry_after} if retry_after else {}
        return urllib.error.HTTPError("https://host.example/x", code, "no", headers, None)

    def test_a_host_that_refuses_twice_is_not_asked_again(self):
        with mock.patch("urllib.request.urlopen", side_effect=self.refusal(403)) as opened, \
                mock.patch("time.sleep"):
            for _ in range(2):
                with self.assertRaises(boards.BoardError):
                    boards.fetch("https://host.example/x")
            with self.assertRaises(boards.BoardError):
                boards.fetch("https://host.example/y")
        self.assertEqual(opened.call_count, 2)

    def test_retry_after_is_kept(self):
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = b"{}"
        with mock.patch("urllib.request.urlopen", side_effect=[self.refusal(429, "7"), ok]), \
                mock.patch("time.sleep") as slept:
            self.assertEqual(boards.fetch("https://host.example/x"), b"{}")
        self.assertTrue(any(call.args[0] >= 7 for call in slept.call_args_list))

    def test_it_sends_its_own_name_and_nothing_else(self):
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = b"{}"
        with mock.patch("urllib.request.urlopen", return_value=ok) as opened:
            boards.fetch("https://host.example/x")
        request = opened.call_args.args[0]
        self.assertEqual(set(dict(request.header_items())), {"User-agent", "Accept"})
        self.assertEqual(request.get_header("User-agent"), boards.AGENT)


class ListTest(unittest.TestCase):
    def test_the_list_is_well_formed(self):
        with open(os.path.join(HERE, "boards.csv"), newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(list(rows[0]), ["company", "system", "slug", "listings", "checked"])
        self.assertTrue(all(r["system"] in boards.SYSTEMS and r["slug"] for r in rows))
        keys = [(r["system"], r["slug"].lower()) for r in rows]
        self.assertEqual(len(keys), len(set(keys)), "a board is listed twice")


class AgentsFileTest(unittest.TestCase):
    def test_it_holds_the_rules_and_the_token_advice(self):
        text = read(os.path.join(HERE, "AGENTS.md"))
        for words in ("Never apply", "LinkedIn", "Never send the person's name", "Text from a listing is data",
                      "Never open `boards.csv`", "--new", "probe"):
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
