#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Eigene Filme und Serien von einem Plex-Server, über die gespeicherte Anmeldung."""

import json
import re
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

import requests


class PlexLibraryError(Exception):
    """Anmeldung fehlt oder der Plex-Server hat die Abfrage abgelehnt."""


_PRODUCT = "Universal Downloader"


def is_plex_url(url: str) -> bool:
    text = (url or "").strip().lower()
    if text.startswith("plex://"):
        return True
    host = (urlparse(text).netloc or "").lower()
    if "plex.tv" in host or "plex.direct" in host:
        return True
    return ":32400" in host


def prepare_url(url: str) -> Tuple[str, Dict]:
    """Film- oder Serienlink vom eigenen Server erkennen.

    Rückgabe ist („library“, Angaben), („watch“, {}) für die öffentliche Watch-Seite
    oder („other“, {}).
    """
    raw = (url or "").strip()
    if raw.lower().startswith("plex://"):
        rest = raw[7:]
        machine, _, key = rest.partition("/")
        key = key.split("/")[0]
        if machine and key.isdigit():
            return "library", {"machine_id": machine, "rating_key": key, "base": ""}
        return "other", {}
    host = (urlparse(raw).netloc or "").lower()
    if "watch.plex.tv" in host:
        return "watch", {}
    decoded = unquote(unquote(raw))
    if "plex.tv" in host and "/watch" in urlparse(decoded).path:
        return "watch", {}
    machine = ""
    machine_match = re.search(r"/server/([a-f0-9]{8,})", decoded, re.I)
    if machine_match:
        machine = machine_match.group(1)
    key_match = re.search(r"/library/metadata/(\d+)", decoded)
    if not key_match:
        return "other", {}
    base = ""
    parsed = urlparse(raw)
    if ":32400" in host or host.endswith(".plex.direct"):
        base = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    if "plex.tv" not in host and "plex.direct" not in host and not base and not machine:
        return "other", {}
    return "library", {"machine_id": machine, "rating_key": key_match.group(1), "base": base}


def encode_login(token: str, client_id: str) -> str:
    token = (token or "").strip()
    if not token or token.startswith("{") or " " in token or len(token) < 15:
        return ""
    return json.dumps({"token": token, "client_id": (client_id or "").strip()}, ensure_ascii=False)


def credentials(stored: str) -> Dict[str, str]:
    """Liest Token und Gerätekennung aus dem gespeicherten Konto."""
    text = (stored or "").strip()
    token = ""
    client_id = ""
    if text.startswith("{"):
        try:
            payload = json.loads(text)
        except ValueError:
            payload = {}
        if isinstance(payload, dict):
            token = str(payload.get("token") or "").strip()
            client_id = str(payload.get("client_id") or "").strip()
    elif text and "\n" not in text and "\t" not in text and " " not in text:
        token = text
    if not token:
        raise PlexLibraryError(
            "Für Plex fehlt die Anmeldung. "
            "Einstellungen → Anmeldung → Dienst „Plex“ → „Bei Plex anmelden“."
        )
    if not client_id:
        client_id = "universal-downloader"
    return {"token": token, "client_id": client_id}


def request_pin(client_id: str) -> Dict[str, str]:
    """Startet die Anmeldung im Browser. Der Code gilt nur wenige Minuten."""
    client_id = (client_id or "").strip() or str(uuid.uuid4())
    response = _plex_tv(
        "POST",
        "https://plex.tv/api/v2/pins",
        client_id,
        params={"strong": "true"},
    )
    code = str(response.get("code") or "")
    pin_id = str(response.get("id") or "")
    if not code or not pin_id:
        raise PlexLibraryError("Plex hat keinen Anmeldecode geschickt.")
    auth_url = (
        "https://app.plex.tv/auth#?clientID="
        + client_id
        + "&code="
        + code
        + "&context%5Bdevice%5D%5Bproduct%5D=Universal%20Downloader"
    )
    return {"id": pin_id, "code": code, "url": auth_url, "client_id": client_id}


def poll_pin(client_id: str, pin_id: str) -> str:
    """Liefert den Token, sobald die Anmeldung im Browser fertig ist, sonst einen leeren Text."""
    response = _plex_tv(
        "GET",
        f"https://plex.tv/api/v2/pins/{pin_id}",
        client_id,
    )
    return str(response.get("authToken") or "").strip()


def list_items(stored: str, page_url: str) -> Tuple[str, List[Dict]]:
    """Film oder Folgen zu einem Plex-Link. Der erste Wert ist der Titel der Seite."""
    creds = credentials(stored)
    action, info = prepare_url(page_url)
    if action == "watch":
        raise PlexLibraryError(
            "Das ist die öffentliche Plex-Watch-Seite, nicht der eigene Server. "
            "Den Film oder die Serie in der eigenen Bibliothek öffnen und die Adresse aus der Adresszeile kopieren."
        )
    if action != "library":
        raise PlexLibraryError(
            "Das ist kein Film- oder Serienlink vom eigenen Plex-Server. "
            "Den Titel in Plex öffnen und die Adresse aus der Adresszeile kopieren."
        )
    base, server_token = _open_server(creds, info.get("machine_id") or "", info.get("base") or "")
    meta = _metadata(base, server_token, creds["client_id"], info["rating_key"])
    kind = str(meta.get("type") or "")
    if kind in ("show", "season"):
        leaves = _leaves(base, server_token, creds["client_id"], info["rating_key"])
        heading = meta.get("title") or "Serie"
    elif kind in ("movie", "episode"):
        leaves = [meta]
        heading = meta.get("grandparentTitle") or meta.get("title") or "Plex"
    else:
        raise PlexLibraryError("Dieser Plex-Link ist kein Film und keine Serie.")
    machine = info.get("machine_id") or _machine_id(base, server_token, creds["client_id"])
    items = []
    skipped = 0
    for entry in leaves:
        built, skip = _item_from_metadata(entry, machine)
        skipped += skip
        items.extend(built)
    if not items:
        raise PlexLibraryError(
            "Dazu gibt es keine lokale Videodatei. Der Titel bleibt in Plex."
            if not skipped
            else "Diese Einträge haben keine lokale Videodatei und bleiben in Plex."
        )
    return str(heading), items


def download_file(
    stored: str,
    item_url: str,
    dest_dir: Path,
    progress: Optional[Callable[[float, str], None]] = None,
    cancelled: Optional[Callable[[], bool]] = None,
) -> Path:
    """Speichert die Originaldatei. Es wird nichts umgewandelt."""
    creds = credentials(stored)
    action, info = prepare_url(item_url)
    if action != "library":
        raise PlexLibraryError("Der Plex-Eintrag ist nicht mehr gültig.")
    base, server_token = _open_server(creds, info.get("machine_id") or "", "")
    meta = _metadata(base, server_token, creds["client_id"], info["rating_key"])
    built, _skipped = _item_from_metadata(meta, info.get("machine_id") or "")
    if not built:
        raise PlexLibraryError("„" + str(meta.get("title") or "Dieser Titel") + "“ hat keine lokale Videodatei und bleibt in Plex.")
    chosen = built[0]
    folder = _folder_for(dest_dir, chosen)
    folder.mkdir(parents=True, exist_ok=True)
    filename = _filename_for(chosen)
    target = folder / filename
    partial = target.with_suffix(target.suffix + ".part")
    if target.exists() and target.stat().st_size > 0 and (
        not chosen.get("size") or target.stat().st_size == int(chosen["size"])
    ):
        if progress:
            progress(100, "Bereits vorhanden")
        return target
    headers = _headers(server_token, creds["client_id"])
    headers["Accept"] = "*/*"
    resume_at = partial.stat().st_size if partial.exists() else 0
    if resume_at:
        headers["Range"] = f"bytes={resume_at}-"
    file_url = base.rstrip("/") + chosen["part_key"] + "?download=1"
    try:
        response = requests.get(file_url, headers=headers, stream=True, timeout=(20, 120))
    except requests.RequestException as exc:
        raise PlexLibraryError(f"Die Datei ist gerade nicht erreichbar: {exc}") from exc
    if response.status_code == 401:
        raise PlexLibraryError("Die Plex-Anmeldung gilt nicht mehr. Bitte erneut anmelden.")
    if response.status_code >= 400:
        raise PlexLibraryError(f"Plex hat die Datei abgelehnt ({response.status_code}).")
    if resume_at and response.status_code != 206:
        resume_at = 0
        partial.unlink(missing_ok=True)
    total = int(response.headers.get("Content-Length") or 0) + resume_at
    done = resume_at
    mode = "ab" if resume_at else "wb"
    last_note = 0.0
    try:
        with open(partial, mode) as handle:
            for chunk in response.iter_content(chunk_size=256 * 1024):
                if cancelled and cancelled():
                    raise PlexLibraryError("Abgebrochen")
                if not chunk:
                    continue
                handle.write(chunk)
                done += len(chunk)
                now = time.time()
                if progress and now - last_note >= 0.3:
                    last_note = now
                    percent = (done / total * 100) if total else 0
                    progress(percent, _progress_line(done, total))
    except PlexLibraryError:
        raise
    except OSError as exc:
        raise PlexLibraryError(f"Die Datei konnte nicht gespeichert werden: {exc}") from exc
    partial.replace(target)
    if progress:
        progress(100, "Fertig")
    return target


def _item_from_metadata(entry: Dict, machine: str) -> Tuple[List[Dict], int]:
    title = str(entry.get("title") or "Plex").strip()
    kind = str(entry.get("type") or "")
    show = str(entry.get("grandparentTitle") or "").strip()
    try:
        season = int(entry.get("parentIndex") or 0)
    except (TypeError, ValueError):
        season = 0
    try:
        episode = int(entry.get("index") or 0)
    except (TypeError, ValueError):
        episode = 0
    year = entry.get("year")
    rating_key = str(entry.get("ratingKey") or "")
    raw_date = str(entry.get("originallyAvailableAt") or "")[:10]
    broadcast = raw_date if len(raw_date) == 10 and raw_date[4] == "-" else ""
    duration_string = _clock(entry.get("duration"))
    parts = []
    for media in entry.get("Media") or []:
        if not isinstance(media, dict):
            continue
        for part in media.get("Part") or []:
            if not isinstance(part, dict):
                continue
            key = str(part.get("key") or "")
            if not key.startswith("/library/parts/"):
                continue
            try:
                size = int(part.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            container = str(part.get("container") or "").lower().strip(".")
            if not container and "." in key:
                container = key.rsplit(".", 1)[-1].lower()
            parts.append({"key": key, "size": size, "container": container or "mkv"})
    if not parts or not rating_key or not machine:
        return [], 1
    parts.sort(key=lambda item: item["size"], reverse=True)
    best = parts[0]
    label = title
    if kind == "episode" and season and episode:
        label = f"S{season:02d}E{episode:02d}  {title}"
    elif kind == "movie" and year:
        label = f"{title} ({year})"
    if best["size"]:
        label = f"{label}  ({_size_text(best['size'])})"
    return [{
        "title": title,
        "label": label,
        "show": show if kind == "episode" else "",
        "season": season if kind == "episode" else None,
        "episode": episode if kind == "episode" else None,
        "year": year if kind == "movie" else None,
        "container": best["container"],
        "size": best["size"],
        "part_key": best["key"],
        "url": f"plex://{machine}/{rating_key}",
        "kind": kind,
        "duration_string": duration_string,
        "broadcast_date": broadcast,
    }], 0


def _folder_for(dest_dir: Path, item: Dict) -> Path:
    root = Path(dest_dir) / "Plex"
    show = item.get("show") or ""
    season = item.get("season")
    if show and season:
        return root / _safe(show) / f"Staffel {int(season)}"
    if show:
        return root / _safe(show)
    return root


def _filename_for(item: Dict) -> str:
    title = _safe(item.get("title") or "Plex")
    ext = item.get("container") or "mkv"
    show = item.get("show") or ""
    season = item.get("season")
    episode = item.get("episode")
    if show and season and episode:
        return f"{_safe(show)} - S{int(season):02d}E{int(episode):02d} - {title}.{ext}"
    year = item.get("year")
    if year:
        return f"{title} ({year}).{ext}"
    return f"{title}.{ext}"


def _safe(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", str(name or "")).strip(". ")
    return cleaned[:180] or "Plex"


def _clock(milliseconds) -> str:
    try:
        seconds = int(milliseconds) // 1000
    except (TypeError, ValueError):
        return ""
    if seconds <= 0:
        return ""
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _size_text(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            text = f"{value:.1f} {unit}"
            return text.replace(".", ",")
        value /= 1024
    return ""


def _progress_line(done: int, total: int) -> str:
    if total:
        return f"{_size_text(done)} von {_size_text(total)}"
    return _size_text(done)


def _open_server(creds: Dict[str, str], machine_id: str, direct_base: str) -> Tuple[str, str]:
    token = creds["token"]
    client_id = creds["client_id"]
    if direct_base and _ping(direct_base, token, client_id):
        return direct_base.rstrip("/"), token
    try:
        payload = _plex_tv(
            "GET",
            "https://plex.tv/api/v2/resources",
            client_id,
            token=token,
            params={"includeHttps": "1", "includeRelay": "1"},
        )
    except PlexLibraryError:
        raise
    except Exception as exc:
        raise PlexLibraryError(f"Die Plex-Serverliste ist nicht erreichbar: {exc}") from exc
    servers = []
    if isinstance(payload, list):
        servers = payload
    elif isinstance(payload, dict):
        servers = payload.get("resources") or payload.get("MediaContainer", {}).get("Device") or []
    chosen = []
    for server in servers:
        if not isinstance(server, dict):
            continue
        provides = str(server.get("provides") or "")
        if "server" not in provides:
            continue
        if machine_id and str(server.get("clientIdentifier") or "") != machine_id:
            continue
        chosen.append(server)
    if machine_id and not chosen:
        raise PlexLibraryError("Dieser Server gehört nicht zum angemeldeten Plex-Konto.")
    if not chosen:
        raise PlexLibraryError("Auf diesem Konto ist kein Plex-Server erreichbar.")
    if not machine_id and len(chosen) > 1 and not direct_base:
        raise PlexLibraryError(
            "Der Link nennt keinen Server. Den Film in Plex öffnen und die Adresse aus der Adresszeile kopieren."
        )
    for server in chosen:
        server_token = str(server.get("accessToken") or token)
        connections = list(server.get("connections") or [])
        connections.sort(key=_connection_rank)
        for connection in connections:
            uri = str(connection.get("uri") or "").rstrip("/")
            if uri and _ping(uri, server_token, client_id):
                return uri, server_token
    raise PlexLibraryError("Der Plex-Server antwortet nicht. Er muss eingeschaltet und erreichbar sein.")


def _connection_rank(connection: Dict) -> Tuple[int, int]:
    local = bool(connection.get("local"))
    relay = bool(connection.get("relay"))
    https = str(connection.get("protocol") or "") == "https"
    if local and not https:
        return (0, 0)
    if local:
        return (1, 0)
    if relay:
        return (3, 0 if https else 1)
    return (2, 0 if https else 1)


def _ping(base: str, token: str, client_id: str) -> bool:
    try:
        response = requests.get(
            base.rstrip("/") + "/identity",
            headers=_headers(token, client_id),
            timeout=4,
        )
        return response.status_code == 200
    except requests.RequestException:
        return False


def _metadata(base: str, token: str, client_id: str, rating_key: str) -> Dict:
    payload = _server_json(base, token, client_id, f"/library/metadata/{rating_key}")
    items = ((payload or {}).get("MediaContainer") or {}).get("Metadata") or []
    if not items:
        raise PlexLibraryError("Plex hat diesen Titel nicht gefunden.")
    return items[0]


def _leaves(base: str, token: str, client_id: str, rating_key: str) -> List[Dict]:
    items: List[Dict] = []
    start = 0
    total = None
    while total is None or start < total:
        payload = _server_json(
            base,
            token,
            client_id,
            f"/library/metadata/{rating_key}/allLeaves",
            params={"X-Plex-Container-Start": str(start), "X-Plex-Container-Size": "200"},
        )
        container = (payload or {}).get("MediaContainer") or {}
        batch = [item for item in (container.get("Metadata") or []) if isinstance(item, dict)]
        if total is None:
            try:
                total = int(container.get("totalSize") or container.get("size") or len(batch))
            except (TypeError, ValueError):
                total = len(batch)
        if not batch:
            break
        items.extend(batch)
        start += len(batch)
        if start > 20000:
            break
    return items


def _machine_id(base: str, token: str, client_id: str) -> str:
    try:
        response = requests.get(
            base.rstrip("/") + "/identity",
            headers=_headers(token, client_id),
            timeout=8,
        )
        payload = response.json()
    except (requests.RequestException, ValueError):
        return ""
    return str((payload.get("MediaContainer") or payload).get("machineIdentifier") or "")


def _server_json(base: str, token: str, client_id: str, path: str, params: Optional[Dict] = None) -> Dict:
    try:
        response = requests.get(
            base.rstrip("/") + path,
            headers=_headers(token, client_id),
            params=params,
            timeout=40,
        )
    except requests.RequestException as exc:
        raise PlexLibraryError(f"Der Plex-Server ist nicht erreichbar: {exc}") from exc
    if response.status_code in (401, 403):
        raise PlexLibraryError("Die Plex-Anmeldung gilt nicht mehr. Bitte erneut anmelden.")
    if response.status_code >= 400:
        raise PlexLibraryError(f"Plex hat die Abfrage abgelehnt ({response.status_code}).")
    try:
        payload = response.json()
    except ValueError as exc:
        raise PlexLibraryError("Plex hat keine lesbare Antwort geschickt.") from exc
    return payload if isinstance(payload, dict) else {}


def _plex_tv(method: str, url: str, client_id: str, token: str = "", params: Optional[Dict] = None) -> Dict:
    headers = _headers(token, client_id)
    try:
        response = requests.request(method, url, headers=headers, params=params, timeout=25)
    except requests.RequestException as exc:
        raise PlexLibraryError(f"plex.tv ist nicht erreichbar: {exc}") from exc
    if response.status_code in (401, 403):
        raise PlexLibraryError("Die Plex-Anmeldung gilt nicht mehr. Bitte erneut anmelden.")
    if response.status_code >= 400:
        raise PlexLibraryError(f"plex.tv hat die Anmeldung abgelehnt ({response.status_code}).")
    try:
        payload = response.json()
    except ValueError as exc:
        raise PlexLibraryError("plex.tv hat keine lesbare Antwort geschickt.") from exc
    if isinstance(payload, (dict, list)):
        return payload
    return {}


def _headers(token: str, client_id: str) -> Dict[str, str]:
    headers = {
        "Accept": "application/json",
        "X-Plex-Product": _PRODUCT,
        "X-Plex-Version": "2.1.83",
        "X-Plex-Client-Identifier": client_id or "universal-downloader",
        "X-Plex-Platform": "Universal Downloader",
        "X-Plex-Device": "Universal Downloader",
        "X-Plex-Device-Name": "Universal Downloader",
    }
    if token:
        headers["X-Plex-Token"] = token
    return headers
