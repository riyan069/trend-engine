"""Fast checks of the parts that decide quality. No keys or internet needed: python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import ai, captions, edit, evergreen, main, memory, real, sound, story, util, voice  # noqa: E402


class Script(unittest.TestCase):
    good = {"scenes": [{"narration": "হাঁসের পেট কাটতেই বেরিয়ে এলো আসল সোনা, সবাই তো অবাক হয়ে গেল।", "shots": ["a", "b", "c"]}] * 5}

    def test_good_script_passes(self):
        self.assertEqual(story.problems(self.good), ["the first sentence is too long: at most 9 words"])

    def test_filler_and_latin_are_found(self):
        found = " ".join(story.problems({"scenes": [{"narration": "Fulham লড়াই জমজমাট হবে, কমেন্টে জানান", "shots": ["a"]}]}))
        for word in ("জমজমাট", "Fulham", "scenes", "shots"):
            self.assertIn(word, found)

    def test_format_never_repeats_the_last_two(self):
        videos = {str(i): {"created": f"2026-12-2{i}", "format": f} for i, f in enumerate(["myth", "twist", "scale"])}
        self.assertFalse({story.pick_format(videos) for _ in range(200)} & {"twist", "scale"})


class Topics(unittest.TestCase):
    def test_match_previews_sink(self):
        self.assertLess(ai.adjust_score({"topic": "Fulham vs Brighton Clash", "angle": "form guide", "score": 98})["score"], 45)

    def test_real_results_do_not_sink(self):
        self.assertGreater(ai.adjust_score({"topic": "Bangladesh vs India", "angle": "how they won 3-1", "score": 80})["score"], 75)

    def test_unusual_articles_are_read_and_filtered(self):
        rows = evergreen.parse_list("|-\n| '''[[Snail racing]]'''\n| Ready, steady, [[slow|slow]]!\n|-\n| [[Some murder]]\n| Sad.\n")
        self.assertEqual(rows, [("Snail racing", "Ready, steady, slow!")])


class Timing(unittest.TestCase):
    def test_words_follow_the_pause(self):
        w = captions.align("এক দুই তিন। চার পাঁচ", 4.0, [(1.8, 2.2)])
        self.assertAlmostEqual(w[2]["end"], 1.8, places=1)
        self.assertAlmostEqual(w[3]["start"], 2.2, places=1)
        self.assertTrue(all(a["end"] <= b["start"] + .01 for a, b in zip(w, w[1:])))

    def test_scene_pauses_are_chosen_in_order(self):
        points = voice._cut_points(12, [1, 1, 1], [(1, 1.1), (4, 4.6), (6, 6.1), (8, 8.6)])
        self.assertEqual([round(p, 1) for p in points], [4.3, 8.3])

    def test_cuts_are_fast_and_complete(self):
        spans = edit.cut_times(6.0, [], first=True)
        self.assertEqual((spans[0][0], spans[-1][1]), (0.0, 6.0))
        self.assertLess(max(b - a for a, b in spans), 2.3)
        self.assertEqual(sum(edit.frame_grid(spans, 1.234)), round(7.234 * 30) - round(1.234 * 30))

    def test_dark_moments_are_never_shown(self):
        frames = [{"t": i / 4, "light": 5 if i < 8 else 90, "move": 4, "x": .5, "cut": False} for i in range(24)]
        self.assertTrue(all(start >= 2 for start, _ in edit.windows(frames, 1.5, 6)))


class Sound(unittest.TestCase):
    def test_every_video_has_its_own_music(self):
        a, b = sound.music(3, "hype", "one"), sound.music(3, "hype", "two")
        self.assertEqual(len(a), 3 * sound.SR)
        self.assertFalse((a == b).all())
        self.assertTrue((a == sound.music(3, "hype", "one")).all())


class State(unittest.TestCase):
    def test_used_clips_are_remembered(self):
        memory.remember(["pb1", None])
        self.assertIn("pb1", memory.recent())

    def test_keys_never_reach_the_public_log(self):
        os.environ["PIXABAY_API_KEY"] = "secret-value-123456"
        util.log("t", "failed: /api/?key=secret-value-123456", url="x=secret-value-123456")
        self.assertNotIn("secret-value", str(util._events[-1]))

    def test_trend_without_topic_is_ignored(self):
        self.assertIn('c.get("topic")]', Path(main.__file__).read_text(encoding="utf-8"))


class Answers(unittest.TestCase):
    def test_broken_escapes_do_not_lose_the_video(self):
        self.assertEqual(ai.parse_json('{"a": "x\\\\u09 y", "b": "\\\\u0995\\\\n"}'.replace("\\\\", "\\")), {"a": "x09 y", "b": "ক\n"})
        self.assertEqual(ai.parse_json(r'{"a": "c\\d \"q\""}'), {"a": 'c\\d "q"'})


class RealClips(unittest.TestCase):
    def test_only_footage_we_may_use(self):
        ok = real.usable
        self.assertEqual(ok("Tornado near road", "", "CC BY 4.0", "someone", 20), "")
        self.assertEqual(ok("Tornado near road", "", "Public domain", "National Weather Service", 20), "")
        self.assertEqual(ok("Tornado near road", "", "Public domain", "unknown", 20), "not sure it is really free")
        self.assertEqual(ok("Tornado near road", "", "All rights reserved", "TV", 20), "licence")
        self.assertEqual(ok("Ring camera video of a tornado", "", "CC0", "x", 20), "not a real event")
        self.assertEqual(ok("Speech of the president", "", "CC0", "x", 20), "politics")
        self.assertEqual(ok("Missile hits a depot", "", "CC BY 4.0", "x", 20), "war")
        self.assertEqual(ok("Chimney demolition", "", "CC BY 4.0", "x", 20), "")

    def test_a_shot_never_runs_past_the_clip(self):
        clip = {"secs": 5.2}
        for start in (0, 3, 5):
            for speed in (1, .5):
                for length in (1.5, 4, 9):
                    a, v = real.plan_shot(clip, start, speed, length)
                    self.assertGreaterEqual(a, 0)
                    self.assertLessEqual(a + length * v, 5.2)

    def test_script_must_follow_the_footage(self):
        clips = [{"id": "a", "secs": 10}]
        sc = [{"clip": "a", "start": i, "narration": "একটা দুটো তিনটে চারটে পাঁচটা ছয়টা সাতটা।"} for i in range(8)]
        self.assertEqual(real.check({"scenes": sc}, clips), [])
        looks = [{**x, "narration": "দেখুন একটা দুটো তিনটে চারটে পাঁচটা ছয়টা"} for x in sc]
        found = " ".join(real.check({"scenes": looks}, clips))
        self.assertIn("too often", found)
        self.assertIn("not finished", found)
        sc[4] = {"clip": "b", "start": 1, "narration": "Tornado এলো"}
        sc[6] = {**sc[6], "start": 44}
        found = " ".join(real.check({"scenes": sc}, clips))
        for word in ("clip id b", "scene 7", "Tornado"):
            self.assertIn(word, found)


if __name__ == "__main__":
    unittest.main()
