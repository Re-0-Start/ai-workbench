"""Passive fixed-provider search and a portable, offline lexical passage index."""
from __future__ import annotations

from collections import Counter
from heapq import nlargest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import html
from html.parser import HTMLParser
import http.client
import ipaddress
import json
import math
import re
import ssl
import time
import unicodedata
from urllib.parse import parse_qs, parse_qsl, quote, urlencode, urlsplit
import xml.etree.ElementTree as ET


__all__ = ["SPECS", "run"]

_FILES = {"type": "array", "items": {"type": "string", "format": "file"},
          "minItems": 1, "maxItems": 64,
          "description": "仅列出要检索的 UTF-8 纯文本、Markdown、CSV、JSON 或 JSONL 文件。"}
_LIMIT = {"type": "integer", "minimum": 1, "maximum": 30, "default": 10}
_QUERY = {"type": "string", "minLength": 1, "maxLength": 256}
_ONLINE = {
    "network": {"type": "boolean", "enum": [True],
                "description": "必须显式同意联网。检索词会发送给所选搜索服务，请勿填写私密数据。"},
    "timeout": {"type": "integer", "minimum": 2, "maximum": 30, "default": 15,
                "description": "每个来源的请求时间预算（秒），含一次可选的瞬时故障重试。"},
    "limit": _LIMIT,
}
_OUTPUTS = ["report", "query", "status", "sources", "results", "count", "retrieved_at"]
_WEB = ["bing_cn", "wikipedia", "hackernews", "duckduckgo", "brave", "yahoo"]
_SCHOLAR = ["crossref", "europe_pmc", "nature", "nature_rss"]
_NEWS = ["chinanews", "nasa", "nature_rss", "hackernews"]


def _sources(names, default):
    return {"type": "array", "items": {"type": "string", "enum": names},
            "minItems": 1, "maxItems": len(names), "default": default,
            "description": "只访问选中的来源，按给定顺序处理同分结果。"}


SPECS = {
    "search.web": {
        "summary": "跨来源网页检索、去重和引用 / live web metasearch",
        "engine": "HTTPS + MediaWiki + HN Search + optional ddgs parsers",
        "tags": ["联网", "网页搜索", "必应", "维基百科", "DuckDuckGo", "Brave", "Yahoo", "引用", "RRF"],
        "network": True,
        "inputs": {**_ONLINE, "query": _QUERY, "sources": _sources(_WEB, _WEB[:3]),
                   "language": {"type": "string", "enum": ["zh", "en"], "default": "zh",
                                "description": "选择中英文维基百科版本。其他来源使用原始检索词。"}},
        "required": ["network", "query"], "outputs": _OUTPUTS, "requires": [],
        "example": {"query": "Python asyncio", "network": True, "language": "en", "limit": 5},
    },
    "search.scholar": {
        "summary": "学术文献与 Nature 正刊检索 / scholarly DOI search",
        "engine": "Crossref + Europe PMC + Nature RSS",
        "tags": ["论文", "期刊", "科研", "学术搜索", "DOI", "文献", "自然", "Nature", "Crossref", "Europe PMC"],
        "network": True,
        "inputs": {**_ONLINE, "query": _QUERY, "sources": _sources(_SCHOLAR, _SCHOLAR[:2]),
                   "sort": {"type": "string", "enum": ["relevance", "recent"], "default": "relevance"}},
        "required": ["network", "query"], "outputs": _OUTPUTS, "requires": [],
        "example": {"query": "quantum computing", "sources": ["nature", "nature_rss"],
                    "network": True, "limit": 5},
    },
    "search.github": {
        "summary": "GitHub 公开仓库、议题与合并请求检索 / public repository, issue and PR search",
        "engine": "GitHub public REST search API",
        "tags": ["开源", "开发", "仓库", "GitHub", "issue", "PR", "星标", "repository"],
        "network": True,
        "inputs": {**_ONLINE, "query": _QUERY,
                   "kind": {"type": "string", "enum": ["repositories", "issues", "pull_requests"],
                            "default": "repositories"},
                   "sort": {"type": "string", "enum": ["relevance", "updated", "stars"],
                            "default": "relevance", "description": "stars 只适用于仓库。"}},
        "required": ["network", "query"], "outputs": _OUTPUTS, "requires": [],
        "example": {"query": "org:python cpython", "network": True, "limit": 3},
    },
    "search.news": {
        "summary": "即时新闻与科技资讯按时间整理 / live news and RSS digest",
        "engine": "China News + NASA + Nature RSS + HN Search",
        "tags": ["新闻", "实时", "资讯", "中新网", "NASA", "RSS", "Nature", "Hacker News"],
        "network": True,
        "inputs": {**_ONLINE, "sources": _sources(_NEWS, _NEWS[:2]),
                   "query": {"type": "string", "maxLength": 256, "default": "",
                             "description": "留空获取最近条目。RSS 在本地过滤，Hacker News 会接收检索词。"}},
        "required": ["network"], "outputs": _OUTPUTS, "requires": [],
        "example": {"network": True, "sources": ["chinanews", "nasa"], "limit": 8},
    },
    "search.index": {
        "summary": "为指定中英文文本与 JSON 建立离线段落索引 / build offline passage index",
        "engine": "Python stdlib + UTF-8 lexical index",
        "tags": ["索引", "离线", "私有知识库", "文本", "JSON", "本地", "RAG"],
        "inputs": {"files": _FILES}, "required": ["files"], "requires": [],
        "outputs": ["index", "documents", "passages", "sources"],
        "example": {"files": ["notes.md", "records.json"]},
    },
    "search.local": {
        "summary": "离线排序与行号、JSON 指针引用 / local BM25 retrieval with citations",
        "engine": "Python stdlib + BM25",
        "tags": ["全文检索", "本地搜索", "离线", "引用", "RAG", "知识库", "BM25", "JSON Pointer"],
        "inputs": {"files": _FILES, "query": _QUERY, "limit": _LIMIT,
                   "index": {"type": "string", "format": "file",
                             "description": "search.index 生成的快照。与 files 二选一。"}},
        "required": ["query"], "outputs": _OUTPUTS, "requires": [],
        "example": {"files": ["notes.md", "records.json"], "query": "轨道", "limit": 5},
    },
}

# Provider keys are internal. No host, path, credential or proxy is read from the caller.
_ENDPOINTS = {
    "bing_cn": "https://cn.bing.com/search",
    "wikipedia_en": "https://en.wikipedia.org/w/rest.php/v1/search/page",
    "wikipedia_zh": "https://zh.wikipedia.org/w/rest.php/v1/search/page",
    "hackernews": "https://hn.algolia.com/api/v1/search",
    "hackernews_recent": "https://hn.algolia.com/api/v1/search_by_date",
    "duckduckgo": "https://html.duckduckgo.com/html/",
    "brave": "https://search.brave.com/search",
    "yahoo": "https://search.yahoo.com/search",
    "crossref": "https://api.crossref.org/works",
    "nature": "https://api.crossref.org/journals/0028-0836/works",
    "europe_pmc": "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
    "nature_rss": "https://www.nature.com/nature.rss",
    "chinanews": "https://www.chinanews.com.cn/rss/scroll-news.xml",
    "nasa": "https://www.nasa.gov/feed/",
    "github_repositories": "https://api.github.com/search/repositories",
    "github_issues": "https://api.github.com/search/issues",
}
_CHALLENGE = (r"(?is)<title[^>]*>\s*(?:captcha|client challenge|security challenge|unusual traffic|"
              r"access denied|robot check|人机验证)\s*</title>")
_CONTROL = r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]"
_SECRET = (r"(?i)(?:\b(?:token|password|api[_-]?key|authorization|secret|cookie|密码|密钥)\s*[:=]\s*\S{4,}"
           r"|\bbearer\s+[-\w.]{12,}|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|AKIA)[-\w]{12,}"
           r"|BEGIN [A-Z ]*PRIVATE KEY|https?://[^/\s:@]+:[^\s@]+@)")
_MAX_RESPONSE = 3 * 1024 * 1024
_FEEDS = ("nasa", "chinanews", "nature_rss")


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _now():
    return _iso(datetime.now(timezone.utc))


def _date(value):
    """Preserve partial publication dates. Never fill missing dates with retrieval time."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    try:
        if re.fullmatch(r"\d{4}(?:-\d\d)?", value):
            date.fromisoformat(value + ("-01-01" if len(value) == 4 else "-01"))
            return value
        if re.fullmatch(r"\d{4}-\d\d-\d\d", value):
            return date.fromisoformat(value).isoformat()
        try:
            dt = datetime.fromisoformat(value)
        except ValueError:
            dt = parsedate_to_datetime(value)
        return _iso(dt) if dt.tzinfo is not None else dt.isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError):
        return None


def _clean(value, limit=360):
    if not isinstance(value, str):
        return ""
    text = html.unescape(re.sub(r"<[/!?a-zA-Z][^<>]{0,512}>", " ", value[:8192]))
    return " ".join(re.sub(_CONTROL, " ", text).split())[:limit]


def _safe_link(value):
    """Return a plain citation string only. Links from results are never fetched."""
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        return ""
    if re.search(_CONTROL, value) or re.search(r'[\s\\<>"\x60]', value):
        return ""
    try:
        u = urlsplit(value)
        host = (u.hostname or "").lower().rstrip(".")
        if (u.scheme not in ("http", "https") or not host or u.username is not None
                or u.password is not None or u.port not in (None, 80, 443)
                or host.endswith((".local", ".localhost", ".internal")) or "%" in host):
            return ""
        try:
            if not ipaddress.ip_address(host).is_global:
                return ""
        except ValueError:
            name = host.encode("idna").decode("ascii")
            if not re.fullmatch(r"[\w.-]+\.[a-zA-Z][\w-]*", name):
                return ""
        pairs = parse_qsl(u.query, keep_blank_values=True, max_num_fields=64)
        if any(k.casefold() in ("token", "access_token", "api_key", "password", "x-amz-signature",
                                "signature", "auth", "apikey") for k, _ in pairs):
            return ""
        return value
    except (UnicodeError, ValueError):
        return ""


def _result(title, link, snippet="", published=None, **fields):
    title, link = _clean(title, 260), _safe_link(link)
    if not title or not link:
        return None
    return {"title": title, "url": link, "snippet": _clean(snippet),
            "published_at": _date(published), **fields}


def _identity(row):
    if row.get("doi"):
        return ("doi", row["doi"].casefold())
    u = urlsplit(row["url"])
    pairs = parse_qsl(u.query, keep_blank_values=True)
    key = [(k, v) for k, v in pairs if not k.lower().startswith("utm_")
           and k.lower() not in ("fbclid", "gclid", "msclkid")]
    return ("url", u.netloc.casefold(), u.path.rstrip("/"), tuple(key))


class _Problem(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.info = {"code": code, "message": message, **details}


def _http_error(response):
    status = response.status
    detail = {"http_status": status}
    if status == 429 or (status == 403 and response.getheader("X-RateLimit-Remaining") == "0"):
        delay = response.getheader("Retry-After", "")
        reset = response.getheader("X-RateLimit-Reset", "")
        if re.fullmatch(r"[0-9]{1,8}", delay):
            detail["retry_after_seconds"] = int(delay)
        elif re.fullmatch(r"[0-9]{1,11}", reset):
            detail["retry_after_seconds"] = max(0, int(reset) - int(time.time()))
        raise _Problem("rate_limited", "该来源的公共访问额度已用完，请稍后再试。", **detail)
    if 300 <= status < 400:
        raise _Problem("redirect", "来源要求跳转，已停止请求。", **detail)
    if status in (401, 403, 451):
        raise _Problem("denied", "来源拒绝了公开请求，可选择其他来源。", **detail)
    if status == 202:
        raise _Problem("challenge", "来源暂未返回可读结果，可能需要人工验证。", **detail)
    if status in (400, 422):
        raise _Problem("invalid_query", "来源未接受检索词，请检查语法、长度或公开范围。", **detail)
    raise _Problem("http", "该来源的服务暂时不可用。", **detail)


def _read_response(host, path, deadline):
    conn = http.client.HTTPSConnection(host, timeout=max(0.1, deadline - time.monotonic()))
    try:
        conn.request("GET", path, headers={"User-Agent": "AIWorkbench-search/1.0 (read-only search client)",
                                           "Accept-Encoding": "identity", "Accept": "*/*"})
        response = conn.getresponse()
        if response.status != 200:
            _http_error(response)
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise _Problem("invalid_response", "该来源返回了不支持的压缩格式。")
        body = bytearray()
        while len(body) <= _MAX_RESPONSE:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            if conn.sock is not None:
                conn.sock.settimeout(remaining)
            block = response.read1(min(65536, _MAX_RESPONSE + 1 - len(body)))
            if not block:
                if response.length:
                    raise http.client.IncompleteRead(b"")
                return bytes(body)
            body.extend(block)
        raise _Problem("oversize", "单个来源的响应超过 3 MiB。")
    finally:
        conn.close()


def _get(source, params, timeout):
    endpoint = urlsplit(_ENDPOINTS[source])
    path = endpoint.path + (("?" + urlencode(params)) if params else "")
    deadline = time.monotonic() + timeout
    for attempt in range(2):
        try:
            return _read_response(endpoint.hostname, path, deadline)
        except ssl.SSLCertVerificationError:
            raise _Problem("tls", "来源的 TLS 证书未通过验证，已停止请求。") from None
        except _Problem as exc:
            if exc.info.get("http_status") not in (500, 502, 503, 504) or attempt:
                raise
        except (OSError, http.client.HTTPException):
            if attempt or time.monotonic() + 1 >= deadline:
                raise
        if time.monotonic() + 1 >= deadline:
            raise TimeoutError
        time.sleep(0.35)


class _BingResults(HTMLParser):
    """Collect only organic result headings and their associated snippet paragraphs."""
    def __init__(self):
        super().__init__()
        self.rows = []
        self.active = self.heading = self.paragraph = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "li" and "b_algo" in (a.get("class") or "").split():
            self.active = True
            self.href, self.title, self.snippet = "", [], []
        if self.active:
            if tag == "h2":
                self.heading = True
            elif tag == "a" and self.heading:
                self.href = a.get("href") or ""
            elif tag == "p":
                self.paragraph = True

    def handle_data(self, data):
        if self.active and self.heading:
            self.title.append(data)
        elif self.active and self.paragraph:
            self.snippet.append(data)

    def handle_endtag(self, tag):
        if tag == "h2":
            self.heading = False
        if tag == "p":
            self.paragraph = False
        if tag == "li" and self.active:
            self.active = self.heading = self.paragraph = False
            self.rows.append(_result("".join(self.title), self.href, "".join(self.snippet)))


def _web_html(source, text):
    if source == "bing_cn":
        parser = _BingResults()
        try:
            parser.feed(text)
            parser.close()
        except AssertionError as exc:
            raise _Problem("unrecognized_layout", "网页中含有无法识别的标记。") from exc
        rows = parser.rows
    else:
        # ddgs' full HTTP client can use DDGS_PROXY and switch to unselected
        # engines. Only its parser runs here, without constructing a client.
        try:
            from ddgs.engines import ENGINES
            engine = ENGINES["text"][source]
        except (ImportError, KeyError):
            raise _Problem("dependency", "缺少此来源的 ddgs 解析器，可切换到默认来源。") from None
        parser = engine.__new__(engine)
        try:
            items = parser.post_extract_results(parser.extract_results(text))
        except Exception as exc:
            # lxml and ddgs use their own parser exceptions. Remote markup
            # from one provider must not suppress the other providers' rows.
            raise _Problem("unrecognized_layout", "无法识别该来源的结果页面。") from exc
        rows = []
        for item in items[:60]:
            href = item.href
            if source == "duckduckgo" and href.startswith(("//duckduckgo.com/l/", "https://duckduckgo.com/l/")):
                href = parse_qs(urlsplit(href).query).get("uddg", [""])[0]
            rows.append(_result(item.title, href, item.body))
    if not any(rows):
        raise _Problem("unrecognized_layout", "未识别出网页结果，可能无匹配、受限或页面格式已改变。")
    return rows


def _doi(value):
    if not isinstance(value, str):
        return ""
    value = re.sub(r"^(?:https?://(?:dx\.)?doi.org/|doi:\s*)", "", value.strip(), flags=re.I)
    return value if re.fullmatch(r"10\.[0-9]{4,9}/[^\s<>]{1,300}", value) else ""


def _doi_url(doi):
    return "https://doi.org/" + quote(doi, safe="/:;()-._") if doi else ""


def _feed(text, query):
    # Input has already been decoded as UTF-8. Reject declarations before
    # parsing, including DTDs with local files, recursive or external entities.
    if "\x00" in text or re.search(r"(?i)<!\s*(?:DOCTYPE|ENTITY)", text):
        raise ValueError("Unsafe XML")
    root = ET.fromstring(text)
    if root.tag.split("}")[-1] not in ("rss", "RDF", "feed"):
        raise ValueError("Expected RSS or Atom")
    terms = _fold(query).split()
    results = []
    for node in root.iter():
        if node.tag.split("}")[-1] not in ("item", "entry"):
            continue
        fields = {}
        for child in node:
            tag = child.tag.split("}")[-1]
            if tag in ("title", "link", "description", "summary", "pubDate", "date", "published", "doi"):
                fields[tag] = ("".join(child.itertext()).strip() or child.get("href", ""))[:8192]
        title = fields.get("title", "")
        description = fields.get("description") or fields.get("summary", "")
        haystack = _fold(_clean(title) + " " + _clean(description, 8192))
        if not all(term in haystack for term in terms):
            continue
        published = fields.get("pubDate") or fields.get("date") or fields.get("published")
        doi = _doi(fields.get("doi"))
        link = fields.get("link") or _doi_url(doi)
        results.append(_result(title, link, description, published, **({"doi": doi} if doi else {})))
    return results


def _first(values):
    return values[0] if isinstance(values, list) and values else ""


def _crossref(item):
    doi = _doi(item.get("DOI"))
    published = None
    for field in ("published", "published-online", "published-print", "issued"):
        parts = _first((item.get(field) or {}).get("date-parts"))
        if parts and all(type(n) is int for n in parts):
            published = _date("-".join(f"{v:02}" for v in parts[:3]))
            if published:
                break
    names = []
    for author in (item.get("author") or [])[:8]:
        full_name = " ".join(_clean(author.get(k), 80) for k in ("given", "family")).strip()
        names.append(full_name or _clean(author.get("name"), 120))
    return _result(_first(item.get("title")), _doi_url(doi) or item.get("URL"),
                   published=published, doi=doi or None, authors=", ".join(filter(None, names))[:380],
                   journal=_clean(_first(item.get("container-title")), 180),
                   record_type=_clean(item.get("type"), 60))


def _europe_pmc(item):
    doi = _doi(item.get("doi"))
    source, identifier = item.get("source", ""), item.get("id", "")
    link = _doi_url(doi)
    if not link and re.fullmatch(r"[A-Z]{2,8}", source) and re.fullmatch(r"[\w.-]{1,80}", identifier):
        link = f"https://europepmc.org/article/{source}/{identifier}"
    return _result(item.get("title"), link, published=item.get("firstPublicationDate") or item.get("pubYear"),
                   doi=doi or None, authors=_clean(item.get("authorString"), 380),
                   journal=_clean(item.get("journalTitle"), 180), record_type=_clean(item.get("pubType"), 60))


def _github(item, kind):
    link = item.get("html_url", "")
    if item.get("private") or item.get("visibility", "public") != "public":
        return None
    if kind == "repositories":
        name = item.get("full_name", "")
        if not re.fullmatch(r"[\w-]+/[\w.-]+", name) or link != "https://github.com/" + name:
            return None
        stars = item.get("stargazers_count")
        return _result(name, link, item.get("description"), kind=kind,
                       stars=stars if type(stars) is int and stars >= 0 else None,
                       license=_clean((item.get("license") or {}).get("spdx_id"), 80) or None,
                       language=_clean(item.get("language"), 50) or None,
                       updated_at=_date(item.get("updated_at")), pushed_at=_date(item.get("pushed_at")),
                       archived=bool(item.get("archived")))
    segment = "issues" if kind == "issues" else "pull"
    if not re.fullmatch(r"https://github\.com/[\w-]+/[\w.-]+/" + segment + r"/\d+", link):
        return None
    return _result(item.get("title"), link, kind=kind, state=_clean(item.get("state"), 24),
                   created_at=_date(item.get("created_at")), updated_at=_date(item.get("updated_at")))


def _hackernews(item):
    identifier = item.get("objectID", "")
    if not re.fullmatch(r"[0-9]{1,20}", identifier):
        return None
    discussion = "https://news.ycombinator.com/item?id=" + identifier
    return _result(item.get("title"), item.get("url") or discussion,
                   submitted_at=_date(item.get("created_at")), discussion_url=discussion)


def _plan(source, op, p):
    q, limit = p["query"], p["limit"]
    if source == "wikipedia":
        return "wikipedia_" + p["language"], {"q": q, "limit": limit}
    if source == "hackernews":
        key = "hackernews_recent" if op == "search.news" else "hackernews"
        return key, {"query": q, "tags": "story", "hitsPerPage": limit}
    if source in _FEEDS:
        return source, {}
    if source in ("crossref", "nature"):
        params = {"query.bibliographic": q, "rows": limit,
                  "select": "DOI,title,container-title,published,author,type,URL"}
        if p["sort"] == "recent":
            params.update(sort="published", order="desc", filter="until-pub-date:" + _now()[:10])
        return source, params
    if source == "europe_pmc":
        if p["sort"] == "recent":
            q += " sort_date:y"
        return source, {"query": q, "format": "json", "pageSize": limit}
    if source == "github":
        key = "github_repositories" if p["kind"] == "repositories" else "github_issues"
        if key == "github_issues":
            q += " is:issue" if p["kind"] == "issues" else " is:pr"
        params = {"q": q, "per_page": limit}
        if p["sort"] != "relevance":
            params.update(sort=p["sort"], order="desc")
        return key, params
    return source, {"p" if source == "yahoo" else "q": q}


def _parse(source, text, p):
    if (re.search(r"(?i)<html\b", text[:1024]) and
            (re.search(_CHALLENGE, text[:65536]) or "anomaly-modal" in text[:65536])):
        raise _Problem("challenge", "来源要求人工验证，已停止请求。")
    if source in _FEEDS:
        return _feed(text, p["query"]), False
    if source in ("bing_cn", "duckduckgo", "brave", "yahoo"):
        return _web_html(source, text), False
    obj = json.loads(text)
    incomplete = False
    if source == "wikipedia":
        prefix = "https://" + p["language"] + ".wikipedia.org/wiki/"
        def convert(item):
            return _result(item["title"], prefix + quote(item["key"], safe="()/:"),
                           item.get("excerpt") or item.get("description"))
        items = obj["pages"]
    elif source in ("nature", "crossref"):
        items, convert = obj["message"]["items"], _crossref
    elif source == "europe_pmc":
        items, convert = obj["resultList"]["result"], _europe_pmc
    elif source == "hackernews":
        items, convert = obj["hits"], _hackernews
    else:
        items = obj["items"]
        incomplete = bool(obj.get("incomplete_results"))
        def convert(item):
            return _github(item, p["kind"])
    if not isinstance(items, list):
        raise ValueError("Response must contain an array of records")
    rows = [convert(item) for item in items[:100] if isinstance(item, dict)]
    if items and not any(rows):
        raise ValueError("No valid records")
    return rows, incomplete


def _fetch(source, op, p):
    provider, params = _plan(source, op, p)
    info = {"source": source, "endpoint": _ENDPOINTS[provider],
            "query_sent": bool(p["query"]) and source not in _FEEDS}
    try:
        text = _get(provider, params, p["timeout"]).decode("utf-8-sig")
        rows, incomplete = _parse(source, text, p)
        rows = [r for r in rows if r]
        if p.get("sort") == "recent":
            today = _now()[:10]
            current = [r for r in rows if (r["published_at"] or "")[:10] <= today]
            if len(current) < len(rows):
                info.update(future_dates_skipped=len(rows) - len(current))
                rows = current
        info.update(status="ok" if rows else "empty", count=len(rows), retrieved_at=_now())
        if incomplete:
            info.update(status="partial", code="incomplete_results", message="GitHub 提示检索可能不完整。")
        return info, rows
    except _Problem as exc:
        info.update(exc.info)
    except TimeoutError:
        info.update(code="timeout", message="连接超时，请稍后重试或增加 timeout。")
    except (OSError, http.client.HTTPException):
        info.update(code="unavailable", message="未能建立连接或接收完整响应，请稍后重试。")
    except (KeyError, TypeError, AttributeError, ValueError, IndexError, RecursionError, OverflowError,
            ET.ParseError):
        info.update(code="invalid_response", message="该来源返回了无法解析的数据。")
    info.update(status="error", count=0, retrieved_at=_now())
    return info, []


def _online(op, p):
    sources = p.get("sources", ["github"])
    # map preserves source order, so ties and attribution are deterministic.
    with ThreadPoolExecutor(max_workers=len(sources), thread_name_prefix="aiwb-search") as pool:
        pages = list(pool.map(lambda key: _fetch(key, op, p), sources))
    merged = {}
    for info, rows in pages:
        for rank, row in enumerate(rows, 1):
            key = _identity(row)
            hit = merged.setdefault(key, {**row, "source": info["source"], "sources": [], "score": 0.0,
                                          "retrieved_at": info["retrieved_at"]})
            if info["source"] in hit["sources"]:
                continue
            hit["sources"].append(info["source"])
            hit["score"] += 1 / (60 + rank)
    results = sorted(merged.values(), key=lambda r: r["score"], reverse=True)
    if op == "search.news" or p.get("sort") == "recent":
        results.sort(key=lambda r: r.get("published_at") or r.get("submitted_at") or "", reverse=True)
    for row in results:
        row["score"] = round(row["score"], 8)
    return [info for info, rows in pages], results[:p["limit"]]


# A forward index stores term frequencies with exact text and source offsets.
# It is a passive snapshot. Loading one never opens any path declared inside it.
_INDEX_FORMAT = "aiwb.search.v1"
_INPUT_BYTES = 4 * 1024 * 1024
_INDEX_BYTES = 16 * 1024 * 1024
_PASSAGES = 10000
_CHUNK = 800
_CJK = "\u3400-\u9fff\uf900-\ufaff\U00020000-\U0002fa1f\u3040-\u30ff"
_TOKEN_RE = f"[{_CJK}]+|[^\\W_{_CJK}]+"
_EXTENSIONS = (".txt", ".text", ".md", ".markdown", ".rst", ".csv", ".tsv", ".log",
               ".json", ".jsonl", ".ndjson")


def _fold(text):
    return unicodedata.normalize("NFKC", text).casefold()


def _terms(text, *, query=False):
    for word in re.findall(_TOKEN_RE, _fold(text)):
        if re.match(f"[{_CJK}]", word):
            if not query or len(word) == 1:
                yield from word
            for i in range(len(word) - 1):
                yield word[i:i + 2]
        else:
            yield word


def _segments(text):
    """Prefer word and sentence boundaries. Overlap when there is no separator."""
    start = 0
    while start + _CHUNK < len(text):
        end = start + _CHUNK
        breaks = list(re.finditer(r"[\s。！？；，、.!?,;]", text[end - 200:end]))
        if breaks:
            end = end - 200 + breaks[-1].end()
        yield start, text[start:end]
        start = end if breaks else end - 32
    if start < len(text):
        yield start, text[start:]


def _json_values(value, pointer="", depth=0):
    if depth > 48 or len(pointer) > 512:
        raise ValueError("JSON 嵌套层数超过 48 或指针长度超过 512。")
    if isinstance(value, dict):
        for key, child in value.items():
            token = key.replace("~", "~0").replace("/", "~1")
            yield from _json_values(child, pointer + "/" + token, depth + 1)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from _json_values(child, f"{pointer}/{i}", depth + 1)
    elif value is not None:
        text = value if isinstance(value, str) else json.dumps(value, allow_nan=False)
        if re.search(_CONTROL, pointer) or re.search(r"[\r\n\t]", pointer) or re.search(_CONTROL, text):
            raise ValueError("JSON 包含无法安全引用的控制字符。")
        for offset, chunk in _segments(text):
            yield pointer, chunk, offset


def _text_values(text):
    """Group adjacent nonblank lines, retaining one-based line numbers."""
    current = ""
    start = end = 0
    for number, line in enumerate(text.splitlines(), 1):
        if current and (not line.strip() or len(current) + 1 + len(line) > _CHUNK):
            yield f"L{start}" + (f"-L{end}" if end > start else ""), current, 0
            current = ""
        if not line.strip():
            continue
        if len(line) > _CHUNK:
            for offset, chunk in _segments(line):
                yield f"L{number}", chunk, offset
            continue
        if current:
            current += "\n"
        else:
            start = number
        current += line
        end = number
    if current:
        yield f"L{start}" + (f"-L{end}" if end > start else ""), current, 0


def _passages(text, suffix):
    if suffix == ".json":
        yield from _json_values(json.loads(text))
    elif suffix in (".jsonl", ".ndjson"):
        for n, line in enumerate(text.splitlines(), 1):
            if line.strip():
                for pointer, value, offset in _json_values(json.loads(line)):
                    yield f"L{n}" + pointer, value, offset
    else:
        yield from _text_values(text)


def _read_local(path, limit):
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("本地输入总量限 4 MiB，已生成的索引限 16 MiB。")
    return raw


def _valid_name(value):
    return (isinstance(value, str) and 0 < len(value) <= 1024 and not re.search(_CONTROL, value)
            and not re.search(r"[:\\\r\n\t]", value) and not set(value.split("/")) & {"", ".", ".."})


def _build(files, ctx):
    sources, passages = [], []
    seen = set()
    remaining, entries = _INPUT_BYTES, 0
    for name in files:
        path = ctx.file(name)
        if path in seen:
            continue
        seen.add(path)
        suffix = path.suffix.lower()
        if suffix not in _EXTENSIONS:
            raise ValueError("只支持 UTF-8 纯文本、Markdown、RST、CSV、TSV、日志、JSON 和 JSONL。")
        label = path.relative_to(ctx.workspace).as_posix() if path.is_relative_to(ctx.workspace) else path.name
        if not _valid_name(label):
            raise ValueError("该文件名无法安全地引用。")
        raw = _read_local(path, remaining)
        remaining -= len(raw)
        text = raw.decode("utf-8-sig")
        if re.search(_CONTROL, text):
            raise ValueError("检测到二进制或控制字符，请使用 UTF-8 纯文本。")
        source_id = len(sources)
        sources.append({"file": label, "sha256": hashlib.sha256(raw).hexdigest()})
        try:
            for location, chunk, offset in _passages(text, suffix):
                counts = Counter(_terms(chunk))
                if not counts:
                    continue
                entries += len(counts)
                if entries > 450000 or len(passages) >= _PASSAGES:
                    raise ValueError("索引过大，请分批检索。每批最多 10000 段、450000 个段落词频项。")
                passages.append({"source": source_id, "location": location, "offset": offset,
                                 "text": chunk, "terms": dict(counts)})
        except (json.JSONDecodeError, RecursionError) as exc:
            raise ValueError("无法读取 JSON，文件格式或嵌套深度不受支持。") from exc
    return {"format": _INDEX_FORMAT, "sources": sources, "passages": passages}


def _load_index(path):
    raw = _read_local(path, _INDEX_BYTES)
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        if data["format"] != _INDEX_FORMAT:
            raise ValueError
        sources, passages = data["sources"], data["passages"]
        if not isinstance(sources, list) or not 1 <= len(sources) <= 64:
            raise ValueError
        if not isinstance(passages, list) or len(passages) > _PASSAGES:
            raise ValueError
        for source in sources:
            if (set(source) != {"file", "sha256"} or not _valid_name(source["file"])
                    or not re.fullmatch(r"[a-f0-9]{64}", source["sha256"])):
                raise ValueError
        for row in passages:
            if (type(row["source"]) is not int or not 0 <= row["source"] < len(sources)
                    or type(row["offset"]) is not int or not 0 <= row["offset"] <= _INPUT_BYTES
                    or not isinstance(row["location"], str) or len(row["location"]) > 530
                    or re.search(_CONTROL, row["location"]) or re.search(r"[\r\n\t]", row["location"])
                    or not isinstance(row["text"], str) or len(row["text"]) > _CHUNK
                    or re.search(_CONTROL, row["text"]) or not isinstance(row["terms"], dict)
                    or not row["terms"] or any(type(n) is not int or not 1 <= n <= 20000
                                              for n in row["terms"].values())):
                raise ValueError
        return data
    except (TypeError, AttributeError, ValueError, KeyError, RecursionError) as exc:
        raise ValueError("索引无效，请用 search.index 重新生成。") from exc


def _excerpt(text, phrase, matched, size=280):
    text = " ".join(text.split())
    if len(text) <= size:
        return text
    folded = _fold(text)
    pos = folded.find(phrase)
    if pos < 0:
        pos = min((n for term in matched if (n := folded.find(term)) >= 0), default=0)
    start = max(0, min(len(text) - size, pos - 65))
    return ("…" if start else "") + text[start:start + size] + ("…" if start + size < len(text) else "")


def _local(data, query, limit):
    terms = set(_terms(query, query=True))
    if not terms:
        raise ValueError("本地检索词须包含文字或数字。")
    phrase = _fold(" ".join(query.split()))
    passages = data["passages"]
    total = len(passages)
    frequencies, candidates = Counter(), []
    lengths = [sum(row["terms"].values()) for row in passages]
    avg_len = sum(lengths) / max(total, 1)
    sources = [{**s, "count": 0, "status": "empty"} for s in data["sources"]]
    for i, row in enumerate(passages):
        matched = terms.intersection(row["terms"])
        if matched:
            frequencies.update(matched)
            candidates.append((i, sorted(matched)))
            source = sources[row["source"]]
            source.update(status="ok", count=source["count"] + 1)
    # BM25 with positive IDF, k1=1.2, b=.75, coverage and contiguous phrase bonuses.
    idf = {term: math.log1p((total - df + 0.5) / (df + 0.5)) for term, df in frequencies.items()}
    ranked = []
    for i, matched in candidates:
        row = passages[i]
        normalizer = 1.2 * (0.25 + 0.75 * lengths[i] / avg_len)
        score = 0.0
        for term in matched:
            tf = row["terms"][term]
            score += idf[term] * tf * 2.2 / (tf + normalizer)
        score *= 0.5 + 0.5 * len(matched) / len(terms)
        if len(terms) > 1 and phrase in _fold(" ".join(row["text"].split())):
            score *= 1.6
        ranked.append((score, i, matched))
    rows = []
    stamp = _now()
    # Keep the first matching passages on ties. Public queries return at most 30.
    for score, i, matched in nlargest(limit, ranked, key=lambda x: x[0]):
        row = passages[i]
        src = sources[row["source"]]
        citation = src["file"] + "#" + row["location"]
        rows.append({"source": src["file"], "sha256": src["sha256"], "citation": citation,
                     "offset": row["offset"], "score": round(score, 8), "matched": matched,
                     "snippet": _excerpt(row["text"], phrase, matched), "retrieved_at": stamp})
    return sources, rows


def _parameters(op, params):
    spec = SPECS[op]
    if spec.get("network") and params.get("network") is not True:
        raise PermissionError("联网检索需要显式设置 network=true。")
    fields = spec["inputs"]
    if set(params) - fields.keys() or not set(spec["required"]) <= params.keys():
        raise ValueError("缺少必要参数或提供了不支持的参数。")
    p = {k: field["default"] for k, field in fields.items() if "default" in field}
    p.update(params)
    for key, value in p.items():
        field = fields[key]
        if field["type"] == "integer":
            if type(value) is not int or not field["minimum"] <= value <= field["maximum"]:
                raise ValueError(f"非法数值参数 {key}")
        if field["type"] == "string":
            if (not isinstance(value, str) or len(value) > field.get("maxLength", 4096)
                    or re.search(_CONTROL, value) or ("enum" in field and value not in field["enum"])):
                raise ValueError(f"非法字符串参数 {key}")
        if field["type"] == "array":
            if not isinstance(value, list) or not field["minItems"] <= len(value) <= field["maxItems"]:
                raise ValueError(f"非法数组参数 {key}")
            if any(not isinstance(v, str) or not v or v not in field["items"].get("enum", [v]) for v in value):
                raise ValueError(f"不支持的来源或文件参数 {key}")
            p[key] = list(dict.fromkeys(value))
    if "query" in p:
        p["query"] = p["query"].strip()
        if not p["query"] and op != "search.news":
            raise ValueError("检索词不能为空。")
        if spec.get("network") and re.search(_SECRET, p["query"]):
            raise ValueError("检索词可能包含凭据，请先移除私密信息。")
    if op == "search.local" and ("index" in p) == ("files" in p):
        raise ValueError("请填写 index 或 files，二选一。")
    if op == "search.github" and p["kind"] != "repositories" and p["sort"] == "stars":
        raise ValueError("按星标排序仅适用于仓库。")
    return p


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS:
        raise ValueError("不支持的检索操作。")
    p = _parameters(op, p)
    if op == "search.index":
        data = _build(p["files"], ctx)
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(raw) > _INDEX_BYTES:
            raise ValueError("索引超过 16 MiB，请分批建立。")
        path = ctx.out("search-index.json")
        path.write_bytes(raw)
        return {"index": str(path), "documents": len(data["sources"]),
                "passages": len(data["passages"]), "sources": data["sources"]}
    if op == "search.local":
        data = _load_index(ctx.file(p["index"])) if "index" in p else _build(p["files"], ctx)
        sources, results = _local(data, p["query"], p["limit"])
    else:
        sources, results = _online(op, p)
    for rank, row in enumerate(results, 1):
        row["rank"] = rank
    status = "ok" if results else "empty"
    if any(s["status"] in ("error", "partial") for s in sources):
        status = "error" if all(s["status"] == "error" for s in sources) else "partial"
    report = {"operation": op, "query": p["query"], "status": status, "retrieved_at": _now(),
              "sources": sources, "count": len(results), "results": results}
    path = ctx.out("citations.json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return {**report, "report": str(path)}
