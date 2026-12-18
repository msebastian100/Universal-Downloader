#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gekaufte heise-academy-Kurse über die gespeicherte Anmeldung."""

import html as html_lib
import re
from typing import Dict, List, Tuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlsplit, urlunsplit

import requests


HOST = "https://app.heise-academy.de"


class HeiseLibraryError(Exception):
    """Anmeldung fehlt oder die Kursseite lässt sich nicht lesen."""


def prepare_url(url: str) -> Tuple[str, str]:
    """Übersicht oder Kursseite. Rückgabe: („library“|„download“|„other“, url)."""
    raw = (url or "").strip()
    parsed = urlparse(raw)
    if "heise-academy.de" not in (parsed.netloc or "").lower():
        return "other", raw
    parts = [part for part in (parsed.path or "").split("/") if part]
    if not parts or parts[0] in ("login", "meine-kurse"):
        return "library", raw
    if parts[0] == "videokurse" and len(parts) == 1:
        return "library", raw
    if parts[0] == "videokurse" and len(parts) >= 2:
        return "download", raw if raw.startswith("http") else urljoin(HOST, parsed.path)
    return "other", raw


def list_courses(cookies_text: str) -> List[Dict]:
    """Gekaufte Kurse aus „Meine Kurse“."""
    session = _session(cookies_text)
    page = _get_html(session, f"{HOST}/meine-kurse")
    courses = _courses_from_html(page)
    if courses:
        return courses
    page = _get_html(session, f"{HOST}/videokurse")
    return _courses_from_html(page)


def _title_matches(title: str, words: List[str]) -> bool:
    hay = (title or "").casefold()
    tokens = [piece.strip(".,:;!?()[]\"'") for piece in hay.replace("-", " ").split()]
    for word in words:
        if len(word) <= 3:
            if word not in tokens:
                return False
        elif word not in hay:
            return False
    return bool(words)


def search_courses(cookies_text: str, query: str, limit: int = 12) -> List[Dict]:
    """Gekaufte Kurse, deren Name die Suchwörter enthält."""
    words = [word for word in (query or "").casefold().split() if len(word) > 1]
    if not words:
        return []
    found = []
    for course in list_courses(cookies_text):
        title = course.get("title") or ""
        if not _title_matches(title, words):
            continue
        found.append({
            "title": title,
            "slug": course.get("slug"),
            "url": course.get("url"),
            "image": course.get("image") or "",
            "publisher": "Heise Academy",
        })
        if len(found) >= limit:
            break
    return found


def list_lectures(cookies_text: str, course: Dict) -> Tuple[List[Dict], int]:
    """Videofolgen eines Kurses. Texte und Quizze zählen als übersprungen."""
    session = _session(cookies_text)
    start = course.get("url") or ""
    slug = course.get("slug") or ""
    seen_pages = set()
    queue = [start]
    lectures: List[Dict] = []
    seen_src = set()
    skipped = 0
    while queue and len(seen_pages) < 40:
        page_url = queue.pop(0)
        if not page_url or page_url in seen_pages:
            continue
        seen_pages.add(page_url)
        try:
            body = _get_html(session, page_url)
        except HeiseLibraryError:
            continue
        found, page_skipped = _videos_from_html(body, page_url)
        skipped += page_skipped
        for item in found:
            if item["src"] in seen_src:
                continue
            seen_src.add(item["src"])
            lectures.append(item)
        for link in _lesson_links(body, page_url, slug):
            if link not in seen_pages:
                queue.append(link)
    return lectures, skipped


def resolve_lesson_file(cookies_text: str, page_url: str) -> Dict:
    """Die Videodatei einer Folgeseite. Geschützte Adressen werden nicht geladen."""
    session = _session(cookies_text)
    base, _, fragment = (page_url or "").partition("#")
    index = 0
    if fragment.startswith("heise-video-"):
        try:
            index = int(fragment.rsplit("-", 1)[-1])
        except ValueError:
            index = 0
    videos, _skipped = _videos_from_html(_get_html(session, base), base)
    if not videos:
        raise HeiseLibraryError("Auf dieser Seite ist keine Videodatei.")
    token = fragment[6:] if fragment.startswith("heise-") else ""
    chosen = next((item for item in videos if token and item.get("section") == token), None)
    if chosen is None and token.startswith("video-"):
        try:
            index = int(token.split("-", 1)[-1])
        except ValueError:
            index = 0
    if chosen is None:
        chosen = videos[min(index, len(videos) - 1)]
    src = chosen["src"]
    lowered = src.lower()
    if "widevine" in lowered or "/license" in lowered:
        raise HeiseLibraryError("Diese Folge ist geschützt und kann nicht gespeichert werden.")
    return {
        "title": chosen["title"],
        "url": src,
        "referer": f"{HOST}/",
        "ext": _ext_of(src),
    }


def _session(cookies_text: str) -> requests.Session:
    pairs = _cookie_pairs(cookies_text)
    if not any(name == "_lms_session" and value for _domain, name, value in pairs):
        raise HeiseLibraryError(
            "In den Cookies fehlt die Anmeldung (_lms_session). "
            "Auf app.heise-academy.de einloggen und die Cookies nur von dieser Seite exportieren."
        )
    session = requests.Session()
    session.headers.update({
        "Accept": "text/html,application/xhtml+xml",
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        ),
        "Referer": f"{HOST}/",
    })
    for domain, name, value in pairs:
        session.cookies.set(name, value, domain=domain, path="/")
    return session


def _get_html(session: requests.Session, url: str) -> str:
    try:
        response = session.get(url, timeout=45, allow_redirects=True)
    except requests.RequestException as exc:
        raise HeiseLibraryError(f"heise academy ist nicht erreichbar: {exc}") from exc
    final = (response.url or "").lower()
    if response.status_code in (401, 403) or "openid_connect" in final or final.rstrip("/").endswith("/login"):
        raise HeiseLibraryError(
            "Die heise-academy-Anmeldung gilt nicht mehr. "
            "Cookies auf app.heise-academy.de neu exportieren."
        )
    if response.status_code >= 400:
        raise HeiseLibraryError(f"heise academy hat die Seite abgelehnt ({response.status_code}).")
    return response.text or ""


def _cover_from_chunk(chunk: str) -> str:
    text = (chunk or "").replace("&#39;", "'").replace("&amp;", "&").replace("&quot;", '"')
    match = re.search(r"https://heise\.cloudimg\.io/[^\"'\s)]+", text)
    if not match:
        return ""
    parts = urlsplit(match.group(0))
    query = [(key, value) for key, value in parse_qsl(parts.query) if key not in ("force_format", "h", "w")]
    query.append(("force_format", "jpeg"))
    query.append(("h", "270"))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def _course_covers(page: str) -> Dict[str, str]:
    covers = {}
    for frame in re.finditer(r'<turbo-frame id="course_.*?</turbo-frame>', page or "", re.I | re.S):
        chunk = frame.group(0)
        href = re.search(r"""href=["']([^"']*?/videokurse/[^"']+)""", chunk, re.I)
        if not href:
            continue
        parts = [part for part in urlparse(_absolute(href.group(1))).path.split("/") if part]
        if len(parts) < 2 or parts[0] != "videokurse":
            continue
        cover = _cover_from_chunk(chunk)
        if cover:
            covers[parts[1]] = cover
    return covers


def _courses_from_html(page: str) -> List[Dict]:
    courses = []
    seen = set()
    covers = _course_covers(page)
    for match in re.finditer(r"<a\b([^>]*)>(.*?)</a>", page or "", re.I | re.S):
        href = _attr(match.group(1), "href")
        if "/videokurse/" not in href:
            continue
        absolute = _absolute(href)
        parts = [part for part in urlparse(absolute).path.split("/") if part]
        if len(parts) < 2 or parts[0] != "videokurse":
            continue
        slug = parts[1]
        url = f"{HOST}/videokurse/{slug}/run"
        heading = re.search(r"<h[1-6]\b[^>]*>(.*?)</h[1-6]>", match.group(2) or "", re.I | re.S)
        title = _text(heading.group(1)) if heading else ""
        if not title:
            title = _attr(match.group(1), "title") or _attr(match.group(1), "aria-label") or _text(match.group(2))
        fallback = slug.replace("-", " ")
        if url in seen:
            current = next(item for item in courses if item["url"] == url)
            if title and current["title"] == fallback:
                current["title"] = title
            continue
        if (title or "").lower() in ("run", "videokurse"):
            continue
        seen.add(url)
        courses.append({
            "id": slug,
            "slug": slug,
            "title": title or fallback,
            "url": url,
            "image": covers.get(slug) or "",
        })
    return courses


def _videos_from_html(page: str, page_url: str) -> Tuple[List[Dict], int]:
    lectures = []
    skipped = 0
    chapter = ""
    index = 0
    base = (page_url or "").split("#", 1)[0]
    pattern = re.compile(
        r"<h[2-4]\b[^>]*>(.*?)</h[2-4]>"
        r"|<a\b([^>]*)>(.*?)</a>"
        r"|<[^>]*\bdata-components--video-src-value=\"[^\"]+\"[^>]*>",
        re.I | re.S,
    )
    for match in pattern.finditer(page or ""):
        chunk = match.group(0)
        if chunk.lower().startswith("<h"):
            inner_heading = re.search(r"<h4\b[^>]*>(.*?)</h4>", chunk, re.I | re.S)
            chapter = _text((inner_heading.group(1) if inner_heading else match.group(1)) or "")
            continue
        if chunk.lower().startswith("<a"):
            attrs = match.group(2) or ""
            inner = match.group(3) or ""
            if "data-url" not in attrs and "js-do-start-content" not in attrs:
                continue
            kind = (_attr(attrs, "data-type") or "video").lower()
            src = _media_url(_attr(attrs, "data-url"), "")
            if not src or kind not in ("video", "vimeo"):
                skipped += 1
                continue
            title_match = re.search(r"""class="[^"]*\btitle\b[^"]*"[^>]*>\s*([^<]+)""", inner, re.I)
            title = _text(title_match.group(1)) if title_match else ""
            section = _attr(attrs, "data-section") or f"video-{index}"
        else:
            src = _media_url(
                _attr(chunk, "data-components--video-src-value"),
                (_attr(chunk, "data-components--video-provider-value") or "").lower(),
            )
            if not src:
                skipped += 1
                continue
            title = _attr(chunk, "data-components--video-title-value")
            section = f"video-{index}"
        lowered = src.lower()
        if "widevine" in lowered or "/license" in lowered:
            skipped += 1
            continue
        lectures.append({
            "title": title or f"Folge {index + 1}",
            "chapter": chapter,
            "section": section,
            "url": f"{base}#heise-{section}",
            "src": src,
        })
        index += 1
    return lectures, skipped


def _lesson_links(page: str, page_url: str, slug: str) -> List[str]:
    if not slug:
        return []
    prefix = f"/videokurse/{slug}/"
    found = []
    seen = set()
    current = urlparse(page_url).path.rstrip("/")
    for match in re.finditer(r"""(?:href|src)=["']([^"']+)["']""", page or "", re.I):
        href = _absolute(html_lib.unescape(match.group(1)))
        path = urlparse(href).path
        if not path.startswith(prefix):
            continue
        if path.rstrip("/") == current:
            continue
        if href in seen:
            continue
        seen.add(href)
        found.append(href.split("#")[0])
    return found


def _media_url(src: str, provider: str) -> str:
    src = html_lib.unescape(src or "").strip()
    if not src:
        return ""
    if provider == "vimeo" and src.isdigit():
        return f"https://vimeo.com/{src}"
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("/"):
        return urljoin(HOST, src)
    return src


def _ext_of(src: str) -> str:
    path = urlparse(src).path.lower()
    if path.endswith(".m3u8"):
        return "m3u8"
    if path.endswith(".mp4"):
        return "mp4"
    return "mp4"


def _absolute(href: str) -> str:
    href = (href or "").strip()
    if href.startswith("http://") or href.startswith("https://"):
        return href
    if href.startswith("/"):
        return HOST + href
    return urljoin(HOST + "/", href)


def _attr(tag: str, name: str) -> str:
    match = re.search(rf"""\b{re.escape(name)}\s*=\s*["']([^"']*)["']""", tag or "", re.I)
    if not match:
        return ""
    return _text(html_lib.unescape(match.group(1)))


def _text(value: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", value or "")
    cleaned = html_lib.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _cookie_pairs(cookies_text: str) -> List[Tuple[str, str, str]]:
    pairs = []
    for raw in (cookies_text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        domain, _flag, _path, _secure, _expires, name, value = parts[:7]
        if name and value and "heise-academy.de" in domain.lower():
            pairs.append((domain, name, value))
    return pairs
