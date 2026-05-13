from __future__ import annotations

import os
from typing import List, Optional

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygon
from PySide6.QtWidgets import QSizePolicy, QWidget

from core.clip import Clip

# Layout constants (also imported by main_window)
RULER_H = 28
CLIP_H = 68
TRACK_COUNT = 2
HANDLE_W = 10
DEFAULT_PPS = 80.0   # pixels per second

TRACK_COLORS = [
    QColor(0, 120, 215),
    QColor(16, 137, 62),
    QColor(202, 80, 16),
    QColor(136, 23, 152),
    QColor(0, 153, 188),
    QColor(186, 0, 70),
]

_TRACK_BG = [QColor(36, 36, 36), QColor(28, 24, 36)]
_TRACK_LABEL = ["Pista principal", "Overlay / PiP  —  arrastra aquí"]


class TimelineWidget(QWidget):
    seek_video = Signal(str, float)          # base clip: path, source_seconds
    seek_overlay = Signal(str, float, object)  # overlay clip: path, source_seconds, Clip
    seek_overlay_hidden = Signal()           # no overlay clip at playhead
    clips_changed = Signal(list)
    selection_changed = Signal(object)       # selected Clip or None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(RULER_H + CLIP_H * TRACK_COUNT + 16)
        self.setMouseTracking(True)

        self._clips: List[Clip] = []
        self._selected: Optional[str] = None
        self._playhead: float = 0.0
        self._pps: float = DEFAULT_PPS

        # drag state
        self._drag: Optional[str] = None       # 'playhead'|'move'|'trim_l'|'trim_r'
        self._drag_cid: Optional[str] = None
        self._drag_ox: int = 0
        self._drag_ot: float = 0.0             # original timeline_pos
        self._drag_os: float = 0.0             # original source_start
        self._drag_oe: float = 0.0             # original source_end

    # ── public ───────────────────────────────────────────────────────────────

    def set_clips(self, clips: List[Clip]):
        self._clips = list(clips)
        self._refresh_width()
        self.update()

    def split_at_playhead(self):
        t = self._playhead
        for clip in list(self._clips):
            if clip.timeline_pos < t < clip.timeline_end - 0.05:
                offset = t - clip.timeline_pos
                orig_end = clip.source_end
                clip.source_end = clip.source_start + offset

                right = Clip(
                    source_path=clip.source_path,
                    source_start=clip.source_start + offset,
                    source_end=orig_end,
                    source_duration=clip.source_duration,
                    timeline_pos=t,
                    track=clip.track,
                    overlay_x=clip.overlay_x,
                    overlay_y=clip.overlay_y,
                    overlay_w=clip.overlay_w,
                    overlay_h=clip.overlay_h,
                )
                self._clips.append(right)
                self._clips.sort(key=lambda c: c.timeline_pos)
                self._emit_clips()
                self.update()
                return

    def delete_selected(self):
        if self._selected:
            self._clips = [c for c in self._clips if c.clip_id != self._selected]
            self._selected = None
            self._emit_clips()
            self.selection_changed.emit(None)
            self.update()

    # ── coordinate helpers ───────────────────────────────────────────────────

    def _tx(self, t: float) -> int:
        return int(t * self._pps)

    def _xt(self, x: int) -> float:
        return max(0.0, x / self._pps)

    def _clip_rect(self, clip: Clip) -> QRect:
        x = self._tx(clip.timeline_pos)
        w = max(HANDLE_W * 2 + 4, int(clip.duration * self._pps))
        y = RULER_H + clip.track * CLIP_H
        return QRect(x, y, w, CLIP_H)

    def _clip_at(self, p: QPoint) -> Optional[Clip]:
        for c in reversed(self._clips):
            if self._clip_rect(c).contains(p):
                return c
        return None

    def _drag_mode_for(self, clip: Clip, p: QPoint) -> str:
        r = self._clip_rect(clip)
        if p.x() - r.left() <= HANDLE_W:
            return "trim_l"
        if r.right() - p.x() <= HANDLE_W:
            return "trim_r"
        return "move"

    def _color_for(self, clip: Clip) -> QColor:
        idx = next((i for i, c in enumerate(self._clips) if c.clip_id == clip.clip_id), 0)
        return TRACK_COLORS[idx % len(TRACK_COLORS)]

    def _track_for_y(self, y: int) -> int:
        t = (y - RULER_H) // CLIP_H
        return max(0, min(TRACK_COUNT - 1, t))

    # ── painting ─────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W = self.width()
        H = self.height()

        p.fillRect(0, 0, W, H, QColor(22, 22, 22))
        self._draw_ruler(p, W)

        # Track backgrounds and labels
        for track in range(TRACK_COUNT):
            y = RULER_H + track * CLIP_H
            p.fillRect(0, y, W, CLIP_H, _TRACK_BG[track])
            clips_in_track = [c for c in self._clips if c.track == track]
            if not clips_in_track:
                p.setFont(QFont("Segoe UI", 8))
                p.setPen(QPen(QColor(65, 65, 65)))
                p.drawText(QRect(8, y, W - 8, CLIP_H),
                           Qt.AlignVCenter | Qt.AlignLeft | Qt.TextSingleLine,
                           _TRACK_LABEL[track])

        # Track separator lines
        p.setPen(QPen(QColor(55, 55, 55)))
        p.drawLine(0, RULER_H, W, RULER_H)
        for track in range(1, TRACK_COUNT + 1):
            p.drawLine(0, RULER_H + track * CLIP_H, W, RULER_H + track * CLIP_H)

        for clip in self._clips:
            self._draw_clip(p, clip)

        # Playhead
        ph = self._tx(self._playhead)
        p.setPen(QPen(QColor(255, 60, 60), 2))
        p.drawLine(ph, 0, ph, H)
        p.setBrush(QColor(255, 60, 60))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygon([QPoint(ph - 6, 0), QPoint(ph + 6, 0), QPoint(ph, 14)]))

    def _draw_ruler(self, p: QPainter, width: int):
        p.fillRect(0, 0, width, RULER_H, QColor(32, 32, 32))
        p.setFont(QFont("Segoe UI", 8))

        interval = 1.0
        if self._pps < 40:
            interval = 5.0
        if self._pps < 15:
            interval = 10.0

        t = 0.0
        while self._tx(t) < width + 120:
            x = self._tx(t)
            p.setPen(QPen(QColor(90, 90, 90)))
            p.drawLine(x, RULER_H - 8, x, RULER_H)
            p.setPen(QPen(QColor(140, 140, 140)))
            p.drawText(x + 3, RULER_H - 9, _fmt(t))
            t += interval

    def _draw_clip(self, p: QPainter, clip: Clip):
        r = self._clip_rect(clip)
        color = self._color_for(clip)
        sel = clip.clip_id == self._selected

        p.fillRect(r.adjusted(3, 3, 3, 3), QColor(0, 0, 0, 60))

        body_color = color.lighter(130) if sel else color
        p.fillRect(r, body_color)
        p.fillRect(r.x(), r.y(), r.width(), 4, color.lighter(160))

        pen = QPen(Qt.white if sel else QColor(255, 255, 255, 50))
        pen.setWidth(2 if sel else 1)
        p.setPen(pen)
        p.drawRect(r)

        handle_bg = QColor(255, 255, 255, 100)
        p.fillRect(r.x(), r.y(), HANDLE_W, r.height(), handle_bg)
        p.fillRect(r.right() - HANDLE_W + 1, r.y(), HANDLE_W, r.height(), handle_bg)

        p.setPen(Qt.white)
        font = QFont("Segoe UI", 9)
        font.setBold(True)
        p.setFont(font)
        name = os.path.basename(clip.source_path)
        inner = r.adjusted(HANDLE_W + 4, 5, -HANDLE_W - 4, -5)
        p.drawText(inner, Qt.AlignLeft | Qt.AlignTop | Qt.TextSingleLine, name)

        font.setBold(False)
        font.setPointSize(8)
        p.setFont(font)
        p.setPen(QColor(220, 220, 220, 180))
        p.drawText(inner, Qt.AlignLeft | Qt.AlignBottom | Qt.TextSingleLine, _fmt(clip.duration))

    # ── mouse events ─────────────────────────────────────────────────────────

    def mousePressEvent(self, event):
        pos = event.pos()

        if pos.y() < RULER_H:
            self._drag = "playhead"
            self._move_playhead(pos.x())
            return

        clip = self._clip_at(pos)
        if clip:
            self._selected = clip.clip_id
            self._drag = self._drag_mode_for(clip, pos)
            self._drag_cid = clip.clip_id
            self._drag_ox = pos.x()
            self._drag_ot = clip.timeline_pos
            self._drag_os = clip.source_start
            self._drag_oe = clip.source_end
            self.selection_changed.emit(clip)
        else:
            self._selected = None
            self._drag = "playhead"
            self._move_playhead(pos.x())
            self.selection_changed.emit(None)

        self.update()

    def mouseMoveEvent(self, event):
        pos = event.pos()

        if self._drag == "playhead":
            self._move_playhead(pos.x())
            return

        if not self._drag or not self._drag_cid:
            clip = self._clip_at(pos)
            if clip:
                mode = self._drag_mode_for(clip, pos)
                self.setCursor(Qt.SizeHorCursor if mode != "move" else Qt.SizeAllCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
            return

        clip = next((c for c in self._clips if c.clip_id == self._drag_cid), None)
        if not clip:
            return

        dt = (pos.x() - self._drag_ox) / self._pps

        if self._drag == "move":
            clip.timeline_pos = max(0.0, self._drag_ot + dt)
            clip.track = self._track_for_y(pos.y())

        elif self._drag == "trim_l":
            new_src = max(0.0, min(self._drag_os + dt, self._drag_oe - 0.1))
            trimmed = new_src - self._drag_os
            clip.source_start = new_src
            clip.timeline_pos = max(0.0, self._drag_ot + trimmed)

        elif self._drag == "trim_r":
            new_end = max(self._drag_os + 0.1, min(self._drag_oe + dt, clip.source_duration))
            clip.source_end = new_end

        self._refresh_width()
        self.update()

    def mouseReleaseEvent(self, event):
        if self._drag and self._drag != "playhead":
            self._emit_clips()
        self._drag = None
        self._drag_cid = None

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self._pps = max(8.0, min(400.0, self._pps * factor))
        self._refresh_width()
        self.update()

    # ── helpers ──────────────────────────────────────────────────────────────

    def _move_playhead(self, x: int):
        self._playhead = self._xt(x)
        self._emit_seek()
        self.update()

    def _emit_seek(self):
        t = self._playhead

        for clip in self._clips:
            if clip.track == 0 and clip.timeline_pos <= t <= clip.timeline_end:
                src_t = clip.source_start + (t - clip.timeline_pos)
                self.seek_video.emit(clip.source_path, src_t)
                break

        overlay_found = False
        for clip in self._clips:
            if clip.track > 0 and clip.timeline_pos <= t <= clip.timeline_end:
                src_t = clip.source_start + (t - clip.timeline_pos)
                self.seek_overlay.emit(clip.source_path, src_t, clip)
                overlay_found = True
                break
        if not overlay_found:
            self.seek_overlay_hidden.emit()

    def _emit_clips(self):
        self.clips_changed.emit(list(self._clips))

    def _refresh_width(self):
        if self._clips:
            max_t = max(c.timeline_end for c in self._clips)
            self.setMinimumWidth(self._tx(max_t) + 300)
        self.update()


def _fmt(s: float) -> str:
    s = int(max(0, s))
    m, s = divmod(s, 60)
    return f"{m}:{s:02d}"
