"""There are no pages yet. This proves that the browser and the accessibility checker that they will need work together,
and that the checker sees a mistake."""

from collections.abc import Iterator
from typing import Any

import axe_playwright_python.sync_playwright as axe  # pyright: ignore[reportMissingTypeStubs]
import pytest
from playwright.sync_api import Page, sync_playwright

pytestmark = pytest.mark.browser
CHECKER: Any = axe.Axe()
PAGE = """<!doctype html><html lang="en"><title>Report</title>
<main><h1>Report</h1><img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" alt="Nothing"></main></html>"""


@pytest.fixture
def page() -> Iterator[Page]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser.new_page()
        browser.close()


def violations(page: Page, html: str) -> list[str]:
    page.set_content(html)
    return [found["id"] for found in CHECKER.run(page).response["violations"]]


def test_the_checker_sees_an_image_without_a_description(page: Page) -> None:
    assert violations(page, PAGE) == []
    assert violations(page, PAGE.replace(' alt="Nothing"', "")) == ["image-alt"]
