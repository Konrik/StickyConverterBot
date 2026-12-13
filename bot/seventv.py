from __future__ import annotations

import os
import re
from dataclasses import dataclass

import emoji as emoji_lib
import httpx

from . import __version__
from .i18n import tr

SEVENTV_URL_RE = re.compile(
    r"(?<![\w./-])(?:https?://)?(?:(?:old|next|www)\.)?(?:7tv\.app/emotes|cdn\.7tv\.app/emote)/([0-9A-Za-z]{20,32})(?![\w-])",
    re.IGNORECASE,
)
SET_URL_RE = re.compile(
    r"(?<![\w./-])(?:https?://)?(?:(?:old|next|www)\.)?7tv\.app/(?:emote-sets|sets)/([0-9A-Za-z]{20,32}|global)(?![\w-])",
    re.IGNORECASE,
)

SEVENTV_REST_BASE = "https://api.7tv.app/v3"
SEVENTV_GQL_URL = "https://api.7tv.app/v3/gql"


class SevenTVError(Exception):
    """Error while fetching or parsing 7TV emote data."""


@dataclass(frozen=True)
class EmoteInfo:
    id: str
    name: str
    animated: bool
    source_url: str
    fallback_url: str | None
    width: int
    height: int

    @property
    def page_url(self) -> str:
        return f"https://7tv.app/emotes/{self.id}"


def extract_first_emoji(text: str) -> str | None:
    if not text:
        return None
    found = emoji_lib.emoji_list(text)
    if not found:
        return None
    return str(found[0]["emoji"])


def extract_emote_requests(text: str) -> list[tuple[str, str | None]]:
    """
    Extract (emote_id, optional_emoji) pairs from a message.

    Supports:
    - Single link with an emoji anywhere in the message: "https://7tv.app/emotes/ID 😂"
    - Multiple links, optionally with an emoji right after each link.
    """
    matches = list(SEVENTV_URL_RE.finditer(text))
    if not matches:
        return []

    seen: set[str] = set()
    results: list[tuple[str, str | None]] = []

    if len(matches) == 1:
        emote_id = matches[0].group(1)
        rest = (text[: matches[0].start()] + " " + text[matches[0].end() :]).strip()
        return [(emote_id, extract_first_emoji(rest))]

    for idx, match in enumerate(matches):
        emote_id = match.group(1)
        if emote_id in seen:
            continue
        seen.add(emote_id)
        seg_start = match.end()
        seg_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        trailing = text[seg_start:seg_end]
        results.append((emote_id, extract_first_emoji(trailing)))

    return results


def _pick_best_file(files: list[dict], preferred_formats: tuple[str, ...]) -> dict | None:
    for fmt in preferred_formats:
        candidates = [
            f for f in files if str(f.get("format", "")).upper() == fmt and f.get("name")
        ]
        if candidates:
            # Prefer highest resolution (width * height), tie-break by 4x > 3x > 2x > 1x
            return max(
                candidates,
                key=lambda f: (
                    int(f.get("width") or 0) * int(f.get("height") or 0),
                    str(f.get("name") or ""),
                ),
            )
    return None


def _parse_emote_payload(data: dict) -> EmoteInfo:
    emote_id = str(data.get("id") or "")
    name = str(data.get("name") or emote_id)
    animated = bool(data.get("animated", False))
    host = data.get("host") or {}
    if not re.fullmatch(r"[a-zA-Z0-9]{20,32}", emote_id):
        raise SevenTVError(tr("invalid_id"))
    host_url = f"https://cdn.7tv.app/emote/{emote_id}"
    files = host.get("files") or []

    if animated:
        primary = _pick_best_file(files, ("WEBP", "GIF"))
        fallback = _pick_best_file(files, ("GIF",))
    else:
        primary = _pick_best_file(files, ("PNG", "WEBP"))
        fallback = _pick_best_file(files, ("WEBP", "PNG"))

    if primary is None:
        default_name = "4x.webp"
        source_url = f"{host_url}/{default_name}"
        fallback_url = f"{host_url}/4x.gif" if animated else f"{host_url}/4x.png"
        width, height = 128, 128
    else:
        source_url = f"{host_url}/{primary['name']}"
        fallback_url = (
            f"{host_url}/{fallback['name']}"
            if fallback and fallback.get("name") != primary.get("name")
            else None
        )
        width = int(primary.get("width") or 128)
        height = int(primary.get("height") or 128)

    return EmoteInfo(
        id=emote_id,
        name=name,
        animated=animated,
        source_url=source_url,
        fallback_url=fallback_url,
        width=width,
        height=height,
    )


class SevenTVClient:
    def __init__(self, timeout: float = 20.0) -> None:
        self._client = httpx.AsyncClient(
            proxy=os.getenv("TG_PROXY") or None,
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": f"StickyConverterBot/{__version__}"},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def _fetch(self, resource: str) -> dict:
        url = f"{SEVENTV_REST_BASE}/{resource}"
        try:
            resp = await self._client.get(url)
        except httpx.HTTPError as exc:
            raise SevenTVError(tr("timeout")) from exc

        if resp.status_code == 404:
            raise SevenTVError(tr("not_found"))
        if resp.status_code != 200:
            raise SevenTVError(tr("http", resp.status_code))

        try:
            payload = resp.json()
        except ValueError as exc:
            raise SevenTVError(tr("unavailable")) from exc
        if not isinstance(payload, dict) or not payload.get("id"):
            raise SevenTVError(tr("invalid_response"))
        return payload

    async def fetch_emote(self, emote_id: str) -> EmoteInfo:
        return _parse_emote_payload(await self._fetch(f"emotes/{emote_id}"))

    async def fetch_set(self, set_id: str) -> tuple[str, str, list[EmoteInfo]]:
        payload = await self._fetch(f"emote-sets/{set_id}")
        items = {}
        for entry in payload.get("emotes") or []:
            data = entry.get("data") or {}
            if not (data.get("id") or entry.get("id")):
                continue
            item = _parse_emote_payload({
                **data, "id": data.get("id") or entry["id"],
                "name": entry.get("name") or data.get("name"),
            })
            items[item.id] = item
        if not items:
            raise SevenTVError(tr("empty_set"))
        return str(payload["id"]), str(payload.get("name") or "7TV")[:50], list(items.values())

    async def download_emote_bytes(self, emote: EmoteInfo) -> tuple[bytes, str]:
        """Download emote source bytes, falling back to alternate format if needed."""
        urls = [emote.source_url]
        if emote.fallback_url:
            urls.append(emote.fallback_url)

        for url in urls:
            try:
                async with self._client.stream("GET", url) as resp:
                    if resp.status_code != 200:
                        continue
                    content = bytearray()
                    async for chunk in resp.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > 16 * 1024 * 1024:
                            raise SevenTVError(tr("file_large"))
                    if content:
                        return bytes(content), url
            except httpx.HTTPError:
                continue

        raise SevenTVError(tr("download"))

    async def search_emotes(self, query: str, limit: int = 6) -> list[EmoteInfo]:
        gql = """
        query SearchEmotes($query: String!, $limit: Int!) {
          emotes(query: $query, limit: $limit, page: 1, sort: { value: "popularity", order: DESCENDING }) {
            items {
              id
              name
              animated
              host {
                url
                files {
                  name
                  format
                  width
                  height
                }
              }
            }
          }
        }
        """
        try:
            resp = await self._client.post(
                SEVENTV_GQL_URL,
                json={"query": gql, "variables": {"query": query, "limit": limit}},
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise SevenTVError(tr("search")) from exc

        body = resp.json()
        items = (((body or {}).get("data") or {}).get("emotes") or {}).get("items") or []
        return [_parse_emote_payload(item) for item in items if item and item.get("id")]
