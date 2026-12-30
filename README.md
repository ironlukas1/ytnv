# ytnv

**Browse YouTube by title in your terminal, play audio in mpv, and press `v` when you need the picture.**

For a podcast, a mix, or a conference talk, a title, channel, and running time are
usually enough. Scan your Home feed or subscriptions without thumbnails, queue
a few videos, and keep working. If the speaker says “as you can see on this
slide,” switch to video at your current position.

![ytnv Home tab with titles, channels, running times, and keyboard shortcuts](docs/demo.svg)

*The real Textual interface with an offline sample feed. Playback is idle.*

## Requirements

- Linux, Python **3.12+**, and Git for the installs below.
- [mpv **0.38+**](https://github.com/mpv-player/mpv/blob/v0.38.0/DOCS/man/input.rst#list-of-input-commands)
  and a current [yt-dlp](https://github.com/yt-dlp/yt-dlp#dependencies) on `PATH`.
  mpv needs the standalone `yt-dlp` command even though ytnv installs the Python
  library for cookie access. For full YouTube support, use a yt-dlp build with
  `yt-dlp-ejs` and a supported JavaScript runtime such as Deno.
- A local browser profile signed in to YouTube. Firefox is the default.

## Install

Once the requirements are on your `PATH`, choose one method. If you need the
standalone yt-dlp command, `uv tool install 'yt-dlp[default]'` provides it.

**With [uv](https://docs.astral.sh/uv/)**

```sh
uv tool install git+https://github.com/ironlukas1/ytnv.git
ytnv
```

**With [pipx](https://pipx.pypa.io/) running Python 3.12+**

```sh
pipx install git+https://github.com/ironlukas1/ytnv.git
ytnv
```

**From source with locked dependencies**

```sh
git clone https://github.com/ironlukas1/ytnv.git
cd ytnv
uv sync --locked
uv run ytnv
```

## Keys

Press `/`, type a search, and hit `Enter`. Use `↑` and `↓` to pick a result.
Press `Enter` to play it or `a` to add it to the queue. An empty queue starts
playing as soon as you add the first video.

| Where | Keys | Action |
| --- | --- | --- |
| Navigation | `1` / `2` / `3` / `4` / `5` | Home / Subscriptions / Search / Library / Queue |
| Navigation | `/` · `Esc` or `↓` in the search box | Focus search · return to results |
| Lists | `Enter` · `g` · `r` | Play selection or open playlist · open channel · reload list |
| Playback | `Space` · `n` / `b` · `←` / `→` | Pause or resume · next / previous · seek 10 seconds |
| Playback | `+` or `=` / `-` · `v` | Raise / lower volume by 5 · toggle the mpv video window |
| Videos | `a` / `A` | Append to queue / play next |
| YouTube account | `l` / `L` · `w` | Like / unlike · add to Watch Later |
| YouTube account | `p` | Add to or remove from a playlist, or create a private playlist |
| Open playlist | `P` · `x` | Play loaded videos from the start · remove selection from playlist |
| Playlist or channel | `Esc` or `Backspace` | Return to Library |
| Queue | `J` / `K` · `d` or `Delete` · `c` | Move down / up · remove item · clear queue |
| Queue | `s` / `o` | Save / open a named local queue |
| App | `t` · `q` | Cycle themes · quit |

Click the now-playing line to show the seek bar, volume slider, and player controls.
Playing a playlist replaces the queue with its loaded videos. Scroll down to load more.

## Account and settings

ytnv uses yt-dlp to read browser cookies and talks to YouTube's internal
InnerTube API. YouTube can change that API. Likes and playlist edits affect
your signed-in account. Local queues are shared across profiles.

- `ytnv --check` prints your account and up to ten Home titles, then exits without
  starting mpv. Keep that output private.
- `ytnv --profile work` selects a Firefox profile by name. Set `YTNV_PROFILE`
  to make it the default. Otherwise yt-dlp chooses the Firefox cookie database.
- `ytnv --browser chromium` selects another browser supported by yt-dlp.
  Leave `--profile` and `YTNV_PROFILE` unset for non-Firefox browsers.
- `ytnv --play-cookies` also tells mpv's yt-dlp to use browser cookies for
  playback, for example when a video requires membership. By default ytnv
  only requests cookies for the account API.
- `ytnv --theme nord` selects a theme. The default is `tokyo-night`.

On exit, ytnv saves the theme in `~/.config/ytnv/theme.json` and the current
queue in `$XDG_DATA_HOME/ytnv/queues.json` (default `~/.local/share/ytnv/queues.json`).
mpv logs to `$XDG_STATE_HOME/ytnv/mpv.log` (default `~/.local/state/ytnv/mpv.log`).
Review logs for private URLs and account details before sharing them.

## Development

Run `uv run --locked python -m unittest discover -s tests -v` for offline tests.
They need no browser profile, YouTube connection, or mpv process.

[MIT license](LICENSE)
