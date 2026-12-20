"""The app's scheduling of clips against graphics memory, offscreen and without a GPU:
a fake engine stands in for the real one. Skipped when PySide6 isn't installed."""

import os
import tempfile
import unittest
from pathlib import Path

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from frame_repair import gui
except ImportError:                       # the command line works without the app
    gui = None


class FakeEngine:
    started = []

    def __init__(self, args):
        self.args, self.proc = args, None
        self.line = FakeSignal()
        self.finished = FakeSignal()

    def start(self):
        FakeEngine.started.append(self)

    def cancel(self):
        self.finished.emit(-1)


class FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *a):
        for s in self.slots:
            s(*a)


@unittest.skipIf(gui is None, "PySide6 not installed")
class MemorySchedulingTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.tmp = tempfile.TemporaryDirectory()
        ini = str(Path(self.tmp.name) / "settings.ini")
        self.saved = (gui.QSettings, gui.Engine, gui.gpu_free_gb)
        gui.QSettings = lambda *a: QSettings(ini, QSettings.Format.IniFormat)
        gui.Engine = FakeEngine
        FakeEngine.started = []
        self.free = 12.0
        gui.gpu_free_gb = lambda: self.free
        self.win = gui.MainWindow()
        clips = []
        for i in range(3):
            c = Path(self.tmp.name) / f"clip{i}.mkv"
            c.write_bytes(b"x")
            clips.append(str(c))
        self.win.add_paths(clips)
        for j in self.win.jobs:
            j.status = gui.ANALYZED
            j.analysis = gui.ClipAnalysis(width=2560, height=1440)
        self.win.set_preset("smooth60")
        self.win.clips_at_once = 3

    def tearDown(self):
        self.win._memory_timer.stop()
        self.win.deleteLater()
        gui.QSettings, gui.Engine, gui.gpu_free_gb = self.saved
        self.tmp.cleanup()

    def test_third_clip_waits_for_memory_then_starts(self):
        w = self.win
        w.start_processing(list(w.jobs))
        # 12 GB free: the first always starts; the second fits (12 - 4.9 ramping >= 4.9 + 1);
        # the third doesn't (12 - 9.9 < 5.9) and waits.
        self.assertEqual([j.status for j in w.jobs], [gui.RUNNING, gui.RUNNING, gui.QUEUED])
        self.assertTrue(w.memory_wait)
        self.assertIn("graphics memory", w.rows[w.jobs[2].id][1].tag.text())
        # The first clip finishes: the second's memory is still counted while it ramps up.
        FakeEngine.started[0].finished.emit(0)
        self.assertEqual(w.jobs[0].status, gui.DONE)
        self.assertEqual(w.jobs[2].status, gui.RUNNING)
        self.assertFalse(w.memory_wait)

    def test_one_clip_always_starts_even_when_memory_is_short(self):
        self.free = 1.0
        w = self.win
        w.start_processing(list(w.jobs))
        self.assertEqual([j.status for j in w.jobs], [gui.RUNNING, gui.QUEUED, gui.QUEUED])

    def test_auto_runs_the_gpu_heavy_looks_one_at_a_time(self):
        w = self.win
        w.clips_at_once = 0                                    # Auto
        w.set_preset("film")
        w.start_processing(list(w.jobs))
        self.assertEqual([j.status for j in w.jobs], [gui.RUNNING, gui.QUEUED, gui.QUEUED])
        self.assertFalse(w.memory_wait, "waiting for a slot, not for memory")

    def test_auto_runs_two_fix_clips_together(self):
        w = self.win
        w.clips_at_once = 0
        w.set_preset("fix")
        w.start_processing(list(w.jobs))
        self.assertEqual([j.status for j in w.jobs], [gui.RUNNING, gui.RUNNING, gui.QUEUED])

    def test_shows_its_version(self):
        from frame_repair import __version__
        self.assertIn(__version__, self.win.windowTitle())
        self.assertIn(__version__, self.win.version.text())

    def test_no_nvidia_gpu_trusts_the_setting(self):
        gui.gpu_free_gb = lambda: None
        w = self.win
        w.start_processing(list(w.jobs))
        self.assertEqual([j.status for j in w.jobs], [gui.RUNNING] * 3)


if __name__ == "__main__":
    unittest.main()
