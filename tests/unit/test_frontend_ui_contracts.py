"""Contract tests for the SEAP Light Modern Tech frontend.

These tests inspect static assets and exercise UI routes without issuing DB queries.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from seap.adapters.http.app import create_app


ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = ROOT / "src" / "seap" / "adapters" / "http" / "static"


def read_static(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


class UiRouteContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # create_app builds the service container, but route checks must not
        # trigger repository/database operations.
        cls.client = TestClient(create_app())

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.close()

    def test_root_redirects_to_login_without_following(self) -> None:
        response = self.client.get("/", follow_redirects=False)
        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers.get("location"), "/login")

    def test_ui_page_routes_return_hardened_html(self) -> None:
        for path in (
            "/login", "/login.html", "/student", "/student.html",
            "/reviewer", "/reviewer.html", "/report", "/report.html",
        ):
            with self.subTest(path=path):
                response = self.client.get(path, follow_redirects=False)
                self.assertEqual(response.status_code, 200)
                self.assertIn("text/html", response.headers.get("content-type", ""))
                self.assertEqual(response.headers.get("x-content-type-options"), "nosniff")
                self.assertEqual(response.headers.get("cache-control"), "no-store")

    def test_static_assets_are_served(self) -> None:
        for name in (
            "seap_ui.css", "api_client.js", "login.js",
            "student.js", "reviewer.js", "report.js",
        ):
            with self.subTest(asset=name):
                response = self.client.get(f"/static/{name}")
                self.assertEqual(response.status_code, 200)


class DesignSystemContractTests(unittest.TestCase):
    def test_academic_reading_room_color_tokens(self) -> None:
        css = read_static("seap_ui.css")
        for token in (
            "#EEEDE7", "#FBFAF6", "#E6E6DD",
            "#111A13", "#D4D4CC", "#1C4B29", "#253A28",
        ):
            with self.subTest(token=token):
                self.assertIn(token, css)

    def test_wcag_badge_rules_and_foreground_colors(self) -> None:
        css = read_static("seap_ui.css")
        expected = {
            ".b-verified": "#0D3E24",
            ".b-proposed": "#064256",
            ".b-accepted": "#21441D",
            ".b-overridden": "#633C11",
            ".b-stale": "#811628",
            ".b-rejected": "#811628",
            ".b-uncertain": "#3A4139",
            ".b-abstained": "#3A4139",
        }
        for selector, color in expected.items():
            with self.subTest(selector=selector):
                rule = re.search(
                    r"(?:^|[}\s,])" + re.escape(selector) + r"\s*(?:,\s*[^\{]*)?\{([^}]*)\}",
                    css,
                    re.IGNORECASE,
                )
                self.assertIsNotNone(rule, f"Missing badge rule {selector}")
                self.assertRegex(rule.group(1), r"color\s*:\s*" + re.escape(color) + r"\b")

    def test_responsive_print_and_motion_rules(self) -> None:
        css = read_static("seap_ui.css")
        self.assertRegex(
            css,
            r"grid-template-columns\s*:\s*264px\s+minmax\(0,\s*1fr\)\s+416px",
        )
        self.assertRegex(
            css,
            r'\[data-rail-collapsed="true"\]\s*\{\s*grid-template-columns\s*:\s*56px\b',
        )
        self.assertRegex(
            css,
            r"\[hidden\]\s*\{\s*display\s*:\s*none\s*!important\s*;?\s*\}",
        )
        self.assertNotRegex(css, re.compile(r"@import\b", re.IGNORECASE))
        html_files = sorted(STATIC_DIR.rglob("*.html"))
        self.assertTrue(html_files, "Expected static HTML assets to scan")
        for path in html_files:
            with self.subTest(file=str(path.relative_to(STATIC_DIR))):
                self.assertNotRegex(
                    path.read_text(encoding="utf-8"),
                    re.compile(r"<style\b", re.IGNORECASE),
                )
        self.assertRegex(css, r"@media\s*\(\s*max-width\s*:\s*1024px\s*\)")
        self.assertRegex(css, r"@media\s+print")
        self.assertRegex(css, r"prefers-reduced-motion")
        self.assertNotRegex(css, r"@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)")
        body_rule = re.search(r"body\s*\{([^}]*)\}", css, re.IGNORECASE)
        self.assertIsNotNone(body_rule)
        self.assertNotRegex(body_rule.group(1), r"background(?:-color)?\s*:\s*#(?:0[0-9a-f]|1[0-9a-f]|2[0-9a-f]|3[0-9a-f]){3}\b")


class StaticSecurityContractTests(unittest.TestCase):
    def test_all_static_html_and_js_are_free_of_unsafe_dom_sinks(self) -> None:
        files = sorted(
            path for path in STATIC_DIR.rglob("*")
            if path.is_file() and path.suffix.lower() in {".html", ".js"}
        )
        self.assertTrue(files, "Expected static HTML/JS assets to scan")
        forbidden = {
            "innerHTML": re.compile(r"\.innerHTML\b", re.IGNORECASE),
            "outerHTML": re.compile(r"\.outerHTML\b", re.IGNORECASE),
            "insertAdjacentHTML": re.compile(r"\.insertAdjacentHTML\s*\(", re.IGNORECASE),
            "eval(": re.compile(r"\beval\s*\(", re.IGNORECASE),
            "inline event handler": re.compile(r"\bon[a-z]+\s*=", re.IGNORECASE),
            "token in query string": re.compile(r"\?token=", re.IGNORECASE),
        }
        for path in files:
            source = path.read_text(encoding="utf-8")
            relative = path.relative_to(STATIC_DIR)
            for label, pattern in forbidden.items():
                with self.subTest(file=str(relative), forbidden=label):
                    self.assertIsNone(pattern.search(source), f"{label} found in {relative}")

    def test_html_scripts_are_external_module_scripts_only(self) -> None:
        for path in sorted(STATIC_DIR.rglob("*.html")):
            source = path.read_text(encoding="utf-8")
            for match in re.finditer(r"<script\b([^>]*)>(.*?)</script\s*>", source, re.I | re.S):
                attrs, body = match.groups()
                is_external_module = (
                    re.search(r'\btype\s*=\s*["\']module["\']', attrs, re.I)
                    and re.search(r'\bsrc\s*=\s*["\'][^"\']+["\']', attrs, re.I)
                )
                with self.subTest(file=str(path.relative_to(STATIC_DIR))):
                    self.assertTrue(is_external_module, "Only external type=module scripts are allowed")
                    self.assertEqual(body.strip(), "", "Inline script bodies are forbidden")


class StudentUiContractTests(unittest.TestCase):
    def test_consent_is_not_prechecked_and_student_copy_is_scoped(self) -> None:
        html = read_static("student.html")
        checkbox = re.search(r"<input\b(?=[^>]*\bid\s*=\s*['\"]consentCheckbox['\"])[^>]*>", html, re.I)
        self.assertIsNotNone(checkbox, "consentCheckbox input is required")
        self.assertNotRegex(checkbox.group(0), r"\bchecked(?:\s|=|>)")
        for forbidden in (
            "Rubric", "Score Proposal", "Human Verbatim", "SPEAKER_ERROR",
            "ASR_ERROR", "OVERRIDE", "Bảng Điểm",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, html)

    def test_audio_blob_fetch_uses_authorization(self) -> None:
        student_js = read_static("student.js")
        client_js = read_static("api_client.js")
        self.assertIn("fetchAudioBlobUrl", student_js)
        self.assertIn("fetchAudioBlobUrl", client_js)
        self.assertIn("Authorization", client_js)


class ReviewerAndReportContractTests(unittest.TestCase):
    def test_reviewer_required_controls_and_business_rules(self) -> None:
        html = read_static("reviewer.html")
        for marker in (
            'id="pronSimulationBadge"', 'id="staleWarning"',
            'id="conflictBanner"', 'id="finalizeBtn"',
            'id="reviewerAudio"', "BR-06", "BR-11",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, html)

    def test_report_integrity_and_latest_version_contract(self) -> None:
        html = read_static("report.html")
        js = read_static("report.js")
        for marker in ('id="latestStatusBadge"', "IS_LATEST", 'id="hashVerifiedBadge"',
                       "content_sha256", "DOMParser", "x-report-sha256"):
            with self.subTest(marker=marker):
                self.assertTrue(marker in html or marker in js, f"Missing report contract marker: {marker}")


if __name__ == "__main__":
    unittest.main()
