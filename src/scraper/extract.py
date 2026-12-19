"""Field extraction: selectors, regex, cleaning and type casting."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any

from scrapling.parser import Selector

from scraper.config import FieldRule, ItemsRule

_TRUE = {"true", "1", "yes", "y", "evet", "e", "var"}
_FALSE = {"false", "0", "no", "n", "hayır", "hayir", "yok"}


@dataclass
class FieldValue:
    value: Any
    ok: bool  # False: the default was used


@dataclass
class ItemsResult:
    rows: list[dict[str, Any]]
    skipped_required: int
    defaults_used: int


def clean_text(value: str, ops: list[str]) -> str:
    for op in ops:
        if op == "strip":
            value = value.strip()
        elif op == "collapse_ws":
            value = re.sub(r"\s+", " ", value)
        elif op == "strip_html":
            value = html.unescape(re.sub(r"<[^>]*>", " ", value))
    return value.strip() if ops else value


def cast_value(value: str, type_: str, decimal: str) -> Any:
    if type_ == "str":
        return value
    if type_ == "bool":
        low = value.strip().lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
        raise ValueError(f"not a boolean: {value!r}")
    thousands = "." if decimal == "," else ","
    num = re.sub(r"[\s\u00a0]", "", value).replace(thousands, "").replace(decimal, ".")
    if not re.fullmatch(r"[+-]?\d+(\.\d+)?", num):
        raise ValueError(f"not a number: {value!r}")
    if type_ == "float":
        return float(num)
    if type_ == "int":
        if "." not in num:
            return int(num)  # not via float: long IDs stay exact
        f = float(num)
        if f != int(f):
            raise ValueError(f"not an integer: {value!r}")
        return int(f)
    raise ValueError(f"unknown type: {type_}")


def _raw_values(node: Selector, rule: FieldRule) -> list[str]:
    if rule.css is not None:
        raws = [str(x) for x in node.css(rule.css).getall()]
    elif rule.xpath is not None:
        raws = [str(x) for x in node.xpath(rule.xpath).getall()]
    else:
        raws = [node.html_content]
    if rule.regex is None:
        return raws
    out = []
    for raw in raws:
        m = re.search(rule.regex, raw)
        if m:
            out.append((m.group(1) or "") if m.re.groups else m.group(0))  # an alternation may leave group 1 unset
    return out


def extract_field(node: Selector, rule: FieldRule) -> FieldValue:
    missing = [] if rule.many and rule.default is None else rule.default
    values = [clean_text(r, rule.clean) for r in _raw_values(node, rule)]
    values = [x for x in values if x != ""]
    if not values:
        return FieldValue(missing, False)
    try:
        cast = [cast_value(x, rule.type, rule.decimal) for x in (values if rule.many else values[:1])]
    except ValueError:
        return FieldValue(missing, False)
    return FieldValue(cast if rule.many else cast[0], True)


def extract_items(node: Selector, items: ItemsRule, carry: dict[str, Any], url: str, scraped_at: str) -> ItemsResult:
    sel = items.selector
    if sel is None:
        nodes = [node]
    elif sel.css is not None:
        nodes = list(node.css(sel.css))
    else:
        nodes = list(node.xpath(sel.xpath))
    rows: list[dict[str, Any]] = []
    skipped = defaults = 0
    for el in nodes:
        row = dict(carry)
        skip = False
        for name, rule in items.fields.items():
            fv = extract_field(el, rule)
            if not fv.ok:
                if rule.required:
                    skip = True
                    break
                defaults += 1
            row[name] = fv.value
        if skip:
            skipped += 1
            continue
        row["_url"] = url
        row["_scraped_at"] = scraped_at
        rows.append(row)
    return ItemsResult(rows, skipped, defaults)


def extract_carry(node: Selector, rules: dict[str, FieldRule]) -> dict[str, Any]:
    return {name: extract_field(node, rule).value for name, rule in rules.items()}
