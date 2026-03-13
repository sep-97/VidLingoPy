import sys
import os
import vlc
import pysrt
import pandas as pd
from PyQt6.QtGui import QFontMetrics

from PyQt6.QtWidgets import (
    QApplication, QWidget, QPushButton,
    QVBoxLayout, QHBoxLayout, QFileDialog,
    QFrame, QLabel, QSlider, QDialog
)

from PyQt6.QtCore import Qt, QTimer


def resource_path(path):
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, path)
    return os.path.join(os.path.abspath("."), path)



# ✅ کلاس پاپ‌آپ کوچک برای تأیید ذخیره کلمه
class WordPopup(QDialog):
    def __init__(self, word, parent=None):
        super().__init__(parent)

        self.word = word
        self.setWindowTitle("Save Word")
        self.setFixedSize(250, 150)

        layout = QVBoxLayout()
        label = QLabel(f"Selected word:\n\n{word}")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        save_btn = QPushButton("Save")
        cancel_btn = QPushButton("Cancel")
        btn_layout.addWidget(save_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

        self.setLayout(layout)

        # دکمه‌ها
        save_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)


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

        # تشخیص جهت متن
        is_rtl = any('\u0600' <= c <= '\u06FF' for c in text)

        if is_rtl:
            # شروع از سمت راست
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
            # متن چپ به راست
            current_x = (self.width() - text_width) / 2
            for word in words:
                word_width = fm.horizontalAdvance(word)
                if current_x <= x_click <= current_x + word_width:
                    clicked_word = word
                    break
                current_x += word_width + space_width
            else:
                clicked_word = words[-1]

        clicked_word = clicked_word.strip(".,!?\"'()[]{}")

        popup = WordPopup(clicked_word, self)
        if popup.exec():
            main_window = self.window()
            if hasattr(main_window, "save_word"):
                main_window.save_word(clicked_word)

        super().mouseDoubleClickEvent(event)



# ✅ کلاس اصلی پخش‌کننده ویدیو
class VideoPlayer(QWidget):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("VidLingo Player")
        self.resize(1000, 700)
        self.setAcceptDrops(True)

        # video frame
        self.video_frame = QFrame()
        self.video_frame.setStyleSheet("background:black")

        self.video_container = QWidget()
        self.video_container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.video_container.setStyleSheet("background:black")

        video_layout = QVBoxLayout(self.video_container)
        video_layout.setContentsMargins(0, 0, 0, 0)
        video_layout.setSpacing(0)
        video_layout.addWidget(self.video_frame)

        # buttons
        self.open_btn = QPushButton("Open Video")
        self.play_btn = QPushButton("Play")
        self.pause_btn = QPushButton("Pause")
        self.sub_btn = QPushButton("Add Subtitle")

        # seek slider
        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 1000)

        # volume slider
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)

        # buttons layout
        btn_layout = QHBoxLayout()
        btn_layout.addWidget(self.open_btn)
        btn_layout.addWidget(self.play_btn)
        btn_layout.addWidget(self.pause_btn)
        btn_layout.addWidget(self.sub_btn)
        btn_layout.addWidget(self.volume_slider)

        layout = QVBoxLayout()
        layout.addWidget(self.video_container)
        layout.addWidget(self.seek_slider)
        layout.addLayout(btn_layout)
        self.setLayout(layout)

        # VLC Setup
        vlc_dir = resource_path("vlc_path")
        os.environ["VLC_PLUGIN_PATH"] = os.path.join(vlc_dir, "plugins")

        self.instance = vlc.Instance()
        self.player = self.instance.media_player_new()

        if sys.platform.startswith("win"):
            self.player.set_hwnd(int(self.video_frame.winId()))

        # subtitles
        self.subtitles = []
        self.sub_labels = []

        for i in range(5):
            label = SubtitleLabel("", self.video_container)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setStyleSheet("""
                color:white;
                font-size:22px;
                background:transparent;
                padding:0px;
            """)
            label.show()
            self.sub_labels.append(label)

        # timer
        self.timer = QTimer()
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.update_ui)

        # events
        self.open_btn.clicked.connect(self.open_video)
        self.play_btn.clicked.connect(self.play_video)
        self.pause_btn.clicked.connect(self.pause_video)
        self.sub_btn.clicked.connect(self.load_subtitle)
        self.seek_slider.sliderMoved.connect(self.set_position)
        self.volume_slider.valueChanged.connect(self.set_volume)


    # ✅ ذخیره کلمه در فایل اکسل
    def save_word(self, word):
        if not hasattr(self, "video_name"):
            return

        filename = self.video_name + ".xlsx"

        if os.path.exists(filename):
            df = pd.read_excel(filename)
        else:
            df = pd.DataFrame(columns=["Word"])

        df.loc[len(df)] = [word]
        df.to_excel(filename, index=False)
        print("saved:", word)


    # -------- open video --------
    def open_video(self):
        file, _ = QFileDialog.getOpenFileName(self, "Open Video")

        if file:
            self.video_path = file
            self.video_name = os.path.splitext(os.path.basename(file))[0]
            media = self.instance.media_new(file)
            self.player.set_media(media)

            if sys.platform.startswith("win"):
                self.player.set_hwnd(int(self.video_frame.winId()))

            self.player.play()
            self.timer.start()


    def play_video(self):
        self.player.play()

    def pause_video(self):
        self.player.pause()


    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.accept()

    def dropEvent(self, event):
        file = event.mimeData().urls()[0].toLocalFile()
        self.video_path = file
        self.video_name = os.path.splitext(os.path.basename(file))[0]

        media = self.instance.media_new(file)
        self.player.set_media(media)

        if sys.platform.startswith("win"):
            self.player.set_hwnd(int(self.video_frame.winId()))

        self.player.play()
        self.timer.start()


    def set_position(self, position):
        self.player.set_position(position / 1000)

    def set_volume(self, value):
        self.player.audio_set_volume(value)


    # -------- subtitle load --------
    def load_subtitle(self):
        if len(self.subtitles) >= 5:
            return

        file, _ = QFileDialog.getOpenFileName(self, "Open Subtitle", filter="Subtitle (*.srt)")
        if not file:
            return

        encodings = ["utf-8-sig","cp1256","windows-1252","iso-8859-1"]
        subs = None

        for enc in encodings:
            try:
                subs = pysrt.open(file, encoding=enc)
                break
            except:
                continue

        if subs:
            self.subtitles.append(subs)


    # -------- update ui --------
    def update_ui(self):
        if not self.player.is_playing():
            return

        pos = self.player.get_position()
        if pos >= 0:
            self.seek_slider.blockSignals(True)
            self.seek_slider.setValue(int(pos * 1000))
            self.seek_slider.blockSignals(False)

        self.update_subtitles()


    def update_subtitles(self):
        time = self.player.get_time()
        if time < 0:
            return

        frame_w = self.video_frame.width()
        frame_h = self.video_frame.height()

        for i, subs in enumerate(self.subtitles):
            text = ""
            for sub in subs:
                if sub.start.ordinal <= time <= sub.end.ordinal:
                    text = sub.text.replace("\n", " ")
                    break

            label = self.sub_labels[i]
            label.setText(text)
            label.setVisible(bool(text))
            label.raise_()
            label.resize(max(100, frame_w - 40), 40)
            y = frame_h - (i + 1) * 50
            label.move(20, y)


    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_F:
            if self.isFullScreen():
                self.showNormal()
            else:
                self.showFullScreen()



if __name__ == "__main__":
    app = QApplication(sys.argv)
    player = VideoPlayer()
    player.show()
    sys.exit(app.exec())
