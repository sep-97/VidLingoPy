import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEventLoop, QTimer, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import main
from app.translator.process_client import TranslationProcessClient
from app.translator.worker import handle_request


class _SlowTranslator:
    def start(self):
        pass

    def close(self):
        pass

    def translate_suggestions(self, **_kwargs):
        time.sleep(0.3)
        return ["hello"]


class _FakePopup:
    translation = "hello"

    def __init__(self, *_args, **_kwargs):
        pass

    def exec(self):
        return 0


class UiResponsivenessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_translation_does_not_block_the_qt_event_loop(self):
        player = main.VideoPlayer(translator=_SlowTranslator())
        player.sub_labels[0].setText("hello")
        player.sub_labels[0].show()
        player.show()

        heartbeats = []
        heartbeat_timer = QTimer()
        heartbeat_timer.setInterval(10)
        heartbeat_timer.timeout.connect(lambda: heartbeats.append(time.perf_counter()))

        loop = QEventLoop()
        heartbeat_timer.start()
        QTimer.singleShot(
            50,
            lambda: QTest.mouseDClick(player.sub_labels[0], Qt.MouseButton.LeftButton),
        )
        QTimer.singleShot(600, loop.quit)

        with patch.object(main, "WordPopup", _FakePopup):
            loop.exec()

        heartbeat_timer.stop()
        gaps = [end - start for start, end in zip(heartbeats, heartbeats[1:])]

        if hasattr(player, "translation_pool"):
            player.translation_pool.waitForDone(1000)
        player.close()

        self.assertTrue(gaps)
        self.assertLess(max(gaps), 0.05)

    def test_desktop_ui_keeps_torch_out_of_process(self):
        project_root = Path(__file__).resolve().parents[1]
        environment = os.environ.copy()
        environment["QT_QPA_PLATFORM"] = "offscreen"

        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import main, sys; raise SystemExit('torch' in sys.modules)",
            ],
            cwd=project_root,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
        )

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_translation_worker_uses_a_separate_python_module(self):
        self.assertEqual(
            TranslationProcessClient._worker_command()[-2:],
            ["-m", "app.translator.worker"],
        )

        class FakeTranslator:
            def translate_suggestions(self, **kwargs):
                return [kwargs["text"]]

        response = handle_request(
            FakeTranslator(),
            {
                "command": "translate",
                "text": "hello",
                "source_lang": "en",
                "target_lang": "fa",
                "max_suggestions": 3,
            },
        )
        self.assertEqual(response, {"ok": True, "suggestions": ["hello"]})

    def test_saving_a_word_does_not_block_the_qt_event_loop(self):
        player = main.VideoPlayer(translator=_SlowTranslator())
        player.video_name = "responsiveness-test"
        player.show()

        heartbeats = []
        heartbeat_timer = QTimer()
        heartbeat_timer.setInterval(10)
        heartbeat_timer.timeout.connect(lambda: heartbeats.append(time.perf_counter()))

        def slow_save(*_args, **_kwargs):
            time.sleep(0.3)

        loop = QEventLoop()
        heartbeat_timer.start()
        QTimer.singleShot(50, lambda: player.save_word("word", "translation", "en", "fa"))
        QTimer.singleShot(600, loop.quit)

        with (
            patch.object(main.os.path, "exists", return_value=False),
            patch.object(main.pd.DataFrame, "to_excel", slow_save),
        ):
            loop.exec()

        heartbeat_timer.stop()
        player.translation_pool.waitForDone(1000)
        player.close()
        gaps = [end - start for start, end in zip(heartbeats, heartbeats[1:])]

        self.assertTrue(gaps)
        self.assertLess(max(gaps), 0.05)

    def test_compiled_subtitle_track_supports_gaps_and_backward_seeks(self):
        subtitles = [
            SimpleNamespace(
                start=SimpleNamespace(ordinal=1_000),
                end=SimpleNamespace(ordinal=2_000),
                text="first\nline",
            ),
            SimpleNamespace(
                start=SimpleNamespace(ordinal=4_000),
                end=SimpleNamespace(ordinal=5_000),
                text="second",
            ),
        ]

        track = main.SubtitleTrack.from_subtitles(subtitles)

        self.assertEqual(track.text_at(500), "")
        self.assertEqual(track.text_at(1_500), "first line")
        self.assertEqual(track.text_at(3_000), "")
        self.assertEqual(track.text_at(4_500), "second")
        self.assertEqual(track.text_at(1_500), "first line")

    def test_embedded_subtitle_tracks_can_be_discovered_and_selected(self):
        class FakePlayer:
            def __init__(self):
                self.current_track = 2
                self.selected_tracks = []

            def video_get_spu_description(self):
                return [
                    (-1, b"Disable"),
                    (1, b"English - [English]"),
                    (2, "Persian - [Persian]"),
                ]

            def video_get_spu(self):
                return self.current_track

            def get_time(self):
                return 1_500

            def video_set_spu(self, track_id):
                self.current_track = track_id
                self.selected_tracks.append(track_id)
                return 0

        player = main.VideoPlayer(translator=_SlowTranslator())
        fake_player = FakePlayer()
        player.player = fake_player

        self.assertTrue(player._refresh_embedded_subtitles())
        self.assertEqual(player.embedded_subtitle_combo.count(), 3)
        self.assertEqual(player.embedded_subtitle_combo.itemText(0), "Off")
        self.assertEqual(player.embedded_subtitle_combo.currentData(), 2)
        self.assertIn("2 embedded", player.subtitle_status_label.text())

        extracted_track = main.SubtitleTrack.from_subtitles(
            [
                SimpleNamespace(
                    start=SimpleNamespace(ordinal=1_000),
                    end=SimpleNamespace(ordinal=2_000),
                    text="clickable embedded text",
                )
            ]
        )
        player._embedded_subtitle_extraction_completed(
            player._embedded_extraction_generation,
            {2: extracted_track},
            {},
        )
        self.assertIn("(clickable)", player.embedded_subtitle_combo.currentText())
        self.assertEqual(player.embedded_subtitle_overlay.text(), "clickable embedded text")
        self.assertEqual(fake_player.selected_tracks, [-1])

        player.embedded_subtitle_combo.setCurrentIndex(
            player.embedded_subtitle_combo.findData(1)
        )
        self.assertEqual(fake_player.selected_tracks, [-1, 1])

        player.embedded_subtitle_combo.setCurrentIndex(
            player.embedded_subtitle_combo.findData(-1)
        )
        self.assertEqual(fake_player.selected_tracks, [-1, 1, -1])
        player.close()


if __name__ == "__main__":
    unittest.main()
