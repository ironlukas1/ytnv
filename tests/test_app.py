import unittest
from unittest.mock import patch

from ytnv.app import YtnvApp
from ytnv.parse import Item


class AppTests(unittest.IsolatedAsyncioTestCase):
    async def test_theme_and_queue_shortcuts(self):
        first, second = Item("one", "One"), Item("two", "Two")
        with (
            patch("ytnv.app.YouTube") as youtube,
            patch("ytnv.app.Player") as player,
            patch("ytnv.app.queues.load", return_value=[]),
            patch("ytnv.app.queues.save"),
            patch("ytnv.app._load_theme", return_value="tokyo-night"),
            patch("ytnv.app._save_theme") as save_theme,
        ):
            yt = youtube.return_value
            yt.account_name.return_value = "Demo"
            yt.home.side_effect = lambda more: [] if more else [first, second]
            yt.subscriptions.return_value = []
            yt.library_playlists.return_value = []
            player.return_value.state = {}
            app = YtnvApp("firefox", False, theme="nord")
            async with app.run_test() as pilot:
                await app.workers.wait_for_complete()
                await pilot.pause()
                self.assertEqual(app.theme, "nord")
                await pilot.press("a", "down", "a", "5", "J")
                self.assertEqual(app.queue, [second, first])
                player.return_value.move.assert_called_once_with(0, 2)
            save_theme.assert_called_once_with("nord")
