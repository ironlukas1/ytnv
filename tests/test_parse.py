import unittest

from ytnv.parse import Item, items


class FeedTests(unittest.TestCase):
    def test_skip_promotions_and_merge_duplicate_videos(self):
        video = {
            "videoId": "talk",
            "title": {"runs": [{"text": "Building "}, {"text": "a shell"}]},
            "ownerText": {"simpleText": "Systems Club"},
            "thumbnailOverlays": [
                {"thumbnailOverlayTimeStatusRenderer": {"text": {"simpleText": "1:03:07"}}},
                {"thumbnailOverlayResumePlaybackRenderer": {"percentDurationWatched": 50}},
            ],
        }
        feed = {
            "contents": [
                {"adSlotRenderer": {"videoRenderer": {**video, "videoId": "ad"}}},
                {"videoRenderer": video},
                {"videoRenderer": video},
            ]
        }
        self.assertEqual(items(feed), [Item("talk", "Building a shell", "Systems Club", "1:03:07", watched=True)])

    def test_playlist_can_contain_the_same_video_twice(self):
        entries = [
            {"playlistVideoRenderer": {"videoId": "talk", "title": "A talk", "setVideoId": entry}}
            for entry in ("first", "second", "second")
        ]
        self.assertEqual([item.set_video_id for item in items(entries)], ["first", "second"])
