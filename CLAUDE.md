# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install dependencies (only PySide6 needed; FFmpeg is a system tool)
pip install -r requirements.txt

# Run the app
python main.py
```

FFmpeg must be installed separately and available in PATH. The app shows a blocking error dialog on startup if `ffprobe` is not found.

## Architecture

The app is a non-linear video editor modeled after Clipchamp. It has two runtime layers:

**`core/`** — pure logic, no Qt imports  
- `clip.py` — `Clip` dataclass: maps a segment of a source file (`source_start`/`source_end`) to a position on the timeline (`timeline_pos`). `duration` and `timeline_end` are computed properties.  
- `video_processor.py` — all FFmpeg calls via `subprocess`. Export is a two-pass process: each clip is re-encoded to a temp MP4 (`libx264 + aac`), then all temps are concatenated with the FFmpeg concat demuxer and cleaned up in the `finally` block.

**`ui/`** — Qt widgets  
- `timeline_widget.py` — fully custom `QWidget` with manual `paintEvent`. Owns `_clips` as the source of truth during a drag. Emits `seek_video(path, src_seconds)` on playhead move and `clips_changed(list)` on mouse release. Drag state machine uses `_drag` string (`'playhead'|'move'|'trim_l'|'trim_r'`). Zoom is `_pps` (pixels-per-second), changed by the mouse wheel. Layout constants `RULER_H` and `CLIP_H` are imported by `main_window.py` to size the scroll area.  
- `preview_widget.py` — wraps `QMediaPlayer` + `QVideoWidget`. `load_and_seek(path, seconds)` swaps the source only when the path changes. A 80 ms `QTimer` drives seek-bar and time-label updates.  
- `main_window.py` — wires timeline → preview via `seek_video` signal. Owns the canonical `_clips` list, which it hands to `timeline.set_clips()` on import and receives back via `clips_changed`. Export runs in `_ExportWorker(QThread)` to keep the UI responsive.

## Signal flow

```
TimelineWidget.seek_video  ──→  PreviewWidget.load_and_seek
TimelineWidget.clips_changed ──→ MainWindow._on_clips_changed  (updates self._clips)
MainWindow  ──→  timeline.set_clips()  (pushes canonical list after import)
```

## Key constraints

- `Clip` is a mutable dataclass; `TimelineWidget` mutates clip fields directly during a drag and only emits `clips_changed` on `mouseReleaseEvent`.
- `trim_r` is clamped to `clip.source_duration` (the original file length) to prevent requesting frames that don't exist.
- The concat demuxer requires all intermediate clips to share the same codec/resolution. Re-encoding every segment to `libx264` ensures this.
- All temp files use the `pe_` prefix in `tempfile.gettempdir()` and are deleted in a `finally` block even on FFmpeg failure.
