import argparse
import json
import os
import sys
from pathlib import Path
from typing import Callable

from rich.cells import cell_len
from rich.text import Text
from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Input, Label, OptionList, Static, TabbedContent, TabPane
from textual.widgets.option_list import Option

from . import queues
from .auth import firefox_profile_path
from .innertube import YouTube
from .parse import Item
from .player import Player
from .theme import load_theme as _load_theme, save_theme as _save_theme

CHANNEL_W = 22
TIME_W = 8


def fmt_time(seconds) -> str:
    if not isinstance(seconds, (int, float)):
        return "--:--"
    s = int(seconds)
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


class ItemTable(DataTable):
    BINDINGS = [
        Binding("left", "app.seek(-10)", "-10s", show=False),
        Binding("right", "app.seek(10)", "+10s", show=False),
        Binding("a", "enqueue", "Queue"),
        Binding("A", "play_next", "Play next"),
        Binding("l", "like", "Like"),
        Binding("L", "unlike", "Unlike", show=False),
        Binding("w", "watch_later", "Watch later"),
        Binding("p", "add_to_playlist", "Save to…"),
        Binding("g", "goto_channel", "Channel"),
        Binding("r", "refresh", "Refresh", show=False),
    ]

    def __init__(self, loader: Callable[[bool], list[Item]] | None = None, **kwargs):
        super().__init__(cursor_type="row", zebra_stripes=True, **kwargs)
        self.items: list[Item] = []
        self.loader = loader
        self.fetching = False
        self.exhausted = False
        self.playlist_id: str | None = None

    @property
    def current(self) -> Item | None:
        if 0 <= self.cursor_row < len(self.items):
            return self.items[self.cursor_row]
        return None

    def marker(self, index: int) -> str:
        return "✓ " if self.items[index].watched else "  "

    def render_rows(self) -> None:
        row = self.cursor_row
        title_w = max(20, self.size.width - CHANNEL_W - TIME_W - 6)
        self.clear(columns=True)
        self.add_column("Title", width=title_w)
        self.add_column("Channel", width=CHANNEL_W)
        self.add_column("Time", width=TIME_W)
        for i, item in enumerate(self.items):
            title = Text(self.marker(i) + item.title, no_wrap=True)
            title.truncate(title_w, overflow="ellipsis")
            channel = Text(item.channel, style="dim", no_wrap=True)
            channel.truncate(CHANNEL_W, overflow="ellipsis")
            length = "list" if item.kind == "playlist" else item.duration
            self.add_row(title, channel, Text(length, style="dim"))
        if self.items:
            self.move_cursor(row=min(row, len(self.items) - 1))

    def set_items(self, items: list[Item]) -> None:
        self.items = list(items)
        self.exhausted = False
        self.render_rows()
        self.move_cursor(row=0)

    def add_items(self, items: list[Item]) -> None:
        if not items:
            self.exhausted = True
            return
        seen = {i.set_video_id or i.id for i in self.items}
        self.items.extend(i for i in items if (i.set_video_id or i.id) not in seen)
        self.render_rows()

    def on_resize(self) -> None:
        self.render_rows()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if self.loader and not self.exhausted and event.cursor_row >= len(self.items) - 5:
            self.app.request_load(self, more=True)

    def action_enqueue(self) -> None:
        if self.current:
            self.app.enqueue(self.current)

    def action_play_next(self) -> None:
        if self.current:
            self.app.play_next(self.current)

    def action_like(self) -> None:
        if self.current:
            self.app.rate(self.current, like=True)

    def action_unlike(self) -> None:
        if self.current:
            self.app.rate(self.current, like=False)

    def action_watch_later(self) -> None:
        if self.current:
            self.app.save_to("WL", "Watch later", self.current)

    def action_add_to_playlist(self) -> None:
        if self.current and self.current.kind == "video":
            self.app.push_screen(AddToPlaylist(self.current))

    def action_goto_channel(self) -> None:
        if self.current:
            self.app.open_channel(self.current)

    def action_refresh(self) -> None:
        if self.loader:
            self.app.request_load(self)


class PlaylistTable(ItemTable):
    BINDINGS = [
        Binding("P", "play_all", "Play all"),
        Binding("x", "remove", "Remove from playlist"),
        Binding("escape,backspace", "back", "Back"),
    ]

    def action_play_all(self) -> None:
        self.app.play_playlist(self, 0)

    def action_remove(self) -> None:
        if self.current and self.playlist_id:
            self.app.remove_from_playlist(self, self.cursor_row)

    def action_back(self) -> None:
        self.app.show_library()


class QueueTable(ItemTable):
    BINDINGS = [
        Binding("d,delete", "remove", "Remove"),
        Binding("J", "move(1)", "Move down"),
        Binding("K", "move(-1)", "Move up"),
        Binding("s", "save", "Save queue"),
        Binding("o", "open", "Open queue"),
        Binding("c", "clear", "Clear", show=False),
    ]

    def marker(self, index: int) -> str:
        return "▶ " if index == self.app.pos else "  "

    def action_enqueue(self) -> None:
        pass

    def action_remove(self) -> None:
        if self.current:
            self.app.queue_remove(self.cursor_row)

    def action_move(self, delta: int) -> None:
        if self.current:
            self.app.queue_move(self.cursor_row, delta)

    def action_save(self) -> None:
        self.app.save_queue()

    def action_open(self) -> None:
        self.app.open_queue()

    def action_clear(self) -> None:
        self.app.queue_clear()


class SearchInput(Input):
    BINDINGS = [Binding("escape,down", "results", "Results", show=False)]

    def action_results(self) -> None:
        self.app.query_one("#search-table").focus()


class Prompt(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, question: str, value: str = ""):
        super().__init__()
        self.question = question
        self.value = value

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.question)
            yield Input(value=self.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class Pick(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, question: str, choices: list[str]):
        super().__init__()
        self.question = question
        self.choices = choices

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.question)
            yield OptionList(*self.choices)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.choices[event.option_index])

    def action_cancel(self) -> None:
        self.dismiss(None)


class AddToPlaylist(ModalScreen[None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    NEW = "__new__"

    def __init__(self, item: Item):
        super().__init__()
        self.item = item
        self.options: dict[str, tuple[str, bool]] = {}

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(Text(f"Save “{self.item.title}” to… (✓ = already in, select to toggle)", no_wrap=True))
            yield OptionList(Option("loading…", disabled=True))

    def on_mount(self) -> None:
        self.fetch()

    @work(thread=True)
    def fetch(self) -> None:
        try:
            opts = self.app.yt.my_playlists(self.item.id)
        except Exception as e:
            self.app.call_from_thread(self.app.error, e)
            self.app.call_from_thread(self.dismiss)
            return
        self.app.call_from_thread(self.show, opts)

    def show(self, opts: list[tuple[str, str, bool]]) -> None:
        ol = self.query_one(OptionList)
        ol.clear_options()
        for pid, title, contained in opts:
            self.options[pid] = (title, contained)
            ol.add_option(Option(("✓ " if contained else "  ") + title, id=pid))
        ol.add_option(Option("+ New playlist…", id=self.NEW))
        ol.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        pid = event.option.id
        if pid == self.NEW:
            def created(name: str | None) -> None:
                if name:
                    self.app.create_playlist(name, self.item)
                self.dismiss()

            self.app.push_screen(Prompt("New private playlist name:"), created)
            return
        title, contained = self.options[pid]
        if contained:
            self.app.unsave_from(pid, title, self.item)
        else:
            self.app.save_to(pid, title, self.item)
        self.dismiss()

    def action_cancel(self) -> None:
        self.dismiss()


class Bar(Static, can_focus=True):
    """A clickable horizontal bar (value 0..1) used for the seek and volume sliders."""

    def __init__(self, on_set: Callable[[float], None], **kwargs):
        super().__init__(**kwargs)
        self.value = 0.0
        self.on_set = on_set

    def set_value(self, value: float) -> None:
        value = max(0.0, min(1.0, value))
        if value != self.value:
            self.value = value
            self.refresh()

    def render(self) -> Text:
        width = max(1, self.size.width)
        pos = min(width - 1, int(self.value * width))
        bar = Text()
        bar.append("─" * pos, style="bold")
        bar.append("●", style="bold")
        bar.append("─" * max(0, width - pos - 1), style="dim")
        return bar

    def on_click(self, event: events.Click) -> None:
        width = max(1, self.size.width)
        self.on_set(max(0.0, min(1.0, event.x / max(1, width - 1))))


class NowPlaying(Static):
    """Now-playing status bar; click to expand the player panel."""

    def on_click(self) -> None:
        self.app.toggle_player_panel()


class MpvChanged(Message):
    def __init__(self, name: str, value: object):
        super().__init__()
        self.name = name
        self.value = value


class YtnvApp(App):
    TITLE = "ytnv"
    CSS = """
    TabbedContent { height: 1fr; }
    TabPane { height: 1fr; padding: 0; }
    ItemTable { height: 1fr; }
    #np { height: 1; background: $boost; padding: 0 1; }
    #pltitle { height: 1; padding: 0 1; color: $accent; }
    #search-input { margin: 0 0 1 0; }
    .dialog { width: 80%; max-width: 100; height: auto; max-height: 80%; padding: 1 2; background: $panel; border: round $accent; }
    Prompt, Pick, AddToPlaylist { align: center middle; }
    .dialog OptionList { height: auto; max-height: 24; }
    #player-panel { height: 5; background: $panel; padding: 0 1; display: none; }
    #player-panel Bar { height: 1; }
    #seek-bar { margin: 1 0 0 0; }
    #player-controls { height: 3; align: left middle; }
    #player-controls Button { min-width: 5; height: 3; margin: 0 1 0 0; }
    #vol-label { width: auto; padding: 0 1; }
    #vol-bar { width: 14; }
    """
    BINDINGS = [
        Binding("space", "toggle_pause", "Pause"),
        Binding("n", "next", "Next"),
        Binding("b", "prev", "Prev"),
        Binding("v", "toggle_video", "Video"),
        Binding("plus,equals_sign", "volume(5)", "Vol+", show=False),
        Binding("minus", "volume(-5)", "Vol-", show=False),
        Binding("slash", "search", "Search"),
        Binding("1", "tab('home')", "Home", show=False),
        Binding("2", "tab('subs')", "Subs", show=False),
        Binding("3", "tab('search')", "Search", show=False),
        Binding("4", "tab('library')", "Library", show=False),
        Binding("5", "tab('queue')", "Queue", show=False),
        Binding("q", "quit", "Quit"),
        Binding("t", "toggle_theme", "Theme", show=False),
    ]

    def __init__(self, browser: str, play_cookies: bool):
        super().__init__()
        self.browser = browser
        self.play_cookies = play_cookies
        self.yt: YouTube | None = None
        self.player: Player | None = None
        self.queue: list[Item] = []
        self.pos = -1
        self.pl_title = ""
        self.theme_name = "tokyo-night"

    def compose(self) -> ComposeResult:
        with TabbedContent(initial="home"):
            with TabPane("1 Home", id="home"):
                yield ItemTable(id="home-table")
            with TabPane("2 Subscriptions", id="subs"):
                yield ItemTable(id="subs-table")
            with TabPane("3 Search", id="search"):
                yield SearchInput(placeholder="Search YouTube…", id="search-input")
                yield ItemTable(id="search-table")
            with TabPane("4 Library", id="library"):
                yield ItemTable(id="lib-table")
                yield Label("", id="pltitle")
                yield PlaylistTable(id="pl-table")
            with TabPane("5 Queue", id="queue"):
                yield QueueTable(id="queue-table")
        with Vertical(id="player-panel"):
            yield Bar(self.seek_to, id="seek-bar")
            with Horizontal(id="player-controls"):
                yield Button("⏮", id="pp-prev")
                yield Button("«10s", id="pp-back")
                yield Button("▶", id="pp-play")
                yield Button("10s»", id="pp-fwd")
                yield Button("⏭", id="pp-next")
                yield Button("♥ Like", id="pp-like")
                yield Button("+ Save to…", id="pp-save")
                yield Label("Vol", id="vol-label")
                yield Bar(self.set_volume_frac, id="vol-bar")
        yield NowPlaying("starting…", id="np")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#pltitle").display = False
        self.query_one("#pl-table").display = False
        self.player = Player(
            on_change=lambda n, v: self.post_message(MpvChanged(n, v)),
            cookies_browser=self.browser if self.play_cookies else None,
        )
        # Load saved theme
        self.load_theme()
        restored = queues.load(queues.CURRENT)
        for item in restored:
            self.queue.append(item)
            self.player.append(item.url)
        self.refresh_queue()
        self.set_interval(0.5, self.update_np)
        self.connect()

    @work(thread=True)
    def connect(self) -> None:
        try:
            yt = YouTube(self.browser)
            name = yt.account_name()
        except Exception as e:
            self.call_from_thread(self.error, e)
            return
        self.call_from_thread(self.connected, yt, name)

    def connected(self, yt: YouTube, name: str | None) -> None:
        self.yt = yt
        self.sub_title = name or "not logged in"
        tables = {
            "#home-table": yt.home,
            "#subs-table": yt.subscriptions,
            "#lib-table": lambda more: [] if more else yt.library_playlists(),
        }
        for sel, loader in tables.items():
            table = self.query_one(sel, ItemTable)
            table.loader = loader
            self.request_load(table)
        self.query_one("#home-table").focus()

    def error(self, e: Exception) -> None:
        self.notify(f"{type(e).__name__}: {e}", severity="error", timeout=8)

    def request_load(self, table: ItemTable, more: bool = False) -> None:
        if table.fetching or not table.loader or not self.yt:
            return
        table.fetching = True
        self.load(table, more)

    @work(thread=True)
    def load(self, table: ItemTable, more: bool) -> None:
        try:
            items = table.loader(more)
        except Exception as e:
            self.call_from_thread(self.error, e)
            return
        finally:
            table.fetching = False
        self.call_from_thread(table.add_items if more else table.set_items, items)

    def on_mpv_changed(self, msg: MpvChanged) -> None:
        if msg.name == "playlist-pos":
            self.pos = msg.value if isinstance(msg.value, int) else -1
            self.refresh_queue()
        elif msg.name == "event:end-file" and msg.value.get("reason") == "error":
            self.notify(f"playback failed: {msg.value.get('file_error', 'unknown error')}", severity="error")

    def update_np(self) -> None:
        if not self.player or not self.is_running:
            return
        st = self.player.state
        paused = bool(st.get("pause"))
        if 0 <= self.pos < len(self.queue):
            item = self.queue[self.pos]
            icon = "⏸" if paused else "▶"
            loading = " (loading…)" if st.get("time-pos") is None else ""
            now = f"{icon} {item.title} — {item.channel}{loading}"
            times = f"{fmt_time(st.get('time-pos'))} / {fmt_time(st.get('duration'))}"
        else:
            now, times = "■ nothing playing", ""
        mode = "video" if self.player.video else "audio"
        vol = st.get("volume")
        vol_text = f"vol {int(vol)}" if isinstance(vol, (int, float)) else ""
        right = f"  {times}  [{mode}] {vol_text}  queue {self.pos + 1}/{len(self.queue)}"
        width = self.query_one("#np").size.width - 2
        text = Text(now, no_wrap=True)
        text.truncate(max(10, width - cell_len(right)), overflow="ellipsis")
        text.append(right, style="dim")
        self.query_one("#np", Static).update(text)

        pos_t, dur = st.get("time-pos"), st.get("duration")
        self.query_one("#seek-bar", Bar).set_value(
            pos_t / dur if isinstance(pos_t, (int, float)) and isinstance(dur, (int, float)) and dur > 0 else 0.0
        )
        self.query_one("#vol-bar", Bar).set_value((vol / 100) if isinstance(vol, (int, float)) else 0.0)
        self.query_one("#pp-play", Button).label = "⏸" if paused else "▶"

    def toggle_player_panel(self) -> None:
        panel = self.query_one("#player-panel")
        panel.display = not panel.display

    def seek_to(self, fraction: float) -> None:
        duration = self.player.state.get("duration")
        if isinstance(duration, (int, float)) and duration > 0:
            self.player.seek_to(fraction * duration)

    def set_volume_frac(self, fraction: float) -> None:
        self.player.set_volume(fraction * 100)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "pp-play":
            self.action_toggle_pause()
        elif bid == "pp-next":
            self.action_next()
        elif bid == "pp-prev":
            self.action_prev()
        elif bid == "pp-back":
            self.action_seek(-10)
        elif bid == "pp-fwd":
            self.action_seek(10)
        elif bid == "pp-like" and 0 <= self.pos < len(self.queue):
            self.rate(self.queue[self.pos], like=True)
        elif bid == "pp-save" and 0 <= self.pos < len(self.queue):
            self.push_screen(AddToPlaylist(self.queue[self.pos]))

    def refresh_queue(self) -> None:
        table = self.query_one("#queue-table", QueueTable)
        table.items = self.queue
        table.render_rows()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        table = event.data_table
        if not isinstance(table, ItemTable) or not table.current:
            return
        item = table.current
        if isinstance(table, QueueTable):
            self.player.play_index(event.cursor_row)
        elif item.kind == "playlist":
            self.open_playlist(item)
        elif isinstance(table, PlaylistTable):
            self.play_playlist(table, event.cursor_row)
        else:
            self.play_now(item)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "search-input" or not event.value.strip() or not self.yt:
            return
        query = event.value.strip()
        table = self.query_one("#search-table", ItemTable)
        table.loader = lambda more: self.yt.search(query, more)
        self.request_load(table)
        self.call_after_refresh(table.focus)

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        pane = event.pane.id
        if pane == "search":
            self.query_one("#search-input", Input).focus()
        elif pane == "library":
            pl = self.query_one("#pl-table")
            (pl if pl.display else self.query_one("#lib-table")).focus()
        else:
            self.query_one(f"#{pane}-table").focus()

    def play_now(self, item: Item) -> None:
        i = self.pos + 1 if self.pos >= 0 else len(self.queue)
        self.queue.insert(i, item)
        self.player.command("loadfile", item.url, "insert-at-play", i)
        self.refresh_queue()

    def play_next(self, item: Item) -> None:
        if item.kind == "playlist":
            self.notify("open the playlist and use P to play it")
            return
        i = self.pos + 1 if self.pos >= 0 else 0
        self.queue.insert(i, item)
        self.player.command("loadfile", item.url, "insert-at", i)
        self.refresh_queue()
        self.notify(f"Plays next: {item.title}")

    def enqueue(self, item: Item) -> None:
        if item.kind == "playlist":
            self.notify("open the playlist and use a on each video, or P to play it")
            return
        was_idle = self.pos < 0 and not self.queue
        self.queue.append(item)
        self.player.command("loadfile", item.url, "append-play" if was_idle else "append")
        self.refresh_queue()
        self.notify(f"Queued: {item.title}")

    def set_queue(self, items: list[Item], start: int = 0) -> None:
        self.queue = [i for i in items if i.kind == "video"]
        self.player.replace_all([i.url for i in self.queue], start)
        self.refresh_queue()

    def play_playlist(self, table: ItemTable, start: int) -> None:
        self.set_queue(table.items, start)
        self.notify(f"Playing {len(table.items)} videos from {self.pl_title}")

    def queue_remove(self, i: int) -> None:
        self.queue.pop(i)
        self.player.remove(i)
        self.refresh_queue()

    def queue_move(self, i: int, delta: int) -> None:
        j = i + delta
        if not 0 <= j < len(self.queue):
            return
        self.queue.insert(j, self.queue.pop(i))
        self.player.move(i, j + 1 if j > i else j)
        table = self.query_one("#queue-table", QueueTable)
        self.refresh_queue()
        table.move_cursor(row=j)

    def queue_clear(self) -> None:
        self.queue = []
        self.player.clear()
        self.refresh_queue()

    def save_queue(self) -> None:
        if not self.queue:
            self.notify("queue is empty")
            return

        def done(name: str | None) -> None:
            if name:
                queues.save(name, self.queue)
                self.notify(f"Saved queue “{name}” ({len(self.queue)} videos)")

        self.push_screen(Prompt("Save queue as:"), done)

    def open_queue(self) -> None:
        names = queues.names()
        if not names:
            self.notify("no saved queues yet: press s to save one")
            return

        def done(name: str | None) -> None:
            if name:
                self.set_queue(queues.load(name))
                self.notify(f"Loaded queue “{name}”")

        self.push_screen(Pick("Open saved queue:", names), done)

    def open_playlist(self, item: Item) -> None:
        self._show_sub_table(item.title, item.id, lambda more: self.yt.playlist(item.id, more))

    def open_channel(self, item: Item) -> None:
        if not item.channel_id:
            self.notify("no channel info for this item")
            return
        self._show_sub_table(item.channel, None, lambda more: self.yt.channel(item.channel_id, more))

    def _show_sub_table(self, title: str, playlist_id: str | None, loader: Callable[[bool], list[Item]]) -> None:
        table = self.query_one("#pl-table", PlaylistTable)
        table.playlist_id = playlist_id
        table.loader = loader
        table.set_items([])
        self.pl_title = title
        self.query_one("#pltitle", Label).update(title)
        self.query_one("#pltitle").display = True
        self.query_one("#lib-table").display = False
        table.display = True
        self.query_one(TabbedContent).active = "library"
        self.call_after_refresh(table.focus)
        self.request_load(table)

    def show_library(self) -> None:
        self.query_one("#pltitle").display = False
        self.query_one("#pl-table").display = False
        lib = self.query_one("#lib-table")
        lib.display = True
        self.call_after_refresh(lib.focus)

    @work(thread=True)
    def rate(self, item: Item, like: bool) -> None:
        try:
            (self.yt.like if like else self.yt.unlike)(item.id)
        except Exception as e:
            self.call_from_thread(self.error, e)
            return
        self.call_from_thread(self.notify, f"{'Liked' if like else 'Removed like'}: {item.title}")

    @work(thread=True)
    def save_to(self, playlist_id: str, title: str, item: Item) -> None:
        try:
            self.yt.add_to_playlist(playlist_id, item.id)
        except Exception as e:
            self.call_from_thread(self.error, e)
            return
        self.call_from_thread(self.notify, f"Saved to {title}: {item.title}")

    @work(thread=True)
    def unsave_from(self, playlist_id: str, title: str, item: Item) -> None:
        try:
            self.yt.remove_from_playlist(playlist_id, item.id)
        except Exception as e:
            self.call_from_thread(self.error, e)
            return
        self.call_from_thread(self.notify, f"Removed from {title}: {item.title}")

    @work(thread=True)
    def create_playlist(self, name: str, item: Item) -> None:
        try:
            self.yt.create_playlist(name, item.id)
        except Exception as e:
            self.call_from_thread(self.error, e)
            return
        self.call_from_thread(self.notify, f"Created playlist {name} with: {item.title}")
        self.call_from_thread(self.request_load, self.query_one("#lib-table", ItemTable))

    def remove_from_playlist(self, table: PlaylistTable, row: int) -> None:
        item = table.items.pop(row)
        table.render_rows()
        self.unsave_from(table.playlist_id, self.pl_title, item)

    def action_toggle_pause(self) -> None:
        self.player.toggle_pause()

    def action_seek(self, seconds: int) -> None:
        self.player.seek(seconds)

    def action_next(self) -> None:
        self.player.next()

    def action_prev(self) -> None:
        self.player.prev()

    def action_volume(self, delta: int) -> None:
        self.player.volume(delta)

    @work(thread=True)
    def action_toggle_video(self) -> None:
        video = self.player.toggle_video()
        self.call_from_thread(self.notify, "Video on (mpv window)" if video else "Audio only")

    def action_search(self) -> None:
        self.query_one(TabbedContent).active = "search"
        self.query_one("#search-input", Input).focus()

    def action_tab(self, tab: str) -> None:
        self.query_one(TabbedContent).active = tab

    def load_theme(self) -> None:
        """Load saved theme from configuration file"""
        saved = _load_theme()
        if saved in self.available_themes:
            self.theme_name = saved
            self.theme = saved
        else:
            self.theme_name = "tokyo-night"
            self.theme = "tokyo-night"

    def on_unmount(self) -> None:
        queues.save(queues.CURRENT, self.queue)
        if self.player:
            self.player.quit()
        # Save current theme
        _save_theme(self.theme_name)

    def action_toggle_theme(self) -> None:
        """Cycle through the available themes"""
        themes = list(self.available_themes)
        current_index = themes.index(self.theme_name) if self.theme_name in themes else 0
        next_index = (current_index + 1) % len(themes)
        self.theme_name = themes[next_index]
        self.theme = self.theme_name
        self.notify(f"Theme changed to {self.theme_name}")


def check(browser: str) -> int:
    yt = YouTube(browser)
    print("account:", yt.account_name() or "NOT LOGGED IN")
    for item in yt.home()[:10]:
        print(f"  {item.duration:>8}  {item.title}  — {item.channel}")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(prog="ytnv", description="Titles-only YouTube client (audio-first, no ads)")
    ap.add_argument("--browser", default="firefox", help="browser to read YouTube login cookies from")
    ap.add_argument(
        "--profile",
        default=os.environ.get("YTNV_PROFILE"),
        help="Firefox profile name to take the login from (default: $YTNV_PROFILE, else Firefox's default profile)",
    )
    ap.add_argument("--play-cookies", action="store_true", help="pass cookies to yt-dlp too (age-restricted/members videos; ~1s slower start)")
    ap.add_argument("--check", action="store_true", help="print account name and 10 homepage titles, then exit")
    ap.add_argument("--theme", default=None, help="Set theme (e.g. tokyo-night, nord, gruvbox, dracula)")
    args = ap.parse_args()
    if args.profile:
        args.browser = f"{args.browser}:{firefox_profile_path(args.profile)}"
    if args.check:
        sys.exit(check(args.browser))
    app = YtnvApp(args.browser, args.play_cookies)
    if args.theme and args.theme in app.available_themes:
        app.theme_name = args.theme
    app.run()