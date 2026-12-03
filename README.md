# ytnv

**YouTube for people who only wanted the audio.** A terminal app: titles only, audio
first, no ads, no thumbnails yelling at you.

I listen to YouTube far more than I watch it: podcasts, talks, music. ytnv shows your
real YouTube home feed, subscriptions, playlists and search as plain lists in the
terminal and plays audio through mpv. Press `v` when you do want the video.

## Features

- **Your account, not a scraper's guess**: home feed, subscriptions, Watch Later,
  playlists, likes. Login comes from a Firefox profile's cookies (pick a separate
  profile for a second account with `--profile`)
- **Audio first**: mpv plays `bestaudio`; `v` toggles video up to 1080p
- **Queue**: add, play next, reorder (`J` / `K`), save and reopen named queues; survives restarts
- **Library actions**: like, Watch Later, save to playlist, jump to a channel
- **Keyboard only**: `/` search, `space` pause, `n` / `b` next / previous, `←` / `→` seek
  10 s, `1`–`5` switch tabs
- **Themes**: Tokyo Night, Nord, Gruvbox, Dracula, …

## Install

Needs Python 3.14+, [uv](https://docs.astral.sh/uv/), `mpv`, and Firefox logged in to YouTube.

```bash
uv tool install git+https://github.com/ironlukas1/ytnv
ytnv --check            # prints your account name and 10 home-feed titles
ytnv                    # start
ytnv --profile second   # use another Firefox profile's account
```

## How it works

| file | what |
|---|---|
| [`innertube.py`](src/ytnv/innertube.py) | talks to YouTube's internal InnerTube API with your session (the same API the website uses) |
| [`auth.py`](src/ytnv/auth.py) | reads cookies from Firefox via yt-dlp and builds the SAPISID authorization header |
| [`parse.py`](src/ytnv/parse.py) | turns InnerTube's deeply nested JSON into flat items |
| [`player.py`](src/ytnv/player.py) | drives mpv over its JSON IPC socket |
| [`app.py`](src/ytnv/app.py) | the Textual UI |

## Stack

Python · Textual · httpx · yt-dlp · mpv
