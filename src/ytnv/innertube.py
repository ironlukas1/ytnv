import httpx

from . import parse
from .auth import ORIGIN, UA, auth_header, fetch_ytcfg, load_cookies
from .parse import Item


class YouTube:
    def __init__(self, browser: str = "firefox"):
        self.cookies = load_cookies(browser)
        self.http = httpx.Client(cookies=self.cookies, timeout=20, follow_redirects=True)
        cfg = fetch_ytcfg(self.http)
        self.version = cfg["INNERTUBE_CLIENT_VERSION"]
        self.visitor = cfg.get("VISITOR_DATA") or cfg.get("INNERTUBE_CONTEXT", {}).get("client", {}).get("visitorData")
        self.session_index = str(cfg.get("SESSION_INDEX", 0))
        self.delegated = cfg.get("DELEGATED_SESSION_ID")
        self.continuations: dict[str, str | None] = {}

    def _context(self) -> dict:
        client = {"clientName": "WEB", "clientVersion": self.version, "hl": "en", "gl": "US"}
        if self.visitor:
            client["visitorData"] = self.visitor
        ctx = {"client": client, "user": {}}
        if self.delegated:
            ctx["user"]["onBehalfOfUser"] = self.delegated
        return ctx

    def call(self, endpoint: str, body: dict) -> dict:
        headers = {
            "User-Agent": UA,
            "Content-Type": "application/json",
            "Origin": ORIGIN,
            "X-Origin": ORIGIN,
            "Referer": f"{ORIGIN}/",
            "Authorization": auth_header(self.cookies),
            "X-Goog-AuthUser": self.session_index,
            "X-Youtube-Client-Name": "1",
            "X-Youtube-Client-Version": self.version,
        }
        if self.visitor:
            headers["X-Goog-Visitor-Id"] = self.visitor
        r = self.http.post(
            f"{ORIGIN}/youtubei/v1/{endpoint}",
            params={"prettyPrint": "false"},
            json={"context": self._context(), **body},
            headers=headers,
        )
        r.raise_for_status()
        return r.json()

    def _browse(self, key: str, body: dict, more: bool) -> list[Item]:
        if more:
            token = self.continuations.get(key)
            if not token:
                return []
            data = self.call("browse", {"continuation": token})
        else:
            data = self.call("browse", body)
        self.continuations[key] = parse.continuation(data)
        return parse.items(data)

    def account_name(self) -> str | None:
        data = self.call("account/account_menu", {})
        return parse.account_name(data)

    def home(self, more: bool = False) -> list[Item]:
        return self._browse("home", {"browseId": "FEwhat_to_watch"}, more)

    def subscriptions(self, more: bool = False) -> list[Item]:
        return self._browse("subs", {"browseId": "FEsubscriptions"}, more)

    def playlist(self, playlist_id: str, more: bool = False) -> list[Item]:
        return self._browse(f"pl:{playlist_id}", {"browseId": f"VL{playlist_id}"}, more)

    def channel(self, channel_id: str, more: bool = False) -> list[Item]:
        return self._browse(f"ch:{channel_id}", {"browseId": channel_id, "params": "EgZ2aWRlb3PyBgQKAjoA"}, more)

    def search(self, query: str, more: bool = False) -> list[Item]:
        if more:
            token = self.continuations.get("search")
            if not token:
                return []
            data = self.call("search", {"continuation": token})
        else:
            data = self.call("search", {"query": query})
        self.continuations["search"] = parse.continuation(data)
        return [i for i in parse.items(data) if i.kind in ("video", "playlist")]

    def my_playlists(self, video_id: str) -> list[tuple[str, str, bool]]:
        data = self.call("playlist/get_add_to_playlist", {"videoIds": [video_id], "excludeWatchLater": False})
        return parse.add_to_playlist_options(data)

    def library_playlists(self) -> list[Item]:
        data = self.call("browse", {"browseId": "FEplaylist_aggregation"})
        found = [i for i in parse.items(data) if i.kind == "playlist"]
        if not found:
            data = self.call("browse", {"browseId": "FElibrary"})
            found = [i for i in parse.items(data) if i.kind == "playlist"]
        return found

    def like(self, video_id: str) -> None:
        self.call("like/like", {"target": {"videoId": video_id}})

    def unlike(self, video_id: str) -> None:
        self.call("like/removelike", {"target": {"videoId": video_id}})

    def _edit_playlist(self, playlist_id: str, action: dict) -> None:
        r = self.call("browse/edit_playlist", {"playlistId": playlist_id, "actions": [action]})
        if r.get("status") != "STATUS_SUCCEEDED":
            raise RuntimeError(f"edit_playlist returned {r.get('status', 'no status')}")

    def add_to_playlist(self, playlist_id: str, video_id: str) -> None:
        self._edit_playlist(playlist_id, {"action": "ACTION_ADD_VIDEO", "addedVideoId": video_id})

    def remove_from_playlist(self, playlist_id: str, video_id: str) -> None:
        self._edit_playlist(playlist_id, {"action": "ACTION_REMOVE_VIDEO_BY_VIDEO_ID", "removedVideoId": video_id})

    def create_playlist(self, title: str, video_id: str | None = None, privacy: str = "PRIVATE") -> str:
        body = {"title": title, "privacyStatus": privacy}
        if video_id:
            body["videoIds"] = [video_id]
        return self.call("playlist/create", body).get("playlistId", "")
