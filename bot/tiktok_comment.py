"""Adapted from the supplied tiktok_comment.py. No shared output files."""
import json
import os
import re
import shutil
import subprocess
import time
from urllib.parse import parse_qs, urljoin, urlsplit

from .media import FILE_LIMIT, convert_file
from .converter import ConversionError
from .i18n import tr

LINK = re.compile(r"(?<![\w./-])https://(?:(?:vt|vm|www|m)\.)?tiktok\.com/[^\s<>\"']+", re.I)
HOSTS = {"vt.tiktok.com", "vm.tiktok.com", "www.tiktok.com", "m.tiktok.com", "tiktok.com"}
CDN = (".ibyteimg.com", ".tiktokcdn.com", ".tiktokcdn-eu.com", ".tiktokcdn-us.com", ".tiktokcdn.net")


class TikTokError(Exception):
    pass


def valid(url, media=False):
    if not isinstance(url, str) or len(url)>16000 or re.search(r"[\x00-\x20\\]", url):
        return False
    try:
        p = urlsplit(url)
        host = p.hostname or ""
        return (p.scheme == "https" and p.netloc.lower() == host
                and (host.endswith(CDN) if media else host in HOSTS))
    except ValueError:
        return False


def get(url, deadline, head=False, media=False):
    if not valid(url, media):
        raise TikTokError("tt_link")
    remaining = int(deadline - time.monotonic())
    if remaining < 1:
        raise TikTokError("tt_network")
    curl = shutil.which("curl.exe") or shutil.which("curl")
    if not curl:
        raise TikTokError("tt_curl")
    proxy = os.getenv("TG_PROXY")
    route = ["--proxy", proxy.replace("socks5://", "socks5h://")] if proxy else []
    try:
        return subprocess.check_output(
            [curl, "-q", *route, "-g", "-fsS", "--proto", "=https", "--max-time", str(min(15, remaining)),
             "--max-filesize", str(FILE_LIMIT if media else 4*1024*1024),
             *(["-I"] if head else []), "--", url],
            stderr=subprocess.DEVNULL, timeout=min(16, remaining+1))
    except (OSError, subprocess.SubprocessError) as exc:
        raise TikTokError("tt_network") from exc


def _thread_comments(comments):
    """TikTok may return the requested comment under its parent in reply_comment."""
    pending = list(reversed(comments))
    while pending:
        comment = pending.pop()
        if not isinstance(comment, dict):
            continue
        yield comment
        replies = comment.get("reply_comment")
        if isinstance(replies, list):
            pending.extend(reversed(replies))


def find(link):
    deadline = time.monotonic()+40
    for _ in range(4):
        if not valid(link):
            raise TikTokError("tt_link")
        p = urlsplit(link)
        if p.hostname not in ("vt.tiktok.com", "vm.tiktok.com") and not p.path.startswith("/t/"):
            break
        headers = get(link, deadline, head=True).decode("latin1")
        match = re.search(r"(?im)^location:[ \t]*(.+)", headers)
        if not match:
            raise TikTokError("tt_link")
        link = urljoin(link, match[1].strip())
    else:
        raise TikTokError("tt_link")
    q = parse_qs(p.query)
    video = q.get("share_item_id", [p.path.rstrip("/").split("/")[-1]])[0]
    cid = q.get("share_comment_id", [""])[0]
    uid = q.get("comment_author_id", [""])[0]
    if not all(re.fullmatch(r"[0-9]{1,24}", s) for s in (cid, uid, video)):
        raise TikTokError("tt_link")
    base = "https://www.tiktok.com/api/comment/list/?"
    received = False
    for profile in ("aid=1233&version_code=450000&device_platform=iphone&os=ios", "aid=1988"):
        cursor = 0
        for _ in range(10):
            url = f"{base}{profile}&aweme_id={video}&count=20&cursor={cursor}&insert_ids={cid}"
            try:
                data = json.loads(get(url, deadline))
                if not isinstance(data, dict) or not isinstance(data.get("comments"), list):
                    break
                received = True
                for x in _thread_comments(data["comments"]):
                    if (str(x.get("cid")),str(x.get("aweme_id")),str((x.get("user") or {}).get("uid"))) != (cid,video,uid):
                        continue
                    pics = [(a.get("origin_url") or {}).get("url_list") or [] for a in x.get("image_list") or []]
                    sticker = x.get("cmt_sticker_struct") or {}
                    urls = []
                    for kind in ("animated_url","static_url"):
                        media = sticker.get(kind) or {}
                        for size in ("high","mid","low"):
                            urls.extend((media.get(size+"_resolution_url") or {}).get("url_list") or [])
                    pics.append(urls)
                    choices = [tuple(dict.fromkeys(u for u in group if valid(u, True))) for group in pics]
                    if any(choices):
                        return [group for group in choices if group]
                if not data.get("has_more") or int(data["cursor"]) == cursor:
                    break
                cursor = int(data["cursor"])
            except (ValueError, KeyError, TypeError, AttributeError, TikTokError):
                break
    raise TikTokError("tt_empty" if received else "tt_network")


def prepare(urls, ffmpeg, mode, start=0):
    deadline = time.monotonic()+35
    for url in urls:
        try:
            data = get(url, deadline, media=True)
            return convert_file(data, ffmpeg, mode, start)
        except (TikTokError, ConversionError, ValueError, OSError):
            if time.monotonic() >= deadline:
                break
    raise ConversionError(tr("tt_media"))
