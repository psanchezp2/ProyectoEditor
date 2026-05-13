from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.clip import Clip
from core.video_processor import VideoProcessor
from ui.preview_widget import PreviewWidget
from ui.timeline_widget import CLIP_H, RULER_H, TRACK_COUNT, TimelineWidget


class _ExportWorker(QThread):
    finished = Signal(bool, str)

    def __init__(self, clips: list[Clip], output: str):
        super().__init__()
        self.clips = clips
        self.output = output

    def run(self):
        try:
            ok = VideoProcessor.export(self.clips, self.output)
            self.finished.emit(ok, self.output)
        except Exception as e:
            self.finished.emit(False, str(e))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ProyectoEditor")
        self.resize(1280, 780)

        self._clips: list[Clip] = []
        self._worker: _ExportWorker | None = None
        self._progress: QProgressDialog | None = None
        self._selected_clip: Clip | None = None
        self._pip_size_actions: list[QAction] = []

        self._build_ui()
        self._build_menu()
        self._build_toolbar()
        self._connect_signals()

        self.statusBar().showMessage(
            "Importa un video principal y un overlay (PiP)  •  Arrastra el PiP en la preview para reposicionarlo"
        )

    # ── layout ────────────────────────────────────────────────────────────────

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        vbox = QVBoxLayout(root)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        self.preview = PreviewWidget()
        self.preview.setMinimumHeight(280)

        self.timeline = TimelineWidget()
        self.timeline.setMinimumWidth(800)

        scroll = QScrollArea()
        scroll.setWidget(self.timeline)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        timeline_panel_h = RULER_H + CLIP_H * TRACK_COUNT + 36
        scroll.setFixedHeight(timeline_panel_h)
        scroll.setStyleSheet("QScrollArea { border: none; background: #161616; }")

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self.preview)
        splitter.addWidget(scroll)
        splitter.setSizes([520, timeline_panel_h])
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)

        vbox.addWidget(splitter)

    # ── menu & toolbar ────────────────────────────────────────────────────────

    def _build_menu(self):
        mb = self.menuBar()

        file_m = mb.addMenu("Archivo")
        self._action(file_m, "Importar video principal…", "Ctrl+I", self.on_import)
        self._action(file_m, "Importar como Overlay (PiP)…", "Ctrl+Shift+I", self.on_import_overlay)
        file_m.addSeparator()
        self._action(file_m, "Exportar…", "Ctrl+E", self.on_export)

        edit_m = mb.addMenu("Editar")
        self._action(edit_m, "Cortar en playhead", "S", self.timeline.split_at_playhead)
        self._action(edit_m, "Eliminar clip seleccionado", "Delete", self.timeline.delete_selected)

    def _build_toolbar(self):
        tb = self.addToolBar("Principal")
        tb.setMovable(False)
        tb.setStyleSheet(
            "QToolBar { background:#252525; border-bottom:1px solid #111; spacing:6px; padding:2px 4px; }"
            "QToolButton { color:white; padding:4px 10px; border-radius:4px; }"
            "QToolButton:hover { background:#3a3a3a; }"
            "QToolButton:disabled { color:#555; }"
        )

        for label, slot in [
            ("📂  Principal", self.on_import),
            ("📸  Overlay (PiP)", self.on_import_overlay),
            (None, None),
            ("✂  Cortar  [S]", self.timeline.split_at_playhead),
            ("🗑  Eliminar  [Del]", self.timeline.delete_selected),
            (None, None),
            ("💾  Exportar", self.on_export),
        ]:
            if label is None:
                tb.addSeparator()
            else:
                a = QAction(label, self)
                a.triggered.connect(slot)
                tb.addAction(a)

        # PiP size buttons (enabled only when an overlay clip is selected)
        tb.addSeparator()
        lbl = QAction("PiP:", self)
        lbl.setEnabled(False)
        tb.addAction(lbl)

        for label, w, h in [("S 20%", 0.20, 0.20), ("M 28%", 0.28, 0.28), ("L 40%", 0.40, 0.40)]:
            a = QAction(label, self)
            a.triggered.connect(lambda checked, _w=w, _h=h: self._set_pip_size(_w, _h))
            a.setEnabled(False)
            tb.addAction(a)
            self._pip_size_actions.append(a)

    def _action(self, menu, text, shortcut, slot):
        a = QAction(text, self)
        a.setShortcut(QKeySequence(shortcut))
        a.triggered.connect(slot)
        menu.addAction(a)

    # ── signals ───────────────────────────────────────────────────────────────

    def _connect_signals(self):
        self.timeline.seek_video.connect(self.preview.load_and_seek)
        self.timeline.seek_overlay.connect(self.preview.load_overlay)
        self.timeline.seek_overlay_hidden.connect(self.preview.hide_overlay)
        self.timeline.clips_changed.connect(self._on_clips_changed)
        self.timeline.selection_changed.connect(self._on_selection_changed)

    # ── slots ─────────────────────────────────────────────────────────────────

    def on_import(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Importar video principal", "",
            "Videos (*.mp4 *.avi *.mov *.mkv *.wmv *.webm *.flv *.m4v);;Todos (*.*)",
        )
        for p in paths:
            self._add_clip(p, track=0)

    def on_import_overlay(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Importar Overlay / PiP", "",
            "Videos (*.mp4 *.avi *.mov *.mkv *.wmv *.webm *.flv *.m4v);;Todos (*.*)",
        )
        for p in paths:
            self._add_clip(p, track=1)

    def _add_clip(self, path: str, track: int = 0):
        try:
            dur = VideoProcessor.get_duration(path)
        except Exception as e:
            QMessageBox.critical(self, "Error al importar", str(e))
            return

        # Place clip after the last clip on the same track
        same_track = [c for c in self._clips if c.track == track]
        pos = max((c.timeline_end for c in same_track), default=0.0)

        clip = Clip(
            source_path=path,
            source_start=0.0,
            source_end=dur,
            source_duration=dur,
            timeline_pos=pos,
            track=track,
        )
        self._clips.append(clip)
        self.timeline.set_clips(self._clips)

        if track == 0 and len([c for c in self._clips if c.track == 0]) == 1:
            self.preview.load_and_seek(path, 0.0)

        import os
        kind = "Overlay" if track == 1 else "Principal"
        self.statusBar().showMessage(f"[{kind}] {os.path.basename(path)} añadido")

    def _on_clips_changed(self, clips: list):
        self._clips = list(clips)

    def _on_selection_changed(self, clip):
        self._selected_clip = clip
        is_overlay = clip is not None and clip.track > 0
        for a in self._pip_size_actions:
            a.setEnabled(is_overlay)

    def _set_pip_size(self, w: float, h: float):
        clip = self._selected_clip
        if clip is not None and clip.track > 0:
            clip.overlay_w = w
            clip.overlay_h = h
            self.preview.refresh_overlay()

    def on_export(self):
        if not self._clips:
            QMessageBox.warning(self, "Sin clips", "El timeline está vacío.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar video", "salida.mp4", "MP4 (*.mp4);;Todos (*.*)"
        )
        if not path:
            return

        self._progress = QProgressDialog("Exportando video…", "Cancelar", 0, 0, self)
        self._progress.setWindowTitle("Exportando")
        self._progress.setWindowModality(Qt.WindowModal)
        self._progress.setCancelButton(None)
        self._progress.show()

        self._worker = _ExportWorker(list(self._clips), path)
        self._worker.finished.connect(self._on_export_done)
        self._worker.start()

    def _on_export_done(self, ok: bool, info: str):
        if self._progress:
            self._progress.close()
        if ok:
            QMessageBox.information(self, "Exportación completa", f"Video guardado en:\n{info}")
            self.statusBar().showMessage(f"Exportado: {info}")
        else:
            QMessageBox.critical(self, "Error al exportar", f"No se pudo exportar el video.\n{info}")
