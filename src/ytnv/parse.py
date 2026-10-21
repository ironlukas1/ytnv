import re
from dataclasses import dataclass

SKIP = {
    "brandVideoShelfRenderer",
    "adSlotRenderer",
    "promotedSparklesWebRenderer",
    "statementBannerRenderer",
    "shortsLockupViewModel",
    "reelShelfRenderer",
    "menu",
    "menuRenderer",
    "endScreen",
}
DURATION = re.compile(r"^\d+:\d{2}(?::\d{2})?$")


@dataclass
class Item:
    id: str
    title: str
    channel: str = ""
    duration: str = ""
    kind: str = "video"
    set_video_id: str | None = None
    channel_id: str = ""
    watched: bool = False

    @property
    def url(self) -> str:
        if self.kind == "playlist":
            return f"https://www.youtube.com/playlist?list={self.id}"
        return f"https://www.youtube.com/watch?v={self.id}"


def text(node) -> str:
    if not node:
        return ""
    if isinstance(node, str):
        return node
    if "simpleText" in node:
        return node["simpleText"]
    if "runs" in node:
        return "".join(r.get("text", "") for r in node["runs"])
    if "content" in node:
        return node["content"]
    return ""


def _find_duration(node) -> str:
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            for k, v in n.items():
                if k in ("text", "simpleText") and isinstance(v, str) and DURATION.match(v):
                    return v
                stack.append(v)
        elif isinstance(n, list):
            stack.extend(n)
    return ""


def _percent_watched(node) -> int:
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            if "percentDurationWatched" in n:
                return n["percentDurationWatched"]
            if "startPercent" in n:
                return n["startPercent"]
            stack.extend(n.values())
        elif isinstance(n, list):
            stack.extend(n)
    return 0


def _browse_id(node) -> str:
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            be = n.get("browseEndpoint")
            if isinstance(be, dict) and be.get("browseId", "").startswith("UC"):
                return be["browseId"]
            stack.extend(n.values())
        elif isinstance(n, list):
            stack.extend(n)
    return ""


def _lockup(v: dict) -> Item | None:
    kind = {
        "LOCKUP_CONTENT_TYPE_VIDEO": "video",
        "LOCKUP_CONTENT_TYPE_PLAYLIST": "playlist",
        "LOCKUP_CONTENT_TYPE_PODCAST": "playlist",
    }.get(v.get("contentType", ""))
    if not kind or not v.get("contentId"):
        return None
    meta = v.get("metadata", {}).get("lockupMetadataViewModel", {})
    rows = meta.get("metadata", {}).get("contentMetadataViewModel", {}).get("metadataRows", [])
    channel = ""
    channel_id = ""
    if rows and rows[0].get("metadataParts"):
        channel = text(rows[0]["metadataParts"][0].get("text"))
        channel_id = _browse_id(rows[0])
    duration = _find_duration(v.get("contentImage")) if kind == "video" else ""
    watched = _percent_watched(v.get("contentImage")) >= 50 if kind == "video" else False
    return Item(v["contentId"], text(meta.get("title")), channel, duration, kind, channel_id=channel_id, watched=watched)


def _video(v: dict) -> Item | None:
    if not v.get("videoId"):
        return None
    byline = v.get("ownerText") or v.get("shortBylineText") or v.get("longBylineText")
    channel = text(byline)
    channel_id = _browse_id(byline)
    duration = text(v.get("lengthText")) or _find_duration(v.get("thumbnailOverlays"))
    watched = _percent_watched(v.get("thumbnailOverlays")) >= 50
    return Item(
        v["videoId"], text(v.get("title")), channel, duration, "video", v.get("setVideoId"), channel_id, watched
    )


def _playlist(v: dict) -> Item | None:
    if not v.get("playlistId"):
        return None
    return Item(v["playlistId"], text(v.get("title")), text(v.get("shortBylineText")), "", "playlist")


HANDLERS = {
    "lockupViewModel": _lockup,
    "videoRenderer": _video,
    "playlistVideoRenderer": _video,
    "playlistPanelVideoRenderer": _video,
    "playlistRenderer": _playlist,
}


def items(data) -> list[Item]:
    out: list[Item] = []
    seen: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in SKIP:
                    continue
                handler = HANDLERS.get(k)
                if handler and isinstance(v, dict):
                    item = handler(v)
                    if item and item.title and (item.set_video_id or item.id) not in seen:
                        seen.add(item.set_video_id or item.id)
                        out.append(item)
                    continue
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return out


def continuation(data) -> str | None:
    def walk(node):
        if isinstance(node, dict):
            if "continuationItemRenderer" in node:
                token = _token(node["continuationItemRenderer"])
                if token:
                    return token
            for v in node.values():
                found = walk(v)
                if found:
                    return found
        elif isinstance(node, list):
            for v in node:
                found = walk(v)
                if found:
                    return found
        return None

    return walk(data)


def _token(node) -> str | None:
    if isinstance(node, dict):
        cmd = node.get("continuationCommand")
        if isinstance(cmd, dict) and cmd.get("token"):
            return cmd["token"]
        for v in node.values():
            found = _token(v)
            if found:
                return found
    elif isinstance(node, list):
        for v in node:
            found = _token(v)
            if found:
                return found
    return None


def account_name(data) -> str | None:
    def walk(node):
        if isinstance(node, dict):
            if "activeAccountHeaderRenderer" in node:
                h = node["activeAccountHeaderRenderer"]
                return f"{text(h.get('accountName'))} ({text(h.get('channelHandle'))})"
            for v in node.values():
                found = walk(v)
                if found:
                    return found
        elif isinstance(node, list):
            for v in node:
                found = walk(v)
                if found:
                    return found
        return None

    return walk(data)


def add_to_playlist_options(data) -> list[tuple[str, str, bool]]:
    out = []

    def walk(node):
        if isinstance(node, dict):
            r = node.get("playlistAddToOptionRenderer")
            if isinstance(r, dict) and r.get("playlistId"):
                out.append((r["playlistId"], text(r.get("title")), r.get("containsSelectedVideos") == "ALL"))
                return
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return out
