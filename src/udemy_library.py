#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gekaufte Udemy-Kurse und ihre Videofolgen über die gespeicherte Anmeldung."""

import hashlib
import json
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin

import requests


class UdemyLibraryError(Exception):
    """Anmeldung fehlt oder Udemy hat die Abfrage abgelehnt."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def prepare_url(url: str) -> Tuple[str, str]:
    """Übersichtsseite, Kurs oder Lektion erkennen.

    Rückgabe ist („library“, url), („download“, normalisierte url) oder („other“, url).
    Browser-Links wie /course/slug/learn/lecture/123 werden in die Form gebracht,
    die der Downloader als Lektion erkennt.
    """
    from urllib.parse import urlparse

    raw = (url or "").strip()
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if "udemy.com" not in host:
        return "other", raw
    parts = [part for part in (parsed.path or "").split("/") if part]
    if not parts or parts[0] == "home":
        return "library", raw
    if parts[0] == "course" and len(parts) >= 2:
        slug = parts[1]
        if "lecture" in parts:
            index = parts.index("lecture")
            if index + 1 < len(parts) and parts[index + 1].split("?")[0].isdigit():
                lecture_id = parts[index + 1].split("?")[0]
                return "download", f"https://{parsed.netloc}/{slug}/learn/v4/t/lecture/{lecture_id}"
        return "download", f"https://{parsed.netloc}/{slug}/"
    return "download", raw


def credentials(cookies_text: str) -> Dict[str, str]:
    """Liest access_token, client_id und den passenden Host aus den Cookies."""
    pairs = _cookie_pairs(cookies_text)
    token = ""
    client_id = ""
    token_domain = ""
    for domain, name, value in pairs:
        if name == "access_token" and value:
            token = value
            token_domain = domain
        elif name == "client_id" and value:
            client_id = value
    if not token:
        raise UdemyLibraryError(
            "In den Udemy-Cookies fehlt access_token. "
            "Auf udemy.com einloggen und die Cookies nur von dieser Seite neu exportieren."
        )
    return {
        "host": _host_from_domain(token_domain),
        "access_token": token,
        "client_id": client_id,
    }


_COURSE_CACHE: Dict[str, List[Dict]] = {}


def list_courses(cookies_text: str) -> List[Dict]:
    """Gekaufte Kurse, zuletzt geöffnete zuerst."""
    creds = credentials(cookies_text)
    cache_key = hashlib.sha256(creds["access_token"].encode()).hexdigest()[:16]
    cached = _COURSE_CACHE.get(cache_key)
    if cached is not None:
        return list(cached)
    session, host = _session(cookies_text)
    url = f"https://{host}/api-2.0/users/me/subscribed-courses/"
    params = {
        "page_size": "100",
        "ordering": "-last_accessed",
        "fields[course]": "id,title,url,published_title,num_published_lectures,image_240x135",
    }
    courses: List[Dict] = []
    seen = set()
    for _ in range(50):
        payload = _get_json(session, url, params=params)
        params = None
        for item in payload.get("results") or []:
            if not isinstance(item, dict):
                continue
            course_id = item.get("id")
            title = (item.get("title") or "").strip()
            if course_id in seen or not title:
                continue
            seen.add(course_id)
            slug = (item.get("published_title") or "").strip() or _slug_from_url(item.get("url") or "")
            image = item.get("image_240x135") or ""
            courses.append({
                "id": course_id,
                "title": title,
                "slug": slug or "course",
                "lecture_count": item.get("num_published_lectures"),
                "image": image if isinstance(image, str) and image.startswith("http") else "",
            })
        nxt = payload.get("next")
        if not nxt:
            break
        url = nxt if str(nxt).startswith("http") else urljoin(f"https://{host}", str(nxt))
    _COURSE_CACHE[cache_key] = courses
    return list(courses)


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
        slug = course.get("slug") or "course"
        found.append({
            "title": title,
            "slug": slug,
            "url": f"https://www.udemy.com/course/{slug}/",
            "publisher": "Udemy",
            "episode_count": course.get("lecture_count"),
            "image": course.get("image") or "",
        })
        if len(found) >= limit:
            break
    return found


def resolve_lecture_file(cookies_text: str, page_url: str, quality: str = "best") -> Dict:
    """Liefert die fertige MP4-Adresse einer gekauften Lektion.

    Geschützte Videos haben keine speicherbare Datei und lösen einen Fehler aus.
    """
    from urllib.parse import urlparse

    parsed = urlparse(page_url or "")
    parts = [part for part in (parsed.path or "").split("/") if part]
    lecture_id = ""
    if "lecture" in parts:
        index = parts.index("lecture")
        if index + 1 < len(parts) and parts[index + 1].split("?")[0].isdigit():
            lecture_id = parts[index + 1].split("?")[0]
    if parts[:1] == ["course"] and len(parts) >= 2:
        slug = parts[1]
    elif parts and parts[0] not in ("learn", "lecture"):
        slug = parts[0]
    else:
        slug = ""
    if not lecture_id or not slug:
        raise UdemyLibraryError("Das ist kein Udemy-Lektionslink.")

    session, host = _session(cookies_text)
    course_id = _course_id_for_slug(session, host, cookies_text, slug)
    payload = _get_json(
        session,
        f"https://{host}/api-2.0/users/me/subscribed-courses/{course_id}/lectures/{lecture_id}",
        params={
            "fields[lecture]": "title,asset",
            "fields[asset]": "asset_type,download_urls,stream_urls,course_is_drmed",
        },
    )
    asset = payload.get("asset") if isinstance(payload.get("asset"), dict) else {}
    if asset.get("course_is_drmed"):
        raise UdemyLibraryError("Diese Folge ist geschützt und kann nicht gespeichert werden.")
    chosen = _pick_mp4(asset, quality)
    if not chosen:
        raise UdemyLibraryError("Für diese Folge gibt es keine speicherbare Videodatei.")
    title = (payload.get("title") or "").strip() or f"Folge {lecture_id}"
    height = chosen.get("height")
    return {
        "title": title,
        "url": chosen["url"],
        "height": height,
        "lecture_id": lecture_id,
        "course_id": course_id,
    }


def list_lectures(cookies_text: str, course: Dict) -> Tuple[List[Dict], int]:
    """Videofolgen eines Kurses und die Zahl übersprungener Einträge (Text, Quiz)."""
    session, host = _session(cookies_text)
    course_id = course.get("id")
    slug = (course.get("slug") or "course").strip("/") or "course"
    url = f"https://{host}/api-2.0/courses/{course_id}/cached-subscriber-curriculum-items"
    params = {
        "fields[chapter]": "title,object_index",
        "fields[lecture]": "title,asset,object_index",
        "page_size": "200",
    }
    lectures: List[Dict] = []
    skipped = 0
    chapter = ""
    for page in range(40):
        try:
            payload = _get_json(session, url, params=params)
        except UdemyLibraryError as exc:
            if page == 0 and exc.status == 404 and "cached-subscriber-curriculum-items" in url:
                url = f"https://{host}/api-2.0/courses/{course_id}/subscriber-curriculum-items"
                continue
            raise
        params = None
        for entry in payload.get("results") or []:
            if not isinstance(entry, dict):
                continue
            kind = entry.get("_class") or ""
            if kind == "chapter":
                chapter = (entry.get("title") or "").strip()
                continue
            if kind != "lecture":
                skipped += 1
                continue
            asset = entry.get("asset") if isinstance(entry.get("asset"), dict) else {}
            asset_type = str(asset.get("asset_type") or asset.get("assetType") or "")
            if asset_type.lower() != "video":
                skipped += 1
                continue
            lecture_id = entry.get("id")
            title = (entry.get("title") or "").strip() or f"Folge {lecture_id}"
            if not lecture_id:
                skipped += 1
                continue
            drm = bool(asset.get("course_is_drmed") or entry.get("course_is_drmed"))
            lectures.append({
                "id": lecture_id,
                "title": title,
                "chapter": chapter,
                "drm": drm,
                "url": f"https://{host}/{slug}/learn/v4/t/lecture/{lecture_id}",
            })
        nxt = payload.get("next")
        if not nxt:
            break
        url = nxt if str(nxt).startswith("http") else urljoin(f"https://{host}", str(nxt))
    return lectures, skipped


def _session(cookies_text: str) -> Tuple[requests.Session, str]:
    creds = credentials(cookies_text)
    host = creds["host"]
    session = requests.Session()
    headers = {
        "Accept": "application/json, text/plain, */*",
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        ),
        "X-Requested-With": "XMLHttpRequest",
        "X-Udemy-Snail-Case": "true",
        "X-Udemy-Authorization": f"Bearer {creds['access_token']}",
        "X-Udemy-Bearer-Token": creds["access_token"],
        "Referer": f"https://{host}/",
        "Origin": f"https://{host}",
    }
    if creds.get("client_id"):
        headers["X-Udemy-Client-Id"] = creds["client_id"]
    session.headers.update(headers)
    for domain, name, value in _cookie_pairs(cookies_text):
        if "udemy.com" not in domain.lower():
            continue
        session.cookies.set(name, value, domain=domain, path="/")
    return session, host


def _get_json(session: requests.Session, url: str, params: Optional[Dict] = None) -> Dict:
    try:
        response = session.get(url, params=params, timeout=45)
    except requests.RequestException as exc:
        raise UdemyLibraryError(f"Udemy ist nicht erreichbar: {exc}") from exc
    if response.status_code in (401, 403):
        raise UdemyLibraryError(
            "Die Udemy-Anmeldung gilt nicht mehr. "
            "Cookies auf udemy.com neu exportieren und im Konto ersetzen."
        )
    if response.status_code >= 400:
        raise UdemyLibraryError(
            f"Udemy hat die Kursliste abgelehnt ({response.status_code}).",
            status=response.status_code,
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise UdemyLibraryError("Udemy hat keine Kursliste geliefert.") from exc
    if not isinstance(payload, dict):
        raise UdemyLibraryError("Udemy hat keine Kursliste geliefert.")
    return payload


def _host_from_domain(domain: str) -> str:
    host = (domain or "").strip().lower().lstrip(".")
    if host.startswith("www."):
        return host
    if host == "udemy.com" or not host:
        return "www.udemy.com"
    return host


def _course_id_for_slug(session: requests.Session, host: str, cookies_text: str, slug: str):
    for course in list_courses(cookies_text):
        if course.get("slug") == slug:
            return course.get("id")
    payload = _get_json(
        session,
        f"https://{host}/api-2.0/courses/{slug}/",
        params={"fields[course]": "id,title"},
    )
    course_id = payload.get("id")
    if not course_id:
        raise UdemyLibraryError("Der Kurs wurde auf diesem Konto nicht gefunden.")
    return course_id


def _pick_mp4(asset: Dict, quality: str) -> Optional[Dict]:
    files = []
    for key in ("download_urls", "stream_urls"):
        videos = (asset.get(key) or {}).get("Video") if isinstance(asset.get(key), dict) else None
        if not isinstance(videos, list):
            continue
        for item in videos:
            if not isinstance(item, dict):
                continue
            file_url = item.get("file") or ""
            if not str(file_url).split("?")[0].lower().endswith(".mp4"):
                continue
            try:
                height = int(item.get("label") or 0)
            except (TypeError, ValueError):
                height = 0
            files.append({"url": file_url, "height": height})
    if not files:
        return None
    files.sort(key=lambda item: item["height"])
    want = {"1080p": 1080, "720p": 720, "480p": 480, "360p": 360}.get(quality or "")
    if quality in ("niedrigste", "worst"):
        return files[0]
    if want:
        fitting = [item for item in files if item["height"] and item["height"] <= want]
        return (fitting or files)[-1]
    return files[-1]


def _slug_from_url(url: str) -> str:
    parts = [part for part in (url or "").split("/") if part and part not in ("https:", "http:")]
    if not parts:
        return ""
    if parts[-1] in ("learn", "course"):
        return parts[-2] if len(parts) > 1 else ""
    return parts[-1]


def _cookie_pairs(cookies_text: str) -> List[Tuple[str, str, str]]:
    text = (cookies_text or "").strip()
    if not text:
        return []
    if text.startswith("[") or text.startswith("{"):
        return _pairs_from_json(text)
    pairs = []
    for raw in text.splitlines():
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
        if name and value and "udemy.com" in domain.lower():
            pairs.append((domain, name, value))
    return pairs


def _pairs_from_json(text: str) -> List[Tuple[str, str, str]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        data = data.get("cookies") or []
    pairs = []
    if not isinstance(data, list):
        return pairs
    for item in data:
        if not isinstance(item, dict):
            continue
        domain = str(item.get("domain") or "")
        name = str(item.get("name") or "")
        value = str(item.get("value") or "")
        if name and value and "udemy.com" in domain.lower():
            pairs.append((domain, name, value))
    return pairs
