"""Offline regression tests. No credentials, photos, downloads or ElevenLabs credits."""

import base64
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import build
import stadium
from stadium_audio import SPF, narration
from stadium_check import validate


def sample(name="demo"):
    script = stadium.ROOT / "examples" / "stadium" / f"{name}.json"
    return stadium.settings(json.loads(script.read_text(encoding="utf-8")))


def fake_response(text):
    """Return one second of PCM silence per 25 characters and character-level alignment."""
    times = [i / 25 for i in range(len(text) + 1)]
    sound = io.BytesIO()
    with wave.open(sound, "wb") as w:
        w.setparams((1, 2, build.SR, 0, "NONE", ""))
        w.writeframes(b"\x00\x00" * round((times[-1] + 0.5) * build.SR))
    return io.BytesIO(
        json.dumps(
            {
                "audio_base64": base64.b64encode(sound.getvalue()).decode(),
                "alignment": {
                    "characters": list(text),
                    "character_start_times_seconds": times[:-1],
                    "character_end_times_seconds": times[1:],
                },
            }
        ).encode()
    )


class StadiumTests(unittest.TestCase):
    def test_examples_are_opt_in_and_music_free(self):
        for name in ("preview", "derby", "results", "demo"):
            cfg = sample(name)
            self.assertEqual(cfg["layout"], "stadium")
            self.assertIs(cfg["stadium"]["music"], False)
            self.assertNotIn("elevenlabs_take", cfg)
            self.assertEqual(cfg["elevenlabs_voice"], "ph7fdc8fp13C4spMbl27")
            self.assertFalse(build.lint_voice(cfg, build.load_pronunciations(cfg)))
            for kind, item in stadium.segments(cfg):
                if kind != "story":
                    continue
                words = [(i, i + 1, w) for i, w in enumerate(item["voice"].split())]
                cuts = [0] + [stadium.cue(words, shot["at"]) for shot in item.get("shots", [])[1:]]
                self.assertEqual(cuts, sorted(set(cuts)))

    def test_default_and_cli_override(self):
        import sys

        script = stadium.ROOT / "script.json"
        with patch.object(stadium, "render") as run:
            with patch.object(sys, "argv", ["build.py", str(script), "--layout", "stadium", "--check"]):
                build.main()
            self.assertEqual(run.call_args.args[0]["layout"], "stadium")
            self.assertTrue(run.call_args.kwargs["check"])
        with (
            patch.object(sys, "argv", ["build.py", "--check"]),
            patch("sys.stderr", io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            build.main()  # Original default still takes the legacy path.

    def test_bad_image_or_ambiguous_team_order_fails_before_voice(self):
        cfg = sample()
        cfg["hook"]["image"] = "photos/not-present-in-this-test.jpg"
        with patch.object(build, "elevenlabs_one_take") as call:
            with self.assertRaisesRegex(ValueError, "Missing images"):
                stadium.render(cfg, "unused.mp4")
            call.assert_not_called()
        del cfg["hook"]["image"]
        cfg["stories"][0]["shots"] = [{"type": "replay", "order": [0, 0]}]
        with self.assertRaisesRegex(ValueError, "home/away"):
            validate(cfg, stadium.segments(cfg))

    def test_proof_offline_and_bad_cue(self):
        cfg = sample()
        with tempfile.TemporaryDirectory() as work, patch("urllib.request.urlopen") as http:
            proof = Path(work) / "demo.jpg"
            stadium.render(cfg, Path(work) / "unused.mp4", proof=proof)
            with Image.open(proof) as sheet:
                self.assertEqual(sheet.size, (1110, 978))
            self.assertFalse((Path(work) / "unused.mp4").exists())
            cfg["stories"][0]["shots"][1]["at"] = "ανύπαρκτη φράση"
            with self.assertRaisesRegex(ValueError, "Shot cue"):
                stadium.render(cfg, Path(work) / "unused.mp4")
            http.assert_not_called()

    def test_aligned_one_take_cache_and_legacy_split(self):
        cfg = sample()
        cfg["follow"] = {"enabled": False}
        parts = [("story", {"voice": "Η ΑΕΚ στο ΓΣΠ!"}), ("story", {"voice": "Ο ΑΠΟΕΛ με την ΑΕΛ!"})]
        texts = ["Η Άεκ στο Γα Σι Πι!", "Ο Αποέλ με την Αέλ!"]
        combined = "\n\n".join(texts)
        with tempfile.TemporaryDirectory() as work, patch.object(build, "HERE", work):
            cfg["pronunciations"]["ΓΣΠ"] = "Γα Σι Πι"
            cfg["pronunciations"]["ΑΕΛ"] = "Αέλ"
            with patch("urllib.request.urlopen", return_value=fake_response(combined)) as http:
                audio = list(narration(parts, cfg, Path(work)))
                self.assertEqual(http.call_count, 1)
                self.assertEqual(json.loads(http.call_args.args[0].data)["text"], combined)
                self.assertEqual(
                    [word for _, words, _ in audio for _, _, word in words],
                    ["Η", "ΑΕΚ", "στο", "ΓΣΠ", "Ο", "ΑΠΟΕΛ", "με", "την", "ΑΕΛ"],
                )
                self.assertTrue(all(len(track) % SPF == 0 for track, _, _ in audio))
                legacy = build.elevenlabs_one_take(texts, cfg, work)
                self.assertEqual(len(legacy), 2)
                self.assertTrue(all(Path(path).exists() for path, _ in legacy))
                self.assertEqual(http.call_count, 1)

    def test_take_never_falls_back_to_api(self):
        cfg = sample()
        with tempfile.TemporaryDirectory() as work, patch("urllib.request.urlopen") as http:
            cfg["elevenlabs_take"] = str(Path(work) / "missing.mp3")
            with self.assertRaises(FileNotFoundError):
                list(narration(stadium.segments(cfg), cfg, Path(work)))
            http.assert_not_called()


if __name__ == "__main__":
    unittest.main()
