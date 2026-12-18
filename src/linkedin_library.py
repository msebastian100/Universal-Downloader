#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Eigene LinkedIn-Learning-Kurse über die gespeicherte Anmeldung."""

import html as html_lib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse

import requests


HOST = "https://www.linkedin.com"
API = f"{HOST}/learning-api/detailedCourses"
_RESERVED = {
    "me", "search", "topics", "browse", "login", "settings", "feed", "jobs",
    "signup", "checkpoint", "paths", "collections", "roles", "certificates",
    "instructors", "admin", "help", "subscription", "redeem", "start",
}
_LIBRARY_PAGES = (
    "/learning/me/my-library/in-progress",
    "/learning/me/my-library/saved",
    "/learning/me/my-library/completed",
    "/learning/me/my-library/assigned",
)
_COURSE_QUERY = "courses.7cd8dafe4728f0b6e7d53bf1990affce"


class LinkedInLibraryError(Exception):
    """Anmeldung fehlt oder die Folge hat keine speicherbare Videodatei."""


def prepare_url(url: str) -> Tuple[str, str]:
    """Übersicht, Kurs oder Folge. Rückgabe: („library“|„course“|„download“|„other“, url)."""
    raw = (url or "").strip()
    parsed = urlparse(raw)
    if "linkedin.com" not in (parsed.netloc or "").lower():
        return "other", raw
    parts = [part for part in (parsed.path or "").split("/") if part]
    if "learning" not in parts:
        return "library", raw
    rest = parts[parts.index("learning") + 1:]
    if not rest or rest[0] in _RESERVED:
        return "library", raw
    course = f"{HOST}/learning/{rest[0]}"
    if len(rest) == 1:
        return "course", course
    return "download", f"{course}/{rest[1]}"


def list_courses(cookies_text: str) -> List[Dict]:
    """Begonnene, gespeicherte und abgeschlossene Kurse dieses Kontos."""
    def fetch(path: str) -> str:
        try:
            return _get_html(_session(cookies_text), HOST + path)
        except LinkedInLibraryError:
            return ""

    courses: List[Dict] = []
    seen = set()
    with ThreadPoolExecutor(max_workers=len(_LIBRARY_PAGES)) as pool:
        pages = list(pool.map(fetch, _LIBRARY_PAGES))
    for page in pages:
        for course in _courses_from_codes(page) + _courses_from_html(page):
            if course["url"] in seen:
                continue
            seen.add(course["url"])
            courses.append(course)
    if courses:
        return courses
    for course in _courses_from_history(_session(cookies_text)):
        if course["url"] in seen:
            continue
        seen.add(course["url"])
        courses.append(course)
    return courses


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
    """Kurse aus dem Abo, per Name oder Oberbegriff. Eigene Kurse stehen vorn."""
    words = [word for word in (query or "").casefold().split() if len(word) > 1]
    found: List[Dict] = []
    seen = set()

    def add(course: Dict) -> None:
        slug = course.get("slug") or ""
        if not slug or slug in seen or len(found) >= limit:
            return
        seen.add(slug)
        found.append(course)

    if words:
        try:
            for course in list_courses(cookies_text):
                title = course.get("title") or ""
                if _title_matches(title, words):
                    add({
                        "title": title,
                        "slug": course.get("slug"),
                        "url": course.get("url"),
                        "image": course.get("image") or "",
                        "publisher": "LinkedIn Learning",
                    })
        except Exception:
            pass
    session = _session(cookies_text)
    url = (
        f"{HOST}/learning-api/searchV2?q=keywords&keywords={quote(query or '')}"
        "&start=0&count=20"
    )
    try:
        response = session.get(url, timeout=25, allow_redirects=False)
        payload = response.json() if response.status_code == 200 else {}
    except (requests.RequestException, ValueError):
        payload = {}
    for item in (payload or {}).get("elements") or []:
        if str(item.get("entityType") or "").upper() != "COURSE" or item.get("inactive"):
            continue
        slug = _plain(item.get("slug"))
        title = _headline(item)
        if not slug or not title:
            continue
        add({
            "title": title,
            "slug": slug,
            "url": f"{HOST}/learning/{slug}",
            "image": _image_from_thumbnails(item.get("thumbnails")),
            "publisher": "LinkedIn Learning",
        })
    return found


def list_lectures(cookies_text: str, course: Dict) -> Tuple[List[Dict], int]:
    """Videofolgen eines Kurses. Andere Einträge zählen als ausgelassen."""
    session = _session(cookies_text)
    slug = course.get("slug") or _course_slug(course.get("url") or "")
    lectures, skipped = _lectures_from_graphql(_course_graphql(session, slug), slug)
    if lectures:
        return lectures, skipped
    page = _get_html(session, f"{HOST}/learning/{slug}")
    lectures, skipped = _lectures_from_html(page, slug)
    if lectures:
        return lectures, skipped
    payload = _get_json(session, API, {"courseSlug": slug, "fields": "chapters,title", "q": "slugs"})
    element = _first_element(payload) or {}
    for chapter in element.get("chapters") or []:
        chapter_title = _plain(chapter.get("title"))
        for video in chapter.get("videos") or []:
            video_slug = (video.get("slug") or "").strip()
            if not video_slug:
                skipped += 1
                continue
            lectures.append({
                "title": _plain(video.get("title")) or video_slug.replace("-", " "),
                "chapter": chapter_title,
                "url": f"{HOST}/learning/{slug}/{video_slug}",
            })
    if not lectures:
        raise LinkedInLibraryError("Dieser Kurs ist auf diesem Konto nicht freigeschaltet.")
    return lectures, skipped


def resolve_lesson_file(cookies_text: str, page_url: str, quality: str = "best") -> Dict:
    """Die MP4 einer Folge. Player-only-Folgen werden nicht umgangen."""
    session = _session(cookies_text)
    course_slug, video_slug = _lesson_slugs(page_url)
    if not course_slug or not video_slug:
        raise LinkedInLibraryError("Das ist keine LinkedIn-Learning-Folge.")
    last_title = video_slug.replace("-", " ")
    for height in _heights_for(quality):
        payload = _get_json(session, API, {
            "courseSlug": course_slug,
            "videoSlug": video_slug,
            "fields": "selectedVideo",
            "q": "slugs",
            "resolution": f"_{height}",
        })
        video = (_first_element(payload) or {}).get("selectedVideo") or {}
        last_title = _plain(video.get("title")) or last_title
        progressive = _plain((video.get("url") or {}).get("progressiveUrl"))
        if progressive.startswith("http") and "widevine" not in progressive.lower() and "/license" not in progressive.lower():
            return {
                "title": last_title,
                "url": progressive,
                "referer": f"{HOST}/",
                "ext": "mp4",
                "height": height,
            }
    raise LinkedInLibraryError(
        f"„{last_title}“ hat keine speicherbare Videodatei und bleibt im LinkedIn-Player."
    )


def _session(cookies_text: str) -> requests.Session:
    pairs = _cookie_pairs(cookies_text)
    if not any(name == "li_at" and value for _domain, name, value in pairs):
        raise LinkedInLibraryError(
            "In den Cookies fehlt die LinkedIn-Anmeldung. "
            "Auf www.linkedin.com/learning einloggen und die Cookies dieser Seite exportieren."
        )
    csrf = ""
    for _domain, name, value in pairs:
        if name == "JSESSIONID" and value:
            csrf = value.strip().strip('"')
            break
    session = requests.Session()
    session.headers.update({
        "Accept": "application/vnd.linkedin.normalized+json+2.1, application/json, text/html",
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        ),
        "Referer": f"{HOST}/learning/",
        "x-restli-protocol-version": "2.0.0",
    })
    if csrf:
        session.headers["Csrf-Token"] = csrf
    for domain, name, value in pairs:
        session.cookies.set(name, value, domain=domain, path="/")
    return session


def _get_html(session: requests.Session, url: str) -> str:
    try:
        response = session.get(url, timeout=45, allow_redirects=True)
    except requests.RequestException as exc:
        raise LinkedInLibraryError(f"LinkedIn Learning ist nicht erreichbar: {exc}") from exc
    _raise_for_auth(response)
    if response.status_code >= 400:
        raise LinkedInLibraryError(f"LinkedIn hat die Seite abgelehnt ({response.status_code}).")
    raw = response.content or b""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return response.text or ""


def _get_json(session: requests.Session, url: str, params: Dict) -> Optional[Dict]:
    try:
        response = session.get(url, params=params, timeout=45, allow_redirects=True)
    except requests.RequestException as exc:
        raise LinkedInLibraryError(f"LinkedIn Learning ist nicht erreichbar: {exc}") from exc
    _raise_for_auth(response)
    if response.status_code == 404:
        return None
    if response.status_code >= 400:
        raise LinkedInLibraryError(f"LinkedIn hat die Folge abgelehnt ({response.status_code}).")
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _raise_for_auth(response: requests.Response) -> None:
    final = (response.url or "").lower()
    if response.status_code in (401, 403) or "/login" in final or "/checkpoint/" in final:
        raise LinkedInLibraryError(
            "Die LinkedIn-Anmeldung gilt nicht mehr. "
            "Cookies auf www.linkedin.com/learning neu exportieren."
        )


def _courses_from_history(session: requests.Session) -> List[Dict]:
    found = []
    for query in ("inProgress", "history", "purchased", "bookmarked"):
        start = 0
        for _page in range(5):
            payload = _try_json(session, f"{HOST}/learning-api/me", {
                "q": query, "start": start, "count": 20,
            })
            batch = _courses_from_payload(payload)
            if not batch:
                break
            found.extend(batch)
            total = ((payload or {}).get("paging") or {}).get("total") or 0
            start += 20
            if start >= total:
                break
    return found


def _try_json(session: requests.Session, url: str, params: Dict) -> Optional[Dict]:
    try:
        response = session.get(url, params=params, timeout=45, allow_redirects=False)
    except requests.RequestException:
        return None
    if response.status_code != 200:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _code_payloads(page: str):
    for match in re.finditer(r"<code\b[^>]*>(.*?)</code>", page or "", re.I | re.S):
        raw = html_lib.unescape(match.group(1)).strip()
        if not raw.startswith("{"):
            continue
        try:
            payload = json.loads(raw)
        except ValueError:
            continue
        if isinstance(payload, dict):
            yield payload


def _image_from_thumbnails(thumbs) -> str:
    """Kursbild in einer Größe, die die Suche direkt anzeigen kann."""
    if isinstance(thumbs, dict):
        thumbs = [thumbs]
    best = ""
    best_width = 10 ** 9
    for thumb in thumbs or []:
        if not isinstance(thumb, dict):
            continue
        vector = (
            (thumb.get("sourceUnion") or {}).get("vectorImage")
            or (thumb.get("sourceV2Union") or {}).get("vectorImage")
            or ((thumb.get("source") or {}).get("com.linkedin.common.VectorImage") if isinstance(thumb.get("source"), dict) else None)
            or {}
        )
        root = vector.get("rootUrl") or ""
        if not str(root).startswith("http"):
            continue
        for art in vector.get("artifacts") or []:
            if not isinstance(art, dict):
                continue
            try:
                width = int(art.get("width") or 0)
            except (TypeError, ValueError):
                width = 0
            segment = art.get("fileIdentifyingUrlPathSegment") or ""
            if not segment or not (200 <= width <= 800):
                continue
            if abs(width - 432) < abs(best_width - 432):
                best = str(root) + str(segment)
                best_width = width
    return best


def _courses_from_codes(page: str) -> List[Dict]:
    courses = []
    seen = set()
    for payload in _code_payloads(page):
        for item in payload.get("included") or []:
            if not isinstance(item, dict) or str(item.get("entityType") or "").upper() != "COURSE":
                continue
            slug = _plain(item.get("slug"))
            if not slug or slug in _RESERVED or slug in seen:
                continue
            seen.add(slug)
            courses.append({
                "id": slug,
                "slug": slug,
                "title": _headline(item) or slug.replace("-", " "),
                "url": f"{HOST}/learning/{slug}",
                "image": _image_from_thumbnails(item.get("thumbnails")),
            })
    return courses


def _course_graphql(session: requests.Session, slug: str) -> Optional[Dict]:
    url = (
        f"{HOST}/learning-api/graphql?includeWebMetadata=true"
        f"&variables=(slug:{slug})"
        f"&queryId={_COURSE_QUERY}"
    )
    try:
        response = session.get(url, timeout=30, allow_redirects=False)
    except requests.RequestException:
        return None
    if response.status_code != 200:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _lectures_from_graphql(payload: Optional[Dict], slug: str) -> Tuple[List[Dict], int]:
    elements = (((payload or {}).get("data") or {}).get("coursesBySlug") or {}).get("elements") or []
    if not elements or not isinstance(elements[0], dict):
        return [], 0
    lectures = []
    skipped = 0
    seen = set()
    for entry in elements[0].get("contentsDerived") or []:
        section = (entry or {}).get("section") or {}
        chapter = section.get("title") if isinstance(section.get("title"), str) else ""
        for item in section.get("items") or []:
            content = (item or {}).get("contentV2") or {}
            video = content.get("video") if isinstance(content.get("video"), dict) else None
            video_slug = _plain((video or {}).get("slug"))
            if not video_slug:
                if any(content.get(key) for key in ("assessment", "assessmentV2", "article")):
                    skipped += 1
                continue
            if video_slug in seen:
                continue
            seen.add(video_slug)
            title = video.get("title") if isinstance(video.get("title"), str) else ""
            lectures.append({
                "title": title or video_slug.replace("-", " "),
                "chapter": chapter,
                "url": f"{HOST}/learning/{slug}/{video_slug}",
            })
    return lectures, skipped


def _lectures_from_html(page: str, slug: str) -> Tuple[List[Dict], int]:
    lectures = []
    skipped = 0
    seen = set()
    for payload in _code_payloads(page):
        included = payload.get("included") or []
        videos = {}
        sections = {}
        order = []
        for item in included:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("$type") or "")
            if kind.endswith("content.Video") or item.get("entityType") == "VIDEO":
                urn = item.get("entityUrn") or item.get("cachingKey")
                title = item.get("title") if isinstance(item.get("title"), str) else ""
                video_slug = _plain(item.get("slug"))
                if urn and video_slug and title:
                    videos[urn] = {"title": title, "slug": video_slug}
            elif kind.endswith("toc.Section"):
                for key in (item.get("cachingKey"), item.get("entityUrn")):
                    if key:
                        sections[key] = item
            elif kind.endswith("content.Course"):
                for entry in item.get("contentsDerived") or []:
                    section_urn = entry.get("*section") if isinstance(entry, dict) else ""
                    if section_urn:
                        order.append(section_urn)
        if not videos:
            continue
        ordered_sections = [sections[urn] for urn in order if urn in sections]
        if not ordered_sections:
            ordered_sections = list(sections.values())
        if ordered_sections:
            for section in ordered_sections:
                chapter = section.get("title") if isinstance(section.get("title"), str) else ""
                for entry in section.get("items") or []:
                    content = (entry or {}).get("contentV2") or {}
                    video = videos.get(content.get("*video"))
                    if not video:
                        if content.get("assessment") or content.get("*assessment") or content.get("article"):
                            skipped += 1
                        continue
                    if video["slug"] in seen:
                        continue
                    seen.add(video["slug"])
                    lectures.append({
                        "title": video["title"],
                        "chapter": chapter,
                        "url": f"{HOST}/learning/{slug}/{video['slug']}",
                    })
        else:
            for video in videos.values():
                if video["slug"] in seen:
                    continue
                seen.add(video["slug"])
                lectures.append({
                    "title": video["title"],
                    "chapter": "",
                    "url": f"{HOST}/learning/{slug}/{video['slug']}",
                })
        if lectures:
            return lectures, skipped
    return lectures, skipped


def _headline(item: Dict) -> str:
    headline = item.get("headline")
    if isinstance(headline, str):
        return _text(headline)
    if isinstance(headline, dict):
        if isinstance(headline.get("text"), str):
            return _text(headline["text"])
        title = headline.get("title")
        if isinstance(title, dict) and isinstance(title.get("text"), str):
            return _text(title["text"])
        if isinstance(title, str):
            return _text(title)
    return _plain(item.get("title") or item.get("name"))


def _courses_from_payload(payload: Optional[Dict]) -> List[Dict]:
    courses = []
    seen = set()
    for item in (payload or {}).get("elements") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("contentType") or item.get("entityType") or item.get("type") or "").upper()
        source = item
        if kind and "COURSE" not in kind:
            source = item.get("course") or item.get("parentCourse") or {}
            if not isinstance(source, dict):
                continue
        slug = _plain(source.get("slug") or source.get("courseSlug"))
        if not slug or slug in _RESERVED or "/" in slug or slug in seen:
            continue
        seen.add(slug)
        title = _headline(source) or slug.replace("-", " ")
        courses.append({
            "id": slug,
            "slug": slug,
            "title": title,
            "url": f"{HOST}/learning/{slug}",
        })
    return courses


def _courses_from_html(page: str) -> List[Dict]:
    courses = []
    seen = set()
    for match in re.finditer(r"<a\b([^>]*)>(.*?)</a>", page or "", re.I | re.S):
        href = _attr(match.group(1), "href")
        slug = _course_slug(href)
        if not slug or slug in _RESERVED:
            continue
        url = f"{HOST}/learning/{slug}"
        heading = re.search(r"<h[1-6]\b[^>]*>(.*?)</h[1-6]>", match.group(2) or "", re.I | re.S)
        title = _text(heading.group(1)) if heading else ""
        if not title:
            title = _attr(match.group(1), "aria-label") or _text(match.group(2))
        if url in seen:
            current = next(item for item in courses if item["url"] == url)
            fallback = slug.replace("-", " ")
            if title and current["title"] == fallback:
                current["title"] = title
            continue
        seen.add(url)
        courses.append({
            "id": slug,
            "slug": slug,
            "title": title or slug.replace("-", " "),
            "url": url,
        })
    return courses


def _first_element(payload: Optional[Dict]) -> Optional[Dict]:
    elements = (payload or {}).get("elements") or []
    if elements and isinstance(elements[0], dict):
        return elements[0]
    return None


def _lesson_slugs(url: str) -> Tuple[str, str]:
    action, normalized = prepare_url(url)
    if action != "download":
        return "", ""
    parts = [part for part in urlparse(normalized).path.split("/") if part]
    rest = parts[parts.index("learning") + 1:]
    return (rest[0], rest[1]) if len(rest) >= 2 else ("", "")


def _course_slug(href: str) -> str:
    absolute = href if href.startswith("http") else f"{HOST}{href if href.startswith('/') else '/' + href}"
    parsed = urlparse(absolute.split("?")[0].split("#")[0])
    if "linkedin.com" not in (parsed.netloc or "").lower() and href.startswith("/"):
        parsed = urlparse(HOST + href.split("?")[0])
    parts = [part for part in (parsed.path or "").split("/") if part]
    if "learning" not in parts:
        return ""
    rest = parts[parts.index("learning") + 1:]
    if len(rest) != 1:
        return ""
    slug = rest[0].strip().lower()
    if not re.fullmatch(r"[a-z0-9-]{3,}", slug):
        return ""
    return slug


def _heights_for(quality: str) -> Tuple[int, ...]:
    name = (quality or "best").lower()
    if name in ("niedrigste", "worst", "360p"):
        return (360, 540, 720)
    if name in ("480p", "540p"):
        return (540, 360, 720)
    return (720, 540, 360)


def _plain(value) -> str:
    if isinstance(value, dict):
        value = value.get("text") or value.get("value") or ""
    return _text(str(value or ""))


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
        if name and value and "linkedin.com" in domain.lower():
            pairs.append((domain, name, value.strip().strip('"')))
    return pairs
