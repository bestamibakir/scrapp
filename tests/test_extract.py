import pytest
from scrapling.parser import Selector

from scraper.config import FieldRule, ItemsRule, SelectorRule
from scraper.extract import FieldValue, cast_value, extract_carry, extract_field, extract_items

HTML = """<html><body><h1> Ürün  1 </h1><p class="price">1.234,50 TL</p><p id="d">Satır<br>iki <b>kalın</b> &amp; ince</p>
<ul class="t"><li>a</li><li>b</li></ul><div class="card"><span class="n">A</span></div><div class="card"><span class="n">B</span><i>x</i></div></body></html>"""
N = Selector(content=HTML, url="https://e.com/x")


def v(**kw):
    return extract_field(N, FieldRule(**kw))


def test_css_text_default_clean(): assert v(css="h1::text") == FieldValue("Ürün 1", True)
def test_regex_on_selected_text_comma_decimal(): assert v(css="p.price::text", regex=r"([0-9.,]+)", type="float", decimal=",").value == 1234.5
def test_regex_only_on_raw_html(): assert v(regex=r'class="price">([^<]+)').value == "1.234,50 TL"
def test_strip_html(): assert v(css="#d", clean=["strip_html", "collapse_ws"]).value == "Satır iki kalın & ince"
def test_many(): assert v(css="ul.t li::text", many=True).value == ["a", "b"]
def test_xpath_string(): assert v(xpath="normalize-space(//h1)").value == "Ürün 1"
def test_missing_uses_default(): assert v(css=".nope::text", default="yok") == FieldValue("yok", False)
def test_bad_cast_uses_default(): assert v(css="h1::text", type="int", default=0) == FieldValue(0, False)
def test_many_missing_is_empty_list(): assert v(css=".nope::text", many=True) == FieldValue([], False)


@pytest.mark.parametrize("raw,exp", [("Evet", True), ("yok", False), ("1", True)])
def test_bool_cast(raw, exp): assert cast_value(raw, "bool", ".") is exp


def test_int_rejects_fraction():
    with pytest.raises(ValueError):
        cast_value("1,5", "int", ",")
    assert cast_value("-1.234", "int", ",") == -1234


def test_items_selector_carry_and_meta():
    items = ItemsRule(selector=SelectorRule(css=".card"), fields={"n": FieldRule(css=".n::text"), "i": FieldRule(css="i::text", required=True)})
    r = extract_items(N, items, carry={"cat": "K", "n": "ezilir"}, url="https://e.com/x", scraped_at="T")
    assert r.rows == [{"cat": "K", "n": "B", "i": "x", "_url": "https://e.com/x", "_scraped_at": "T"}]
    assert r.skipped_required == 1


def test_items_without_selector_is_single_row_and_counts_defaults():
    items = ItemsRule(fields={"t": FieldRule(css="h1::text"), "m": FieldRule(css=".nope::text", default="-")})
    r = extract_items(N, items, carry={}, url="u", scraped_at="T")
    assert r.rows == [{"t": "Ürün 1", "m": "-", "_url": "u", "_scraped_at": "T"}]
    assert r.defaults_used == 1


def test_extract_carry():
    assert extract_carry(N, {"t": FieldRule(css="h1::text")}) == {"t": "Ürün 1"}


@pytest.mark.parametrize("raw", ["inf", "Infinity", "nan", "1e5", "1_000"])
def test_non_plain_numbers_use_default(raw):
    for t in ("int", "float"):
        with pytest.raises(ValueError):
            cast_value(raw, t, ".")
    n = Selector(content=f"<p>{raw}</p>", url="u")
    assert extract_field(n, FieldRule(css="p::text", type="int", default=0)) == FieldValue(0, False)


def test_single_value_ignores_bad_later_matches():
    assert v(css="ul.t li::text", type="int", many=False).ok is False  # a is bad
    n = Selector(content="<ul><li>5</li><li>x</li></ul>", url="u")
    assert extract_field(n, FieldRule(css="li::text", type="int")) == FieldValue(5, True)

def test_regex_alternation_without_group_match(): assert v(css="p.price::text", regex=r"([0-9.,]+) X|TL", default="yok") == FieldValue("yok", False)
def test_int_keeps_long_ids_exact(): assert cast_value("12345678901234567", "int", ".") == 12345678901234567 and cast_value("1.0", "int", ".") == 1
