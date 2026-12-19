"""Job-file schema (Pydantic), loader and environment settings."""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import yaml
from dotenv import load_dotenv
from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

_NOT_IMPLEMENTED_ENGINES = ("scrapy", "crawl4ai")


class ConfigError(Exception):
    pass


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _check_engine(v: str | None) -> str | None:
    if v in _NOT_IMPLEMENTED_ENGINES:
        raise ValueError(f"'{v}' motoru henüz uygulanmadı; arayüz: src/scraper/engines/base.py")
    return v


def _exactly_one(**kw: Any) -> None:
    if sum(v is not None for v in kw.values()) != 1:
        raise ValueError("şunlardan tam biri verilmeli: " + ", ".join(kw))


class SelectorRule(_Model):
    css: str | None = None
    xpath: str | None = None

    @model_validator(mode="after")
    def _one(self):
        _exactly_one(css=self.css, xpath=self.xpath)
        return self


class FieldRule(_Model):
    css: str | None = None
    xpath: str | None = None
    regex: str | None = None
    many: bool = False
    clean: list[Literal["strip", "collapse_ws", "strip_html"]] = ["strip", "collapse_ws"]
    type: Literal["str", "int", "float", "bool"] = "str"
    decimal: Literal[",", "."] = "."
    default: Any = None
    required: bool = False

    @field_validator("regex")
    @classmethod
    def _regex_ok(cls, v):
        if v is not None:
            try:
                re.compile(v)
            except re.error as e:
                raise ValueError(f"geçersiz düzenli ifade: {e}") from None
        return v

    @model_validator(mode="after")
    def _sources(self):
        if self.css is not None and self.xpath is not None:
            raise ValueError("css ve xpath birlikte verilemez")
        if self.css is None and self.xpath is None and self.regex is None:
            raise ValueError("css, xpath veya regex'ten en az biri gerekli")
        return self


class ItemsRule(_Model):
    selector: SelectorRule | None = None
    fields: dict[str, FieldRule]


class FollowRule(_Model):
    css: str | None = None
    xpath: str | None = None
    page: str
    carry: dict[str, FieldRule] = {}

    @model_validator(mode="after")
    def _one(self):
        _exactly_one(css=self.css, xpath=self.xpath)
        return self


class Pagination(_Model):
    type: Literal["next_link", "query_param", "infinite_scroll"]
    css: str | None = None
    xpath: str | None = None
    # spec section 7 writes `max` for query_param
    max_pages: int = Field(50, ge=1, validation_alias=AliasChoices("max_pages", "max"))
    param: str = "page"
    start: int = 1
    step: int = 1
    stop_when_empty: bool = True
    item_selector: str | None = None
    max_scrolls: int = Field(30, ge=1)
    wait_ms: int = Field(1000, ge=0)

    @model_validator(mode="after")
    def _required(self):
        if self.type == "next_link" and self.css is None and self.xpath is None:
            raise ValueError("next_link için css veya xpath gerekli")
        if self.type == "infinite_scroll" and not self.item_selector:
            raise ValueError("infinite_scroll için item_selector gerekli")
        return self


class ScrollAction(_Model):
    times: int = 1
    wait_ms: int = Field(1000, ge=0)


class Action(_Model):
    scroll: ScrollAction | None = None
    click: str | None = None
    wait_for: str | None = None
    wait_ms: int | None = Field(None, ge=0)

    @model_validator(mode="after")
    def _one(self):
        _exactly_one(scroll=self.scroll, click=self.click, wait_for=self.wait_for, wait_ms=self.wait_ms)
        return self


class PageRule(_Model):
    engine: Literal["auto", "http", "browser", "playwright", "scrapy", "crawl4ai"] | None = None
    expect: SelectorRule | None = None
    items: ItemsRule | None = None
    follow: list[FollowRule] = []
    pagination: Pagination | None = None
    actions: list[Action] = []

    _engine_ok = field_validator("engine")(lambda cls, v: _check_engine(v))


class RateLimit(_Model):
    min_delay: float = Field(1.0, ge=0)
    jitter: float = Field(0.5, ge=0)


class RetryConfig(_Model):
    max_attempts: int = Field(4, ge=1)
    backoff_base: float = Field(1.0, ge=0)
    backoff_max: float = Field(60.0, ge=0)


class HealthCheck(_Model):
    enabled: bool = True
    interval: float = Field(300, gt=0)
    url: str = "https://www.gstatic.com/generate_204"


class ProxyConfig(_Model):
    pool: Literal["none", "datacenter", "isp", "residential"] = "none"
    rotation: Literal["round_robin", "random", "sticky"] = "round_robin"
    cooldown: float = 60
    max_failures: int = 5
    health_check: HealthCheck = HealthCheck()


class BrowserConfig(_Model):
    headless: bool = True
    max_tabs: int = Field(4, ge=1)
    recycle_after: int = Field(150, ge=1)
    block_resources: list[str] = ["image", "media", "font"]
    block_ads: bool = True
    blocked_domains: list[str] = ["google-analytics.com", "doubleclick.net"]
    solve_cloudflare: Literal["auto", "always", "never"] = "auto"


class DetectConfig(_Model):
    block_statuses: list[int] = [403, 429, 503]
    min_body_bytes: int = 512
    markers: list[str] = []
    captcha_solver: Literal["none", "manual"] = "none"

    @field_validator("captcha_solver")
    @classmethod
    def _solver_ok(cls, v):
        if v == "manual":
            raise ValueError("'manual' CAPTCHA çözücü henüz uygulanmadı; arayüz: src/scraper/detect.py")
        return v


class OutputConfig(_Model):
    dir: str = "output"
    filename: str = "{job}_{date}.csv"
    encoding: Literal["utf-8", "utf-8-sig"] = "utf-8-sig"
    delimiter: Literal[",", ";"] = ";"
    quoting: Literal["minimal", "all"] = "minimal"
    list_mode: Literal["join", "json"] = "join"
    join_sep: str = " | "
    include_meta: bool = True
    rotate_rows: int = Field(100000, ge=0)  # 0: no rotation
    flush_rows: int = Field(50, ge=1)
    flush_seconds: float = Field(5, ge=0)
    escape_formulas: bool = True
    dedup_key: list[str] = []


class JobConfig(_Model):
    name: str = Field(pattern=r"^[a-z0-9_-]+$")
    engine: Literal["auto", "http", "browser", "playwright", "scrapy", "crawl4ai"] = "auto"
    start_urls: list[str] = Field(min_length=1)
    start_page: str
    allowed_domains: list[str] = []
    max_depth: int = 5
    concurrency: int = Field(4, ge=1)
    per_domain_concurrency: int = Field(2, ge=1)
    rate_limit: RateLimit = RateLimit()
    robots_txt: bool = True
    retry: RetryConfig = RetryConfig()
    timeout: float = Field(30, gt=0)
    headers: dict[str, str] = {}
    cookies: dict[str, str] = {}
    proxy: ProxyConfig = ProxyConfig()
    browser: BrowserConfig = BrowserConfig()
    detect: DetectConfig = DetectConfig()
    pages: dict[str, PageRule]
    output: OutputConfig = OutputConfig()

    _engine_ok = field_validator("engine")(lambda cls, v: _check_engine(v))

    @model_validator(mode="after")
    def _cross_checks(self):
        if self.start_page not in self.pages:
            raise ValueError(f"start_page: '{self.start_page}' pages içinde tanımlı değil")
        for pname, page in self.pages.items():
            for i, f in enumerate(page.follow):
                if f.page not in self.pages:
                    raise ValueError(f"pages.{pname}.follow.{i}.page: '{f.page}' pages içinde tanımlı değil")
            scroll = page.pagination is not None and page.pagination.type == "infinite_scroll"
            if self.effective_engine(pname) == "http" and (page.actions or scroll):
                raise ValueError(f"pages.{pname}: actions/infinite_scroll için tarayıcı motoru gerekli (http olamaz)")
        out = self.output
        if not out.dedup_key:
            if not out.include_meta:
                raise ValueError("output.include_meta: dedup_key boşken _url anahtarı için include_meta true olmalı")
            if any(p.items and p.items.selector for p in self.pages.values()):
                raise ValueError("output.dedup_key: items.selector varken dedup_key zorunlu")
        cols = self.columns()
        for k in out.dedup_key:
            if k not in cols:
                raise ValueError(f"output.dedup_key: '{k}' sütunlar arasında yok")
        return self

    def columns(self) -> list[str]:
        cols: list[str] = []
        for page in self.pages.values():
            names = list(page.items.fields) if page.items else []
            for f in page.follow:
                names += f.carry
            for n in names:
                if n not in cols:
                    cols.append(n)
        if self.output.include_meta:
            cols += ["_url", "_scraped_at"]
        return cols

    def effective_engine(self, page: str) -> Literal["auto", "http", "browser"]:
        rule = self.pages[page]
        eng = rule.engine or self.engine
        if eng == "playwright":
            return "browser"
        if eng == "auto" and (rule.actions or (rule.pagination and rule.pagination.type == "infinite_scroll")):
            return "browser"
        return eng  # type: ignore[return-value]  # scrapy/crawl4ai rejected at validation

    def domains(self) -> list[str]:
        return [d.lower() for d in self.allowed_domains] or [urlparse(u).hostname or "" for u in self.start_urls]

    def schema_hash(self) -> str:
        o = self.output
        payload = {"columns": self.columns(), "dedup_key": o.dedup_key, "delimiter": o.delimiter, "encoding": o.encoding}
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _invalid(title: str, e: ValidationError) -> ConfigError:
    lines = [title]
    for err in e.errors():
        loc = ".".join(str(p) for p in err["loc"])
        msg = err["msg"].removeprefix("Value error, ")
        lines.append(f"  - {loc}: {msg}" if loc else f"  - {msg}")
    return ConfigError("\n".join(lines))


def load_job(path: Path) -> JobConfig:
    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ConfigError(f"Görev dosyası geçersiz: {path}\n  - dosya bir YAML eşlemesi olmalı")
        return JobConfig.model_validate(data)
    except ValidationError as e:
        raise _invalid(f"Görev dosyası geçersiz: {path}", e) from None
    except UnicodeDecodeError:
        raise ConfigError(f"Görev dosyası geçersiz: {path}\n  - dosya UTF-8 olmalı (ör. Not Defteri'nde UTF-8 olarak kaydedin)") from None
    except (yaml.YAMLError, OSError) as e:
        raise ConfigError(f"Görev dosyası geçersiz: {path}\n  - {e}") from None


class Settings(BaseModel):
    proxies: dict[str, str] = {}
    proxy_api_refresh: float = Field(600, gt=0)
    log_level: str = "INFO"
    log_format: Literal["text", "json"] = "text"


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    if env is None:
        load_dotenv(override=False)
        env = os.environ
    kw: dict[str, Any] = {
        "proxies": {p: env[f"PROXIES_{p.upper()}"] for p in ("datacenter", "isp", "residential") if env.get(f"PROXIES_{p.upper()}")}
    }
    for field, var in (("proxy_api_refresh", "PROXY_API_REFRESH"), ("log_level", "LOG_LEVEL"), ("log_format", "LOG_FORMAT")):
        if env.get(var):
            kw[field] = env[var]
    try:
        return Settings(**kw)
    except ValidationError as e:
        raise _invalid("Ortam ayarları geçersiz (.env / ortam değişkenleri)", e) from None
