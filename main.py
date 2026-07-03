import sys
import os
import re
import shutil
import subprocess
from threading import Event
from bisect import bisect_right


if __name__ == "__main__" and "--translation-worker" in sys.argv:
    from app.translator.worker import run_worker

    raise SystemExit(run_worker())

import vlc
import pysrt
import pandas as pd
from PyQt6.QtGui import QFontMetrics
from PyQt6.QtWidgets import (
    QApplication, QWidget, QPushButton,
    QVBoxLayout, QHBoxLayout, QFileDialog,
    QFrame, QLabel, QSlider, QDialog, QMessageBox, QComboBox, QListWidget
)
from PyQt6.QtCore import (
    QEvent,
    QObject,
    QRunnable,
    Qt,
    QThreadPool,
    QTimer,
    pyqtSignal,
    pyqtSlot,
)

from app.translator.languages import LANGUAGE_NAMES, SUPPORTED_LANGUAGE_CODES
from app.translator.process_client import TranslationProcessClient


def resource_path(path):
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, path)
    return os.path.join(os.path.abspath("."), path)


def normalize_word(word: str) -> str:
    word = word.strip()
    word = re.sub(r"[.,!?\"'(){}\[\]:;،؛؟]+", "", word)
    return word.strip()


def normalize_embedded_subtitle_tracks(descriptions):
    tracks = {}
    for description in descriptions or ():
        if isinstance(description, tuple):
            track_id, raw_name = description
        else:
            track_id = description.id
            raw_name = description.name

        if isinstance(raw_name, bytes):
            name = raw_name.decode("utf-8", errors="replace")
        else:
            name = str(raw_name or "")
        tracks[int(track_id)] = "Off" if int(track_id) == -1 else name.strip()

    normalized = [(-1, "Off")]
    normalized.extend(
        (track_id, name or f"Subtitle track {index}")
        for index, (track_id, name) in enumerate(tracks.items(), start=1)
        if track_id != -1
    )
    return normalized


class SubtitleTrack:
    """Compact, searchable subtitle data prepared once when a track is loaded."""

    __slots__ = ("starts", "ends", "texts")

    def __init__(self, starts, ends, texts):
        self.starts = tuple(starts)
        self.ends = tuple(ends)
        self.texts = tuple(texts)

    @classmethod
    def from_subtitles(cls, subtitles):
        return cls(
            (subtitle.start.ordinal for subtitle in subtitles),
            (subtitle.end.ordinal for subtitle in subtitles),
            (subtitle.text.replace("\n", " ") for subtitle in subtitles),
        )

    def __bool__(self):
        return bool(self.starts)

    def text_at(self, time_ms):
        index = bisect_right(self.starts, time_ms) - 1
        if index >= 0 and time_ms <= self.ends[index]:
            return self.texts[index]
        return ""


class EmbeddedSubtitleExtractionSignals(QObject):
    completed = pyqtSignal(int, object, object)


class EmbeddedSubtitleExtractionTask(QRunnable):
    def __init__(self, generation, video_path, tracks):
        super().__init__()
        self.generation = generation
        self.video_path = video_path
        self.tracks = tracks
        self.signals = EmbeddedSubtitleExtractionSignals()
        self._cancelled = Event()
        self._process = None

    def cancel(self):
        self._cancelled.set()
        process = self._process
        if process is not None and process.poll() is None:
            process.terminate()

    @pyqtSlot()
    def run(self):
        ffmpeg_path = self._find_ffmpeg()
        extracted = {}
        failures = {}
        if ffmpeg_path is None:
            failures[None] = "FFmpeg was not found."
            self.signals.completed.emit(self.generation, extracted, failures)
            return

        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0
        for track_id, subtitle_index, name in self.tracks:
            if self._cancelled.is_set():
                return

            command = [
                ffmpeg_path,
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-i",
                self.video_path,
                "-map",
                f"0:s:{subtitle_index}",
                "-c:s",
                "srt",
                "-f",
                "srt",
                "pipe:1",
            ]
            try:
                self._process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    creationflags=creation_flags,
                )
                output, error = self._process.communicate(timeout=120)
            except (OSError, subprocess.TimeoutExpired) as exc:
                if self._process is not None and self._process.poll() is None:
                    self._process.kill()
                failures[track_id] = str(exc)
                continue
            finally:
                self._process = None

            if self._cancelled.is_set():
                return
            if not output:
                failures[track_id] = error.decode("utf-8", errors="replace").strip()
                continue

            try:
                subtitles = pysrt.from_string(output.decode("utf-8", errors="replace"))
                extracted[track_id] = SubtitleTrack.from_subtitles(subtitles)
            except Exception as exc:
                failures[track_id] = f"{name}: {exc}"

        self.signals.completed.emit(self.generation, extracted, failures)

    @staticmethod
    def _find_ffmpeg():
        executable_name = "ffmpeg.exe" if sys.platform.startswith("win") else "ffmpeg"
        bundled_path = resource_path(executable_name)
        if os.path.isfile(bundled_path):
            return bundled_path
        return shutil.which(executable_name)


class TranslationSignals(QObject):
    succeeded = pyqtSignal(str, object, str, str)
    failed = pyqtSignal(str)


class TranslationTask(QRunnable):
    def __init__(self, translator, word, source_lang, target_lang):
        super().__init__()
        self.translator = translator
        self.word = word
        self.source_lang = source_lang
        self.target_lang = target_lang
        self.signals = TranslationSignals()

    @pyqtSlot()
    def run(self):
        try:
            suggestions = self.translator.translate_suggestions(
                text=self.word,
                source_lang=self.source_lang,
                target_lang=self.target_lang,
                max_suggestions=5,
            )
        except Exception as exc:
            self.signals.failed.emit(str(exc))
            return

        self.signals.succeeded.emit(
            self.word,
            suggestions,
            self.source_lang,
            self.target_lang,
        )


class TranslationPreloadSignals(QObject):
    succeeded = pyqtSignal()
    failed = pyqtSignal(str)


class TranslationPreloadTask(QRunnable):
    def __init__(self, translator):
        super().__init__()
        self.translator = translator
        self.signals = TranslationPreloadSignals()

    @pyqtSlot()
    def run(self):
        try:
            self.translator.preload()
        except Exception as exc:
            self.signals.failed.emit(str(exc))
            return
        self.signals.succeeded.emit()


class SaveWordSignals(QObject):
    succeeded = pyqtSignal(str)
    failed = pyqtSignal(str)


class SaveWordTask(QRunnable):
    def __init__(self, filename, word, translation, source_lang, target_lang):
        super().__init__()
        self.filename = filename
        self.word = word
        self.translation = translation
        self.source_lang = source_lang
        self.target_lang = target_lang
        self.signals = SaveWordSignals()

    @pyqtSlot()
    def run(self):
        try:
            if os.path.exists(self.filename):
                dataframe = pd.read_excel(self.filename)
                for column in ("Word", "Translation", "SourceLanguage", "TargetLanguage"):
                    if column not in dataframe.columns:
                        dataframe[column] = ""
            else:
                dataframe = pd.DataFrame(
                    columns=["Word", "Translation", "SourceLanguage", "TargetLanguage"]
                )

            dataframe.loc[len(dataframe)] = [
                self.word,
                self.translation,
                self.source_lang,
                self.target_lang,
            ]
            dataframe.to_excel(self.filename, index=False)
        except Exception as exc:
            self.signals.failed.emit(str(exc))
            return

        self.signals.succeeded.emit(
            f"Saved '{self.word}' as '{self.translation}' to {self.filename}."
        )


class WordPopup(QDialog):
    def __init__(self, word, suggestions, parent=None):
        super().__init__(parent)

        self.word = word
        self.translation = suggestions[0]

        self.setWindowTitle("Translation Suggestions")
        self.setFixedSize(400, 320)
        self.setModal(True)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #111827;
                color: #e5eef9;
                border: 1px solid #243041;
                border-radius: 18px;
            }
            QLabel {
                color: #e5eef9;
                font-size: 14px;
            }
            QListWidget {
                background-color: #0f172a;
                color: #f8fafc;
                border: 1px solid #2d3f57;
                border-radius: 12px;
                padding: 8px;
                outline: none;
            }
            QListWidget::item {
                border-radius: 8px;
                padding: 10px;
                margin: 2px 0;
            }
            QListWidget::item:selected {
                background-color: #1d4ed8;
            }
            QPushButton {
                min-height: 40px;
                border-radius: 12px;
                padding: 0 18px;
                font-weight: 600;
                border: none;
            }
            QPushButton:hover {
                background-color: #2563eb;
            }
            """
        )

        layout = QVBoxLayout()
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        title_label = QLabel("Select the best translation")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_label.setStyleSheet("font-size: 18px; font-weight: 700; color: #f8fafc;")
        layout.addWidget(title_label)

        word_label = QLabel(f"Word: {word}")
        word_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        word_label.setWordWrap(True)
        word_label.setStyleSheet("color: #94a3b8; font-size: 13px;")
        layout.addWidget(word_label)

        self.suggestion_list = QListWidget()
        self.suggestion_list.addItems(suggestions)
        self.suggestion_list.setCurrentRow(0)
        self.suggestion_list.currentTextChanged.connect(self._on_selection_changed)
        layout.addWidget(self.suggestion_list)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        save_btn = QPushButton("Save Selection")
        cancel_btn = QPushButton("Cancel")
        save_btn.setStyleSheet("background-color: #1d4ed8; color: #ffffff;")
        cancel_btn.setStyleSheet("background-color: #1f2937; color: #e5eef9;")
        btn_layout.addWidget(save_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

        self.setLayout(layout)

        save_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)

    def _on_selection_changed(self, text):
        if text:
            self.translation = text


class SubtitleLabel(QLabel):
    def mouseDoubleClickEvent(self, event):
        text = self.text()
        if not text:
            return

        fm = QFontMetrics(self.font())
        words = text.split()
        if not words:
            return

        space_width = fm.horizontalAdvance(" ")
        x_click = event.position().x()
        text_width = fm.horizontalAdvance(text)

        is_rtl = any('\u0600' <= c <= '\u06FF' for c in text)

        if is_rtl:
            current_x = (self.width() + text_width) / 2
            for word in words:
                word_width = fm.horizontalAdvance(word)
                start = current_x - word_width
                if start <= x_click <= current_x:
                    clicked_word = word
                    break
                current_x -= word_width + space_width
            else:
                clicked_word = words[-1]
        else:
            current_x = (self.width() - text_width) / 2
            for word in words:
                word_width = fm.horizontalAdvance(word)
                if current_x <= x_click <= current_x + word_width:
                    clicked_word = word
                    break
                current_x += word_width + space_width
            else:
                clicked_word = words[-1]

        clicked_word = normalize_word(clicked_word)
        if not clicked_word:
            return

        main_window = self.window()
        if not hasattr(main_window, "request_word_translation"):
            QMessageBox.warning(self, "Translation Error", "Translator is not initialized.")
            return

        main_window.request_word_translation(clicked_word)
        super().mouseDoubleClickEvent(event)


class VideoPlayer(QWidget):
    def __init__(self, translator=None):
        super().__init__()

        self.setWindowTitle("VidLingo Studio")
        self.resize(1280, 820)
        self.setMinimumSize(1120, 760)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)

        self.translator = translator or TranslationProcessClient()
        self.translator.start()
        self.translation_pool = QThreadPool(self)
        self.translation_pool.setMaxThreadCount(1)
        self.subtitle_extraction_pool = QThreadPool(self)
        self.subtitle_extraction_pool.setMaxThreadCount(1)
        self._translation_task = None
        self._preload_task = None
        self._save_tasks = []
        self._embedded_extraction_generation = 0
        self._embedded_extraction_tasks = {}
        self._embedded_track_names = {}
        self._extracted_embedded_subtitles = {}
        self._active_embedded_subtitle_track = None
        self._last_embedded_subtitle_text = ""
        self.video_name = "No video selected"
        self.subtitle_count = 0
        self.embedded_subtitle_count = 0
        self._embedded_subtitle_discovery_remaining = 0

        self.video_frame = QFrame()
        self.video_frame.setObjectName("videoSurface")
        self.video_frame.setMinimumHeight(520)

        self.video_container = QWidget()
        self.video_container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.video_container.setObjectName("videoCard")

        self.video_layout = QVBoxLayout(self.video_container)
        self.video_layout.setContentsMargins(14, 14, 14, 14)
        self.video_layout.setSpacing(0)
        self.video_layout.addWidget(self.video_frame)

        self.fullscreen_controls = QWidget(self.video_container)
        self.fullscreen_controls.setObjectName("fullscreenControls")
        self.fullscreen_controls.hide()
        fullscreen_controls_layout = QVBoxLayout(self.fullscreen_controls)
        fullscreen_controls_layout.setContentsMargins(14, 14, 14, 14)
        fullscreen_controls_layout.setSpacing(12)
        self.fullscreen_seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.fullscreen_seek_slider.setRange(0, 1000)
        self.fullscreen_seek_slider.setObjectName("fullscreenSeekSlider")
        fullscreen_controls_layout.addWidget(self.fullscreen_seek_slider)
        fullscreen_meta_layout = QHBoxLayout()
        fullscreen_meta_layout.setSpacing(10)
        self.fullscreen_time_label = QLabel("00:00 / 00:00")
        self.fullscreen_time_label.setStyleSheet("color: #dbeafe; font-size: 12px; font-weight: 600;")
        fullscreen_meta_layout.addWidget(self.fullscreen_time_label)
        fullscreen_meta_layout.addStretch()
        fullscreen_controls_layout.addLayout(fullscreen_meta_layout)
        fullscreen_buttons_layout = QHBoxLayout()
        fullscreen_buttons_layout.setSpacing(10)
        self.fs_start_btn = QPushButton("Start")
        self.fs_pause_btn = QPushButton("Pause")
        self.fs_stop_btn = QPushButton("Stop")
        self.fs_exit_btn = QPushButton("Exit Full Screen")
        fullscreen_buttons_layout.addWidget(self.fs_start_btn)
        fullscreen_buttons_layout.addWidget(self.fs_pause_btn)
        fullscreen_buttons_layout.addWidget(self.fs_stop_btn)
        fullscreen_buttons_layout.addWidget(self.fs_exit_btn)
        fullscreen_controls_layout.addLayout(fullscreen_buttons_layout)

        self.header_title = QLabel("Offline Subtitle Translation Workspace")
        self.header_subtitle = QLabel(
            "Load a video, attach subtitles, choose your languages, and double-click any subtitle word for offline suggestions."
        )
        self.video_status_label = QLabel("Video: No video selected")
        self.subtitle_status_label = QLabel("Subtitles: 0 embedded | 0 external")

        self.open_btn = QPushButton("Open Video")
        self.mute_btn = QPushButton("Mute")
        self.play_btn = QPushButton("Play")
        self.pause_btn = QPushButton("Pause")
        self.stop_btn = QPushButton("Stop")
        self.fullscreen_btn = QPushButton("Full Screen")
        self.sub_btn = QPushButton("Add Subtitles")
        self.source_lang_combo = QComboBox()
        self.target_lang_combo = QComboBox()
        self.embedded_subtitle_combo = QComboBox()
        self.embedded_subtitle_combo.addItem("No embedded subtitles", None)
        self.embedded_subtitle_combo.setEnabled(False)
        self.translation_hint = QLabel("Tip: double-click any visible subtitle word to see up to five offline translation suggestions.")
        self.volume_label = QLabel("Volume")
        self.source_label = QLabel("Source Language")
        self.target_label = QLabel("Target Language")
        self.embedded_subtitle_label = QLabel("Embedded Subtitles")

        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.setObjectName("seekSlider")

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        self.volume_slider.setFixedWidth(140)

        self.source_lang_combo.addItem("Auto Detect", "auto")
        for language_code in SUPPORTED_LANGUAGE_CODES:
            self.source_lang_combo.addItem(LANGUAGE_NAMES[language_code], language_code)
            self.target_lang_combo.addItem(LANGUAGE_NAMES[language_code], language_code)
        self.target_lang_combo.setCurrentIndex(self.target_lang_combo.findData("en"))
        self._apply_styles()

        header_layout = QVBoxLayout()
        header_layout.setSpacing(6)
        header_layout.addWidget(self.header_title)
        header_layout.addWidget(self.header_subtitle)

        status_layout = QHBoxLayout()
        status_layout.setSpacing(12)
        status_layout.addWidget(self.video_status_label)
        status_layout.addWidget(self.subtitle_status_label)
        status_layout.addStretch()

        self.top_controls_widget = QWidget()
        top_controls_layout = QHBoxLayout(self.top_controls_widget)
        top_controls_layout.setContentsMargins(0, 0, 0, 0)
        top_controls_layout.setSpacing(12)
        top_controls_layout.addWidget(self.open_btn)
        top_controls_layout.addWidget(self.sub_btn)
        top_controls_layout.addWidget(self.play_btn)
        top_controls_layout.addWidget(self.pause_btn)
        top_controls_layout.addWidget(self.stop_btn)
        top_controls_layout.addWidget(self.fullscreen_btn)
        top_controls_layout.addWidget(self.mute_btn)
        top_controls_layout.addStretch()

        self.language_controls_widget = QWidget()
        language_layout = QHBoxLayout(self.language_controls_widget)
        language_layout.setContentsMargins(0, 0, 0, 0)
        language_layout.setSpacing(12)
        language_layout.addWidget(self.source_label)
        language_layout.addWidget(self.source_lang_combo)
        language_layout.addWidget(self.target_label)
        language_layout.addWidget(self.target_lang_combo)
        language_layout.addWidget(self.embedded_subtitle_label)
        language_layout.addWidget(self.embedded_subtitle_combo)
        language_layout.addStretch()
        language_layout.addWidget(self.volume_label)
        language_layout.addWidget(self.volume_slider)

        self.main_layout = QVBoxLayout()
        self.main_layout.setContentsMargins(24, 24, 24, 24)
        self.main_layout.setSpacing(16)
        self.main_layout.addLayout(header_layout)
        self.main_layout.addLayout(status_layout)
        self.main_layout.addWidget(self.video_container)
        self.main_layout.addWidget(self.seek_slider)
        self.main_layout.addWidget(self.translation_hint)
        self.main_layout.addWidget(self.top_controls_widget)
        self.main_layout.addWidget(self.language_controls_widget)
        self.setLayout(self.main_layout)

        self.is_player_fullscreen = False
        self.fullscreen_overlay_timeout_ms = 1800
        self.chrome_widgets = [
            self.header_title,
            self.header_subtitle,
            self.video_status_label,
            self.subtitle_status_label,
            self.seek_slider,
            self.translation_hint,
            self.top_controls_widget,
            self.language_controls_widget,
        ]

        vlc_dir = resource_path("vlc_path")
        vlc_plugins_dir = os.path.join(vlc_dir, "plugins")
        if os.path.isdir(vlc_plugins_dir):
            os.environ["VLC_PLUGIN_PATH"] = vlc_plugins_dir

        self.instance = vlc.Instance()
        self.player = self.instance.media_player_new()
        self._attach_video_output()

        self.subtitles = []
        self.sub_labels = []
        self._last_subtitle_texts = [""] * 5
        self._last_slider_position = -1
        self._last_time_text = ""

        subtitle_style = """
            color:white;
            font-size:22px;
            background:transparent;
            padding:0px;
        """
        for i in range(5):
            label = SubtitleLabel("", self.video_container)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setStyleSheet(subtitle_style)
            label.show()
            self.sub_labels.append(label)

        self.embedded_subtitle_overlay = SubtitleLabel("", self.video_container)
        self.embedded_subtitle_overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.embedded_subtitle_overlay.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.embedded_subtitle_overlay.setStyleSheet(subtitle_style)
        self.embedded_subtitle_overlay.hide()

        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.update_ui)

        self.fullscreen_overlay_timer = QTimer(self)
        self.fullscreen_overlay_timer.setSingleShot(True)
        self.fullscreen_overlay_timer.setInterval(self.fullscreen_overlay_timeout_ms)
        self.fullscreen_overlay_timer.timeout.connect(self.hide_fullscreen_overlay)

        self.open_btn.clicked.connect(self.open_video)
        self.play_btn.clicked.connect(self.play_video)
        self.pause_btn.clicked.connect(self.pause_video)
        self.stop_btn.clicked.connect(self.stop_video)
        self.fullscreen_btn.clicked.connect(self.toggle_fullscreen)
        self.sub_btn.clicked.connect(self.load_subtitle)
        self.seek_slider.sliderMoved.connect(self.set_position)
        self.fullscreen_seek_slider.sliderMoved.connect(self.set_position)
        self.volume_slider.valueChanged.connect(self.set_volume)
        self.mute_btn.clicked.connect(self.toggle_mute)
        self.fs_start_btn.clicked.connect(self.play_video)
        self.fs_pause_btn.clicked.connect(self.pause_video)
        self.fs_stop_btn.clicked.connect(self.stop_video)
        self.fs_exit_btn.clicked.connect(self.toggle_fullscreen)
        self.embedded_subtitle_combo.currentIndexChanged.connect(self.select_embedded_subtitle)

        for widget in (self, self.video_container, self.video_frame, self.fullscreen_controls):
            widget.setMouseTracking(True)
            widget.installEventFilter(self)

        if isinstance(self.translator, TranslationProcessClient):
            self._start_translation_preload()

    def _apply_styles(self):
        self.setStyleSheet(
            """
            QWidget {
                background-color: #08111f;
                color: #e2e8f0;
                font-family: 'Segoe UI';
                font-size: 13px;
            }
            QLabel {
                background: transparent;
            }
            QLabel#metaLabel {
                color: #94a3b8;
            }
            QFrame#videoCard {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0f172a, stop:1 #172554);
                border: 1px solid #22314a;
                border-radius: 24px;
            }
            QFrame#videoSurface {
                background-color: #020617;
                border-radius: 18px;
            }
            QPushButton {
                min-height: 42px;
                padding: 0 18px;
                background-color: #162033;
                color: #f8fafc;
                border: 1px solid #26364f;
                border-radius: 14px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #1d4ed8;
                border-color: #3b82f6;
            }
            QPushButton:pressed {
                background-color: #1e40af;
            }
            QWidget#fullscreenControls {
                background-color: rgba(2, 6, 23, 210);
                border: 1px solid rgba(59, 130, 246, 140);
                border-radius: 18px;
            }
            QSlider#fullscreenSeekSlider::groove:horizontal {
                height: 10px;
                border-radius: 5px;
                background: rgba(148, 163, 184, 70);
            }
            QSlider#fullscreenSeekSlider::sub-page:horizontal {
                background: #38bdf8;
                border-radius: 5px;
            }
            QSlider#fullscreenSeekSlider::handle:horizontal {
                background: #f8fafc;
                width: 18px;
                margin: -5px 0;
                border-radius: 9px;
            }
            QComboBox {
                min-height: 40px;
                min-width: 150px;
                padding: 0 12px;
                background-color: #0f172a;
                border: 1px solid #334155;
                border-radius: 12px;
                color: #f8fafc;
            }
            QComboBox QAbstractItemView {
                background-color: #0f172a;
                color: #f8fafc;
                selection-background-color: #1d4ed8;
                border: 1px solid #334155;
            }
            QSlider::groove:horizontal {
                height: 8px;
                border-radius: 4px;
                background: #1e293b;
            }
            QSlider::handle:horizontal {
                background: #60a5fa;
                width: 18px;
                margin: -5px 0;
                border-radius: 9px;
            }
            QSlider::sub-page:horizontal {
                background: #2563eb;
                border-radius: 4px;
            }
            QListWidget {
                outline: none;
            }
            """
        )
        self.header_title.setStyleSheet("font-size: 28px; font-weight: 700; color: #f8fafc;")
        self.header_subtitle.setStyleSheet("color: #94a3b8; font-size: 14px;")
        self.video_status_label.setStyleSheet(
            "background-color: #0f172a; border: 1px solid #23314b; border-radius: 12px; padding: 10px 14px; color: #dbeafe;"
        )
        self.subtitle_status_label.setStyleSheet(
            "background-color: #0f172a; border: 1px solid #23314b; border-radius: 12px; padding: 10px 14px; color: #bfdbfe;"
        )
        self.translation_hint.setStyleSheet(
            "background-color: #0f172a; border: 1px solid #23314b; border-radius: 14px; padding: 12px 14px; color: #cbd5e1;"
        )
        for label in (
            self.source_label,
            self.target_label,
            self.volume_label,
            self.embedded_subtitle_label,
        ):
            label.setStyleSheet("color: #93c5fd; font-size: 12px; font-weight: 600;")

    def _attach_video_output(self):
        window_id = int(self.video_frame.winId())
        if sys.platform.startswith("win"):
            self.player.set_hwnd(window_id)
        elif sys.platform.startswith("linux"):
            self.player.set_xwindow(window_id)
        elif sys.platform == "darwin":
            self.player.set_nsobject(window_id)

    def get_source_language(self):
        return self.source_lang_combo.currentData()

    def get_target_language(self):
        return self.target_lang_combo.currentData()

    def _format_millis(self, millis):
        total_seconds = max(0, int(millis / 1000))
        minutes, seconds = divmod(total_seconds, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        return f"{minutes:02d}:{seconds:02d}"

    def pause_for_translation(self):
        if self.player.is_playing():
            self.player.pause()
            if not self.is_player_fullscreen:
                self.translation_hint.setText("Playback paused for subtitle translation.")

    def _start_translation_preload(self):
        self.translation_hint.setText("Preparing the offline translator in the background...")
        task = TranslationPreloadTask(self.translator)
        task.signals.succeeded.connect(self._translation_preload_succeeded)
        task.signals.failed.connect(self._translation_preload_failed)
        self._preload_task = task
        self.translation_pool.start(task)

    @pyqtSlot()
    def _translation_preload_succeeded(self):
        self._preload_task = None
        if self.video_name == "No video selected":
            self.translation_hint.setText("Offline translator ready. Open a video to begin.")

    @pyqtSlot(str)
    def _translation_preload_failed(self, message):
        self._preload_task = None
        self.translation_hint.setText(f"Translator setup failed: {message}")

    def request_word_translation(self, word):
        if self._translation_task is not None:
            if not self.is_player_fullscreen:
                self.translation_hint.setText("A translation is already in progress.")
            return

        source_lang = self.get_source_language()
        target_lang = self.get_target_language()
        self.pause_for_translation()

        task = TranslationTask(self.translator, word, source_lang, target_lang)
        task.signals.succeeded.connect(self._translation_succeeded)
        task.signals.failed.connect(self._translation_failed)
        self._translation_task = task

        if not self.is_player_fullscreen:
            self.translation_hint.setText(f"Translating '{word}' offline...")
        self.translation_pool.start(task)

    @pyqtSlot(str, object, str, str)
    def _translation_succeeded(self, word, suggestions, source_lang, target_lang):
        self._translation_task = None
        if not self.is_player_fullscreen:
            self.translation_hint.setText(f"Translation ready for '{word}'.")

        popup = WordPopup(word, suggestions, self)
        if popup.exec():
            self.save_word(word, popup.translation, source_lang, target_lang)

    @pyqtSlot(str)
    def _translation_failed(self, message):
        self._translation_task = None
        if not self.is_player_fullscreen:
            self.translation_hint.setText("Translation failed.")
        QMessageBox.warning(self, "Translation Error", message)

    def show_fullscreen_overlay(self):
        if not self.is_player_fullscreen:
            return
        self.fullscreen_controls.show()
        self._position_fullscreen_controls()

    def hide_fullscreen_overlay(self):
        if self.is_player_fullscreen:
            self.fullscreen_controls.hide()

    def restart_fullscreen_overlay_timer(self):
        if not self.is_player_fullscreen:
            return
        if not self.fullscreen_controls.isVisible():
            self.show_fullscreen_overlay()
        self.fullscreen_overlay_timer.start()

    def _position_fullscreen_controls(self):
        if not self.is_player_fullscreen:
            return

        controls_width = min(560, max(420, self.video_container.width() - 120))
        controls_height = 112
        x_position = max(20, (self.video_container.width() - controls_width) // 2)
        y_position = 28
        geometry = self.fullscreen_controls.geometry()
        if (
            geometry.x() != x_position
            or geometry.y() != y_position
            or geometry.width() != controls_width
            or geometry.height() != controls_height
        ):
            self.fullscreen_controls.setGeometry(x_position, y_position, controls_width, controls_height)

    def toggle_fullscreen(self):
        self.is_player_fullscreen = not self.is_player_fullscreen

        for widget in self.chrome_widgets:
            widget.setVisible(not self.is_player_fullscreen)

        if self.is_player_fullscreen:
            self.main_layout.setContentsMargins(0, 0, 0, 0)
            self.main_layout.setSpacing(0)
            self.video_layout.setContentsMargins(0, 0, 0, 0)
            self.video_frame.setMinimumHeight(0)
            self.fullscreen_btn.setText("Exit Full Screen")
            self.show_fullscreen_overlay()
            self.restart_fullscreen_overlay_timer()
            self.showFullScreen()
        else:
            self.main_layout.setContentsMargins(24, 24, 24, 24)
            self.main_layout.setSpacing(16)
            self.video_layout.setContentsMargins(14, 14, 14, 14)
            self.video_frame.setMinimumHeight(520)
            self.fullscreen_btn.setText("Full Screen")
            self.fullscreen_overlay_timer.stop()
            self.fullscreen_controls.hide()
            self.showNormal()

        self._position_fullscreen_controls()

    def toggle_mute(self):
        is_muted = self.player.audio_get_mute()
        self.player.audio_set_mute(not is_muted)

        if not is_muted:
            self.mute_btn.setText("Unmute")
        else:
            self.mute_btn.setText("Mute")

    def save_word(self, word, translation, source_lang, target_lang):
        if not hasattr(self, "video_name"):
            return

        filename = self.video_name + ".xlsx"
        task = SaveWordTask(filename, word, translation, source_lang, target_lang)
        task.signals.succeeded.connect(self._word_saved)
        task.signals.failed.connect(self._word_save_failed)
        self._save_tasks.append(task)
        self.translation_hint.setText(f"Saving '{word}'...")
        self.translation_pool.start(task)

    @pyqtSlot(str)
    def _word_saved(self, message):
        if self._save_tasks:
            self._save_tasks.pop(0)
        self.translation_hint.setText(message)

    @pyqtSlot(str)
    def _word_save_failed(self, message):
        if self._save_tasks:
            self._save_tasks.pop(0)
        self.translation_hint.setText("Could not save the selected word.")
        QMessageBox.warning(self, "Save Error", message)

    def _update_subtitle_status(self):
        self.subtitle_status_label.setText(
            f"Subtitles: {self.embedded_subtitle_count} embedded | "
            f"{self.subtitle_count} external"
        )

    def _begin_embedded_subtitle_discovery(self):
        self._embedded_extraction_generation += 1
        for task in self._embedded_extraction_tasks.values():
            task.cancel()
        self._embedded_extraction_tasks.clear()
        self._embedded_track_names = {}
        self._extracted_embedded_subtitles = {}
        self._active_embedded_subtitle_track = None
        self._last_embedded_subtitle_text = ""
        self.embedded_subtitle_overlay.clear()
        self.embedded_subtitle_overlay.hide()
        self.embedded_subtitle_count = 0
        self._embedded_subtitle_discovery_remaining = 50
        self.embedded_subtitle_combo.blockSignals(True)
        self.embedded_subtitle_combo.clear()
        self.embedded_subtitle_combo.addItem("Searching embedded subtitles...", None)
        self.embedded_subtitle_combo.setEnabled(False)
        self.embedded_subtitle_combo.blockSignals(False)
        self._update_subtitle_status()

    def _refresh_embedded_subtitles(self):
        descriptions = self.player.video_get_spu_description() or []
        tracks = normalize_embedded_subtitle_tracks(descriptions)
        embedded_tracks = [track for track in tracks if track[0] != -1]
        if not embedded_tracks:
            return False

        current_track_id = self.player.video_get_spu()
        self.embedded_subtitle_combo.blockSignals(True)
        self.embedded_subtitle_combo.clear()
        for track_id, name in tracks:
            self.embedded_subtitle_combo.addItem(name, track_id)
        selected_index = self.embedded_subtitle_combo.findData(current_track_id)
        self.embedded_subtitle_combo.setCurrentIndex(max(0, selected_index))
        self.embedded_subtitle_combo.setEnabled(True)
        self.embedded_subtitle_combo.blockSignals(False)

        self.embedded_subtitle_count = len(embedded_tracks)
        self._embedded_subtitle_discovery_remaining = 0
        self._embedded_track_names = dict(embedded_tracks)
        self._update_subtitle_status()
        self._start_embedded_subtitle_extraction(embedded_tracks)
        return True

    def _start_embedded_subtitle_extraction(self, embedded_tracks):
        if not getattr(self, "video_path", None):
            return

        tracks = [
            (track_id, subtitle_index, name)
            for subtitle_index, (track_id, name) in enumerate(embedded_tracks)
        ]
        generation = self._embedded_extraction_generation
        task = EmbeddedSubtitleExtractionTask(generation, self.video_path, tracks)
        task.signals.completed.connect(self._embedded_subtitle_extraction_completed)
        self._embedded_extraction_tasks[generation] = task
        self.subtitle_extraction_pool.start(task)

    @pyqtSlot(int, object, object)
    def _embedded_subtitle_extraction_completed(self, generation, extracted, failures):
        self._embedded_extraction_tasks.pop(generation, None)
        if generation != self._embedded_extraction_generation:
            return

        self._extracted_embedded_subtitles = extracted
        for index in range(self.embedded_subtitle_combo.count()):
            track_id = self.embedded_subtitle_combo.itemData(index)
            if track_id in extracted:
                name = self._embedded_track_names.get(track_id, self.embedded_subtitle_combo.itemText(index))
                self.embedded_subtitle_combo.setItemText(index, f"{name} (clickable)")

        selected_track_id = self.embedded_subtitle_combo.currentData()
        if selected_track_id in extracted:
            self._activate_extracted_embedded_subtitle(selected_track_id)

        clickable_count = len(extracted)
        if clickable_count:
            self.translation_hint.setText(
                f"{clickable_count} embedded subtitle track(s) ready for double-click translation."
            )
        elif failures:
            reason = failures.get(None)
            if reason:
                self.translation_hint.setText(reason)
            else:
                self.translation_hint.setText(
                    "Embedded subtitles are image-based and cannot be converted to clickable text."
                )

    def _activate_extracted_embedded_subtitle(self, track_id):
        self._active_embedded_subtitle_track = self._extracted_embedded_subtitles[track_id]
        self._last_embedded_subtitle_text = ""
        self.player.video_set_spu(-1)
        current_time = self.player.get_time()
        if current_time >= 0:
            self.update_subtitles(current_time)

    def _finish_embedded_subtitle_discovery(self):
        self.embedded_subtitle_combo.blockSignals(True)
        self.embedded_subtitle_combo.clear()
        self.embedded_subtitle_combo.addItem("No embedded subtitles", None)
        self.embedded_subtitle_combo.setEnabled(False)
        self.embedded_subtitle_combo.blockSignals(False)

    def select_embedded_subtitle(self, _index=None):
        track_id = self.embedded_subtitle_combo.currentData()
        if track_id is None:
            return

        if track_id in self._extracted_embedded_subtitles:
            self._activate_extracted_embedded_subtitle(track_id)
            selected_name = self.embedded_subtitle_combo.currentText()
            self.translation_hint.setText(
                f"Embedded subtitles: {selected_name}. Double-click a word to translate."
            )
            return

        self._active_embedded_subtitle_track = None
        self._last_embedded_subtitle_text = ""
        self.embedded_subtitle_overlay.clear()
        self.embedded_subtitle_overlay.hide()

        if self.player.video_set_spu(int(track_id)) != 0:
            self.translation_hint.setText("Could not switch the embedded subtitle track.")
            return

        selected_name = self.embedded_subtitle_combo.currentText()
        self.translation_hint.setText(f"Embedded subtitles: {selected_name}")

    def open_video(self):
        file, _ = QFileDialog.getOpenFileName(self, "Open Video")

        if file:
            self.video_path = file
            self.video_name = os.path.splitext(os.path.basename(file))[0]
            self.video_status_label.setText(f"Video: {os.path.basename(file)}")
            self.translation_hint.setText("Video loaded. Add subtitles and double-click any subtitle word to translate.")
            media = self.instance.media_new(file)
            self.player.set_media(media)

            self._attach_video_output()

            self._begin_embedded_subtitle_discovery()
            self.player.play()
            self.timer.start()

    def play_video(self):
        self.player.play()
        self.timer.start()
        if self.is_player_fullscreen:
            self.restart_fullscreen_overlay_timer()
        if not self.is_player_fullscreen:
            self.translation_hint.setText("Playback resumed.")

    def pause_video(self):
        self.player.pause()
        if self.is_player_fullscreen:
            self.restart_fullscreen_overlay_timer()
        if not self.is_player_fullscreen:
            self.translation_hint.setText("Playback paused.")

    def stop_video(self):
        self.player.stop()
        self.timer.stop()
        self._last_slider_position = 0
        self._last_time_text = "00:00 / 00:00"
        self.seek_slider.blockSignals(True)
        self.seek_slider.setValue(0)
        self.seek_slider.blockSignals(False)
        self.fullscreen_seek_slider.blockSignals(True)
        self.fullscreen_seek_slider.setValue(0)
        self.fullscreen_seek_slider.blockSignals(False)
        self.fullscreen_time_label.setText("00:00 / 00:00")
        for index, label in enumerate(self.sub_labels):
            if self._last_subtitle_texts[index]:
                label.clear()
                label.hide()
                self._last_subtitle_texts[index] = ""
        self.embedded_subtitle_overlay.clear()
        self.embedded_subtitle_overlay.hide()
        self._last_embedded_subtitle_text = ""
        if self.is_player_fullscreen:
            self.restart_fullscreen_overlay_timer()
        if not self.is_player_fullscreen:
            self.translation_hint.setText("Playback stopped.")

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.accept()

    def dropEvent(self, event):
        file = event.mimeData().urls()[0].toLocalFile()
        self.video_path = file
        self.video_name = os.path.splitext(os.path.basename(file))[0]
        self.video_status_label.setText(f"Video: {os.path.basename(file)}")
        self.translation_hint.setText("Video loaded from drag and drop.")

        media = self.instance.media_new(file)
        self.player.set_media(media)

        self._attach_video_output()

        self._begin_embedded_subtitle_discovery()
        self.player.play()
        self.timer.start()

    def set_position(self, position):
        self.player.set_position(position / 1000)
        if self.is_player_fullscreen:
            self.restart_fullscreen_overlay_timer()

    def set_volume(self, value):
        self.player.audio_set_volume(value)
        self.volume_label.setText(f"Volume {value}%")
        if self.is_player_fullscreen:
            self.restart_fullscreen_overlay_timer()

    def load_subtitle(self):
        if len(self.subtitles) >= 5:
            QMessageBox.information(self, "Subtitle Limit Reached", "You can load up to five subtitle tracks at a time.")
            return

        file, _ = QFileDialog.getOpenFileName(self, "Open Subtitle", filter="Subtitle (*.srt)")
        if not file:
            return

        encodings = ["utf-8-sig", "cp1256", "windows-1252", "iso-8859-1"]
        subs = None

        for enc in encodings:
            try:
                subs = pysrt.open(file, encoding=enc)
                break
            except Exception:
                continue

        if subs:
            self.subtitles.append(SubtitleTrack.from_subtitles(subs))
            self.subtitle_count = len(self.subtitles)
            self._update_subtitle_status()
            self.translation_hint.setText(f"Subtitle track added: {os.path.basename(file)}")
        else:
            QMessageBox.warning(self, "Subtitle Error", "The subtitle file could not be opened with the supported encodings.")

    def update_ui(self):
        if self._embedded_subtitle_discovery_remaining > 0:
            if not self._refresh_embedded_subtitles():
                self._embedded_subtitle_discovery_remaining -= 1
                if self._embedded_subtitle_discovery_remaining == 0:
                    self._finish_embedded_subtitle_discovery()

        pos = self.player.get_position()
        if pos >= 0:
            slider_position = int(pos * 1000)
            if slider_position != self._last_slider_position:
                if not self.seek_slider.isSliderDown():
                    self.seek_slider.setValue(slider_position)
                if not self.fullscreen_seek_slider.isSliderDown():
                    self.fullscreen_seek_slider.setValue(slider_position)
                self._last_slider_position = slider_position

        current_time = self.player.get_time()
        total_time = self.player.get_length()
        if current_time >= 0 and total_time > 0:
            time_text = f"{self._format_millis(current_time)} / {self._format_millis(total_time)}"
            if time_text != self._last_time_text:
                self.fullscreen_time_label.setText(time_text)
                self._last_time_text = time_text

        self.update_subtitles(current_time)

    def update_subtitles(self, time_ms=None):
        if time_ms is None:
            time_ms = self.player.get_time()
        if time_ms < 0:
            return

        frame_w = self.video_frame.width()
        frame_h = self.video_frame.height()
        label_width = max(100, frame_w - 72)
        has_embedded_overlay = self._active_embedded_subtitle_track is not None

        if has_embedded_overlay:
            embedded_text = self._active_embedded_subtitle_track.text_at(time_ms)
            embedded_y = frame_h - 56
            if (
                self.embedded_subtitle_overlay.x() != 36
                or self.embedded_subtitle_overlay.y() != embedded_y
                or self.embedded_subtitle_overlay.width() != label_width
                or self.embedded_subtitle_overlay.height() != 44
            ):
                self.embedded_subtitle_overlay.setGeometry(36, embedded_y, label_width, 44)
            if embedded_text != self._last_embedded_subtitle_text:
                self.embedded_subtitle_overlay.setText(embedded_text)
                self.embedded_subtitle_overlay.setVisible(bool(embedded_text))
                if embedded_text:
                    self.embedded_subtitle_overlay.raise_()
                self._last_embedded_subtitle_text = embedded_text

        for i, track in enumerate(self.subtitles):
            text = track.text_at(time_ms)
            label = self.sub_labels[i]
            y = frame_h - (i + 1 + int(has_embedded_overlay)) * 56
            if (
                label.x() != 36
                or label.y() != y
                or label.width() != label_width
                or label.height() != 44
            ):
                label.setGeometry(36, y, label_width, 44)

            if text != self._last_subtitle_texts[i]:
                label.setText(text)
                label.setVisible(bool(text))
                if text:
                    label.raise_()
                self._last_subtitle_texts[i] = text

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_fullscreen_controls()

    def eventFilter(self, watched, event):
        if self.is_player_fullscreen and event.type() in (QEvent.Type.MouseMove, QEvent.Type.Enter):
            self.restart_fullscreen_overlay_timer()
        return super().eventFilter(watched, event)

    def closeEvent(self, event):
        self.timer.stop()
        self.fullscreen_overlay_timer.stop()
        for task in self._embedded_extraction_tasks.values():
            task.cancel()
        self.subtitle_extraction_pool.clear()
        self.subtitle_extraction_pool.waitForDone(2000)
        self.translator.close()
        self.translation_pool.clear()
        self.translation_pool.waitForDone(2000)
        super().closeEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_F:
            self.toggle_fullscreen()

        elif event.key() == Qt.Key.Key_Escape and self.is_player_fullscreen:
            self.toggle_fullscreen()

        elif event.key() == Qt.Key.Key_Up:
            vol = min(100, self.volume_slider.value() + 5)
            self.volume_slider.setValue(vol)

        elif event.key() == Qt.Key.Key_Down:
            vol = max(0, self.volume_slider.value() - 5)
            self.volume_slider.setValue(vol)


def launch_player():
    app = QApplication(sys.argv)
    player = VideoPlayer()
    player.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    launch_player()
