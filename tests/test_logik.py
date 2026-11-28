"""Snabbtester av logiken som inte kräver modeller eller mikrofon."""
import os
import tempfile
import unittest
import wave

import numpy as np

os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()

from motesagenten import llm, store, voices  # noqa: E402
from motesagenten.recorder import decode_any, read_wav  # noqa: E402


class Logik(unittest.TestCase):
    def test_namn_fran_presentationen(self):
        cases = {
            "Hej, jag heter Anna och jobbar med ekonomi.": "Anna",
            "Mitt namn är Erik Berg.": "Erik Berg",
            "Sara här, projektledare.": "Sara",
            "Jag är Åsa Lind från HR": "Åsa Lind",
            "Jag är säker på det.": None,
            "Okej här kommer nästa punkt": None,
        }
        for text, want in cases.items():
            self.assertEqual(voices.intro_name(text), want, text)

    def test_talare_per_textbit(self):
        segs = [{"start": 0, "end": 2}, {"start": 2.2, "end": 4}, {"start": 9, "end": 10}]
        turns = [(0, 2.1, 0), (2.1, 4.2, 1)]
        self.assertEqual(voices.assign(segs, turns), [0, 1, 1])

    def test_namn_och_sammanslagning(self):
        segs = [{"start": 0, "end": 2, "text": "Jag heter Anna."}, {"start": 2.1, "end": 3, "text": "Och jag leder mötet."},
                {"start": 3.2, "end": 5, "text": "Erik här."}]
        turns = [(0, 3.05, 0), (3.1, 5, 1)]
        orig = voices.diarize_audio, voices.embed
        try:
            voices.diarize_audio = lambda a, n, cb: turns
            rng = np.random.default_rng(0)
            voices.embed = lambda x: voices._norm(rng.normal(size=256))
            utts, names = voices.identify(np.zeros(16000 * 5, dtype=np.float32), segs, None, lambda p: None)
        finally:
            voices.diarize_audio, voices.embed = orig
        self.assertEqual(names, {"A": "Anna", "B": "Erik"})
        self.assertEqual([u["speaker"] for u in utts], ["A", "B"])
        self.assertIn("leder mötet", utts[0]["text"])
        self.assertEqual({v["name"] for v in store.load_voices()}, {"Anna", "Erik"})

    def test_json_fran_sprakmodell(self):
        self.assertEqual(llm._json('Här: {"a": [1, 2,], "b": "x",} klart'), {"a": [1, 2], "b": "x"})

    def test_protokolltext(self):
        m = {"title": "Möte", "durationMs": 65000, "protocol": {"titel": "Budget", "punkter": [{"rubrik": "Ekonomi", "text": "Ok."}],
             "atgarder": [{"vad": "Skicka", "vem": "Erik", "nar": "fredag"}]}}
        t = llm.protocol_text(m)
        self.assertIn("§ 1 Ekonomi", t)
        self.assertIn("• Skicka – Erik – fredag", t)

    def test_ljudfiler(self):
        p = os.path.join(tempfile.mkdtemp(), "t.wav")
        with wave.open(p, "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(48000)
            w.writeframes((np.zeros((48000, 2)) + 1000).astype("<i2").tobytes())
        a = read_wav(p)
        self.assertAlmostEqual(len(a), 16000, delta=2)
        b = decode_any(p)
        self.assertAlmostEqual(len(b), 16000, delta=400)



class TestSparaLast(unittest.TestCase):
    def test_omforsok_nar_filen_ar_last(self):
        """Windows kan neka namnbyte en kort stund (WinError 5). Sparningen ska försöka igen."""
        import tempfile
        from pathlib import Path
        from unittest import mock
        from motesagenten import store

        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "m.json"
            real = Path.replace
            calls = {"n": 0}

            def flaky(self, dst):
                calls["n"] += 1
                if calls["n"] <= 3:
                    raise PermissionError(5, "Access is denied")
                return real(self, dst)

            with mock.patch.object(Path, "replace", flaky), mock.patch.object(store.time, "sleep"):
                store._write_atomic(target, '{"ok": true}')
            self.assertEqual(calls["n"], 4)
            self.assertEqual(store._read_json(target), {"ok": True})


if __name__ == "__main__":
    unittest.main()
