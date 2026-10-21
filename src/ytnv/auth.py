import configparser
import hashlib
import json
import re
import time
from pathlib import Path

import httpx
from yt_dlp.cookies import extract_cookies_from_browser

ORIGIN = "https://www.youtube.com"
UA = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"


class NotLoggedIn(RuntimeError):
    pass


def firefox_profile_path(name: str) -> str:
    for root in (Path.home() / ".config/mozilla/firefox", Path.home() / ".mozilla/firefox"):
        ini = configparser.ConfigParser()
        if not ini.read(root / "profiles.ini"):
            continue
        for section in ini.sections():
            if ini.get(section, "Name", fallback=None) == name:
                path = Path(ini.get(section, "Path"))
                if ini.get(section, "IsRelative", fallback="1") == "1":
                    path = root / path
                return str(path)
    raise RuntimeError(f"no Firefox profile named {name!r}: create it with `firefox -CreateProfile {name}`")


def load_cookies(browser: str = "firefox") -> httpx.Cookies:
    name, _, profile = browser.partition(":")
    jar = extract_cookies_from_browser(name, profile or None)
    cookies = httpx.Cookies()
    for c in jar:
        if c.domain.endswith("youtube.com") and not c.name.startswith("ST-"):
            cookies.set(c.name, c.value, domain=c.domain, path=c.path)
    return cookies


def _cookie(cookies: httpx.Cookies, name: str) -> str | None:
    for c in cookies.jar:
        if c.name == name and c.domain.endswith("youtube.com"):
            return c.value
    return None


def auth_header(cookies: httpx.Cookies) -> str:
    ts = str(int(time.time()))
    parts = []
    for scheme, name in (
        ("SAPISIDHASH", "SAPISID"),
        ("SAPISID1PHASH", "__Secure-1PAPISID"),
        ("SAPISID3PHASH", "__Secure-3PAPISID"),
    ):
        value = _cookie(cookies, name)
        if value:
            digest = hashlib.sha1(f"{ts} {value} {ORIGIN}".encode()).hexdigest()
            parts.append(f"{scheme} {ts}_{digest}")
    if not parts:
        raise NotLoggedIn("no SAPISID cookie: log into youtube.com in Firefox first")
    return " ".join(parts)


def fetch_ytcfg(client: httpx.Client) -> dict:
    html = client.get(f"{ORIGIN}/", headers={"User-Agent": UA}).text
    cfg = {}
    for m in re.finditer(r"ytcfg\.set\((\{.*?\})\);", html):
        try:
            cfg.update(json.loads(m.group(1)))
        except json.JSONDecodeError:
            pass
    if "INNERTUBE_CLIENT_VERSION" not in cfg:
        raise RuntimeError("could not read ytcfg from youtube.com")
    return cfg
