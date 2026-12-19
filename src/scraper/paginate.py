"""Link following, pagination and browser page actions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

from scrapling.parser import Selector
from w3lib.url import add_or_replace_parameter

from scraper.config import Action, FollowRule, PageRule, Pagination
from scraper.extract import extract_carry

_BAD_PREFIXES = ("#", "javascript:", "mailto:", "tel:", "data:")
_SCROLL_JS = "window.scrollTo(0, document.body.scrollHeight)"


@dataclass(frozen=True)
class Link:
    url: str
    page: str
    carry: dict[str, Any]


def clean_href(href: str | None, base_url: str) -> str | None:
    href = (href or "").strip()
    if not href or href.lower().startswith(_BAD_PREFIXES):
        return None
    url = urldefrag(urljoin(base_url, href))[0]
    return url if urlsplit(url).scheme in ("http", "https") else None


def _values(node: Selector, rule: FollowRule | Pagination) -> list[str]:
    found = node.css(rule.css) if rule.css else node.xpath(rule.xpath)
    return [str(x) for x in found.getall()]


def follow_links(node: Selector, page: PageRule, base_url: str) -> list[Link]:
    out: list[Link] = []
    for rule in page.follow:
        carry = extract_carry(node, rule.carry)
        seen: set[str] = set()
        for href in _values(node, rule):
            url = clean_href(href, base_url)
            if url and url not in seen:
                seen.add(url)
                out.append(Link(url, rule.page, carry))
    return out


def next_page_url(node: Selector, pagination: Pagination | None, current_url: str, pidx: int,
                  found_anything: bool) -> str | None:
    if pagination is None or pidx + 1 >= pagination.max_pages:
        return None
    if pagination.type == "next_link":
        for href in _values(node, pagination):
            if url := clean_href(href, current_url):
                return url
        return None
    if pagination.type == "query_param":
        if pagination.stop_when_empty and not found_anything:
            return None
        page_no = pagination.start + pagination.step * (pidx + 1)
        return add_or_replace_parameter(current_url, pagination.param, str(page_no))
    return None


def action_seconds(actions: list[Action], pagination: Pagination | None) -> float:
    """Longest time the page actions and infinite scroll wait; added to the runner's outer fetch limit."""
    ms = sum(a.scroll.times * a.scroll.wait_ms if a.scroll else a.wait_ms or 0 for a in actions)
    if pagination is not None and pagination.type == "infinite_scroll":
        ms += pagination.max_scrolls * pagination.wait_ms
    return ms / 1000


def build_page_action(actions: list[Action], pagination: Pagination | None) -> Callable[[Any], Awaitable[None]] | None:
    scrolling = pagination is not None and pagination.type == "infinite_scroll"
    if not actions and not scrolling:
        return None

    async def run(page: Any) -> None:
        for a in actions:
            if a.scroll:
                for _ in range(a.scroll.times):
                    await page.evaluate(_SCROLL_JS)
                    await page.wait_for_timeout(a.scroll.wait_ms)
            elif a.click:
                if await page.locator(a.click).count() > 0:
                    await page.locator(a.click).first.click()
            elif a.wait_for:
                await page.wait_for_selector(a.wait_for)
            elif a.wait_ms is not None:
                await page.wait_for_timeout(a.wait_ms)
        if scrolling:
            prev = -1
            for _ in range(pagination.max_scrolls):
                n = await page.locator(pagination.item_selector).count()
                if n == prev:
                    break
                prev = n
                await page.evaluate(_SCROLL_JS)
                await page.wait_for_timeout(pagination.wait_ms)

    return run
