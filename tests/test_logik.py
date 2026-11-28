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


class TestExport(unittest.TestCase):
    MOTE = {"id": "m1", "title": "Styrelsemöte", "createdAt": "2026-11-28T10:00:00", "durationMs": 754000,
            "speakerNames": {"A": "Åsa Öberg"},
            "utterances": [{"start": 0, "speaker": "A", "text": "Hej, jag heter Åsa – välkomna."},
                           {"start": 65000, "speaker": "B", "text": "Vi går igenom budgeten • punkt två."}],
            "protocol": {"titel": "Styrelsemöte i Göteborg", "deltagare": ["Åsa Öberg", "Per"], "sammanfattning": "Budgeten godkändes.",
                         "punkter": [{"rubrik": "Budget", "text": "Gicks igenom."}], "beslut": ["Budgeten för 2027 fastställs."],
                         "atgarder": [{"vad": "Skicka ut protokollet", "vem": "Åsa", "nar": None}], "oppna_fragor": ["Lokal?"],
                         "nasta_mote": "12 december"}}

    def test_alla_format(self):
        import tempfile
        from pathlib import Path
        from motesagenten import export

        with tempfile.TemporaryDirectory() as d:
            for what in ("protocol", "text"):
                for fmt in ("docx", "pdf", "txt"):
                    p = export.export(self.MOTE, what, fmt, folder=Path(d))
                    self.assertTrue(p.exists() and p.stat().st_size > 50, p)
            from docx import Document
            doc = Document(str(Path(d) / "2026-11-28 Styrelsemöte i Göteborg - Protokoll.docx"))
            text = "\n".join(par.text for par in doc.paragraphs)
            self.assertIn("Budgeten för 2027 fastställs.", text)
            self.assertEqual(doc.tables[0].rows[1].cells[1].text, "Åsa")
            doc = Document(str(Path(d) / "2026-11-28 Styrelsemöte - Text.docx"))
            self.assertIn("Åsa Öberg: Hej", "\n".join(par.text for par in doc.paragraphs))
            self.assertTrue((Path(d) / "2026-11-28 Styrelsemöte - Text.pdf").read_bytes().startswith(b"%PDF"))

    def test_pdf_utan_typsnitt(self):
        """Om inget typsnitt hittas används PDF:ens inbyggda, och å, ä, ö fungerar ändå."""
        import tempfile
        from pathlib import Path
        from unittest import mock
        from motesagenten import export

        with tempfile.TemporaryDirectory() as d, mock.patch.object(export, "_font_files", return_value=None):
            p = export.export(self.MOTE, "protocol", "pdf", folder=Path(d))
            self.assertTrue(p.read_bytes().startswith(b"%PDF"))

    def test_inget_protokoll(self):
        from motesagenten import export

        with self.assertRaises(ValueError):
            export.export({**self.MOTE, "protocol": None}, "protocol", "docx")


class TestVolymkontroll(unittest.TestCase):
    def setUp(self):
        import numpy as np
        self.np, self.rng = np, np.random.default_rng(1)

    def _block(self, amp):
        return (self.rng.standard_normal(1600) * amp).astype(self.np.float32)

    def _db(self, y):
        return 20 * self.np.log10(self.np.sqrt(self.np.mean(y ** 2)))

    def test_svagt_tal_hojs_till_malniva(self):
        from motesagenten.recorder import Gain
        g = Gain(0, auto=True)
        for _ in range(80):  # 8 sekunder svagt tal (ca -46 dBFS)
            y = g.process(self._block(0.005))
        self.assertAlmostEqual(self._db(y), Gain.TARGET_DB, delta=2)

    def test_hogt_ljud_sanks_snabbt_och_klipps_inte(self):
        from motesagenten.recorder import Gain
        g = Gain(0, auto=True)
        g.current_db = 25
        for _ in range(3):
            y = g.process(self._block(0.4))
        self.assertLess(g.current_db, 0)
        self.assertLessEqual(float(self.np.abs(y).max()), 1.0)

    def test_tystnad_forstarks_inte_upp(self):
        from motesagenten.recorder import Gain
        g = Gain(0, auto=True)
        before = g.current_db
        for _ in range(100):
            g.process(self._block(0.0005))
        self.assertEqual(g.current_db, before)

    def test_manuell_kanslighet(self):
        from motesagenten.recorder import Gain
        g = Gain(0, auto=True)
        g.configure(manual_db=12, auto=False)
        x = self._block(0.01)
        self.assertAlmostEqual(self._db(g.process(x)) - self._db(x), 12, delta=0.1)


class TestSnabbtangent(unittest.TestCase):
    def test_ctrl_o_startar_och_stoppar(self):
        """Ctrl+Ö växlar: startar om ingen inspelning pågår, annars stoppas den och mötet sparas."""
        import os
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"LOCALAPPDATA": d}):
            from motesagenten import desktop, server, store

            state = {"active": False}
            with mock.patch.object(type(server.rec), "active", property(lambda self: state["active"])), \
                 mock.patch.object(server.rec, "start", side_effect=lambda *a, **k: state.update(active=True)), \
                 mock.patch.object(server.rec, "stop", side_effect=lambda: state.update(active=False) or 42.0), \
                 mock.patch.object(server.jobs, "enqueue"):
                desktop.toggle_recording()
                self.assertTrue(state["active"])
                mid = server.rec_meta["id"]
                desktop.toggle_recording()
                self.assertFalse(state["active"])
                self.assertEqual(store.get_meeting(mid)["durationMs"], 42000)

    def test_rec_ikon(self):
        from motesagenten import desktop
        img = desktop._rec_image(32)
        self.assertEqual(img.size, (32, 32))
        self.assertEqual(img.getpixel((16, 16))[:3], (255, 255, 255))
        self.assertEqual(img.getpixel((8, 16))[:3], (210, 40, 35))


if __name__ == "__main__":
    unittest.main()
