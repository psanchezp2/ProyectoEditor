from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)


class PreviewWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._bg_path = ""
        self._ov_path = ""
        self._ov_clip = None        # current overlay Clip object
        self._ov_drag_start: QPoint | None = None
        self._ov_orig_tl: QPoint = QPoint(0, 0)
        self._user_seeking = False

        self._setup_ui()
        self._setup_players()

        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Video container — children are positioned absolutely
        self._container = QWidget()
        self._container.setStyleSheet("background: #000;")
        self._container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._container.installEventFilter(self)
        outer.addWidget(self._container, 1)

        # Background (main) video widget
        self._bg_video = QVideoWidget(self._container)
        self._bg_video.setStyleSheet("background: #000;")

        # Overlay (PiP) video widget
        self._ov_video = QVideoWidget(self._container)
        self._ov_video.setStyleSheet(
            "background: #111; border: 2px solid rgba(0, 160, 255, 160);"
        )
        self._ov_video.setCursor(Qt.SizeAllCursor)
        self._ov_video.setVisible(False)
        self._ov_video.raise_()
        self._ov_video.installEventFilter(self)

        # Control bar
        bar = QWidget()
        bar.setStyleSheet("background: #222;")
        bar_l = QVBoxLayout(bar)
        bar_l.setContentsMargins(10, 6, 10, 8)
        bar_l.setSpacing(4)

        self.seek_bar = QSlider(Qt.Horizontal)
        self.seek_bar.setRange(0, 10000)
        self.seek_bar.setStyleSheet(
            "QSlider::groove:horizontal { background:#444; height:4px; border-radius:2px; }"
            "QSlider::handle:horizontal { background:#0078d4; width:12px; height:12px;"
            "                             margin:-4px 0; border-radius:6px; }"
            "QSlider::sub-page:horizontal { background:#0078d4; border-radius:2px; }"
        )
        self.seek_bar.sliderPressed.connect(lambda: setattr(self, "_user_seeking", True))
        self.seek_bar.sliderReleased.connect(self._on_seek_released)
        bar_l.addWidget(self.seek_bar)

        row = QHBoxLayout()
        self.play_btn = QPushButton("▶")
        self.play_btn.setFixedSize(34, 28)
        self.play_btn.setStyleSheet(
            "QPushButton { background:#333; color:white; border:none; border-radius:4px; font-size:14px; }"
            "QPushButton:hover { background:#444; }"
        )
        self.play_btn.clicked.connect(self.toggle_play)
        row.addWidget(self.play_btn)

        self.time_label = QLabel("0:00 / 0:00")
        self.time_label.setStyleSheet("color:#bbb; font-size:12px; margin-left:6px;")
        row.addWidget(self.time_label)
        row.addStretch()

        row.addWidget(QLabel("🔊"))
        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(80)
        self.vol_slider.setFixedWidth(80)
        self.vol_slider.setStyleSheet(
            "QSlider::groove:horizontal { background:#444; height:4px; border-radius:2px; }"
            "QSlider::handle:horizontal { background:#aaa; width:10px; height:10px;"
            "                             margin:-3px 0; border-radius:5px; }"
        )
        self.vol_slider.valueChanged.connect(lambda v: self._bg_audio.setVolume(v / 100.0))
        row.addWidget(self.vol_slider)

        bar_l.addLayout(row)
        outer.addWidget(bar)

    def _setup_players(self):
        self._bg_player = QMediaPlayer(self)
        self._bg_audio = QAudioOutput(self)
        self._bg_player.setAudioOutput(self._bg_audio)
        self._bg_player.setVideoOutput(self._bg_video)
        self._bg_audio.setVolume(0.8)
        self._bg_player.playbackStateChanged.connect(self._on_state_changed)

        self._ov_player = QMediaPlayer(self)
        self._ov_player.setVideoOutput(self._ov_video)

    # ── public API ────────────────────────────────────────────────────────────

    def load_and_seek(self, path: str, seconds: float):
        if path != self._bg_path:
            self._bg_path = path
            self._bg_player.setSource(QUrl.fromLocalFile(path))
        self._bg_player.setPosition(int(seconds * 1000))

    def load_overlay(self, path: str, seconds: float, clip: object):
        self._ov_clip = clip
        if path != self._ov_path:
            self._ov_path = path
            self._ov_player.setSource(QUrl.fromLocalFile(path))
        self._ov_player.setPosition(int(seconds * 1000))
        self._ov_video.setVisible(True)
        self._ov_video.raise_()
        self._position_overlay()

    def hide_overlay(self):
        self._ov_video.setVisible(False)
        self._ov_clip = None

    def refresh_overlay(self):
        """Re-apply overlay geometry when size changes externally (e.g. PiP size buttons)."""
        self._position_overlay()

    def toggle_play(self):
        if self._bg_player.playbackState() == QMediaPlayer.PlayingState:
            self._bg_player.pause()
            self._ov_player.pause()
        else:
            self._bg_player.play()
            if self._ov_clip:
                self._ov_player.play()

    # ── overlay positioning ───────────────────────────────────────────────────

    def _position_overlay(self):
        if not self._ov_clip or not self._ov_video.isVisible():
            return
        cw = self._container.width()
        ch = self._container.height()
        if cw == 0 or ch == 0:
            return
        ow = max(40, int(self._ov_clip.overlay_w * cw))
        oh = max(24, int(self._ov_clip.overlay_h * ch))
        ox = max(0, min(int(self._ov_clip.overlay_x * cw), cw - ow))
        oy = max(0, min(int(self._ov_clip.overlay_y * ch), ch - oh))
        self._ov_video.setGeometry(ox, oy, ow, oh)
        self._ov_video.raise_()

    # ── event filter (container resize + overlay drag) ────────────────────────

    def eventFilter(self, obj, event):
        if obj is self._container:
            if event.type() == QEvent.Type.Resize:
                self._bg_video.setGeometry(0, 0, obj.width(), obj.height())
                self._position_overlay()
                return False

        elif obj is self._ov_video:
            if event.type() == QEvent.Type.MouseButtonPress:
                self._ov_drag_start = QPoint(event.pos())
                self._ov_orig_tl = self._ov_video.pos()
                return True
            elif event.type() == QEvent.Type.MouseMove:
                if self._ov_drag_start is not None:
                    delta = event.pos() - self._ov_drag_start
                    cw = self._container.width()
                    ch = self._container.height()
                    nx = max(0, min(self._ov_orig_tl.x() + delta.x(), cw - self._ov_video.width()))
                    ny = max(0, min(self._ov_orig_tl.y() + delta.y(), ch - self._ov_video.height()))
                    self._ov_video.move(nx, ny)
                    if self._ov_clip:
                        self._ov_clip.overlay_x = nx / cw
                        self._ov_clip.overlay_y = ny / ch
                    return True
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self._ov_drag_start = None
                return True

        return super().eventFilter(obj, event)

    # ── slots ─────────────────────────────────────────────────────────────────

    def _on_seek_released(self):
        self._user_seeking = False
        dur = self._bg_player.duration()
        if dur > 0:
            pos = int(self.seek_bar.value() / 10000 * dur)
            self._bg_player.setPosition(pos)

    def _on_state_changed(self, state):
        self.play_btn.setText("⏸" if state == QMediaPlayer.PlayingState else "▶")

    def _tick(self):
        dur = self._bg_player.duration()
        pos = self._bg_player.position()
        if not self._user_seeking and dur > 0:
            self.seek_bar.setValue(int(pos / dur * 10000))
        self.time_label.setText(f"{_fmt(pos / 1000)} / {_fmt(dur / 1000)}")


def _fmt(s: float) -> str:
    s = int(max(0, s))
    m, s = divmod(s, 60)
    return f"{m}:{s:02d}"
