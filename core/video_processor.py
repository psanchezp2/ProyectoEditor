import json
import os
import subprocess
import tempfile
import time
from typing import List

from .clip import Clip


class VideoProcessor:
    @staticmethod
    def probe(path: str) -> dict:
        cmd = [
            "ffprobe", "-v", "quiet",
            "-print_format", "json",
            "-show_format", "-show_streams",
            path,
        ]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"ffprobe error: {r.stderr.strip()}")
        return json.loads(r.stdout)

    @staticmethod
    def get_duration(path: str) -> float:
        info = VideoProcessor.probe(path)
        return float(info["format"]["duration"])

    @staticmethod
    def has_audio(path: str) -> bool:
        info = VideoProcessor.probe(path)
        return any(s.get("codec_type") == "audio" for s in info.get("streams", []))

    @staticmethod
    def _render_base(clips: list, output_path: str, stamp: int) -> bool:
        """Re-encode and concatenate base-track clips into a single MP4."""
        tmp = tempfile.gettempdir()
        temp_files: list[str] = []
        concat_file: str | None = None
        try:
            for i, clip in enumerate(clips):
                tf = os.path.join(tmp, f"pe_clip_{stamp}_{i}.mp4")
                temp_files.append(tf)
                audio_opts = (
                    ["-c:a", "aac", "-strict", "-2"]
                    if VideoProcessor.has_audio(clip.source_path)
                    else ["-an"]
                )
                cmd = [
                    "ffmpeg", "-y",
                    "-ss", str(clip.source_start),
                    "-i", clip.source_path,
                    "-t", str(clip.duration),
                    "-c:v", "libx264", "-preset", "fast",
                ] + audio_opts + ["-avoid_negative_ts", "1", tf]
                r = subprocess.run(cmd, capture_output=True)
                if r.returncode != 0:
                    return False

            concat_file = os.path.join(tmp, f"pe_concat_{stamp}.txt")
            with open(concat_file, "w", encoding="utf-8") as f:
                for tf in temp_files:
                    f.write(f"file '{tf.replace(chr(92), '/')}'\n")

            r = subprocess.run([
                "ffmpeg", "-y",
                "-f", "concat", "-safe", "0",
                "-i", concat_file,
                "-c", "copy",
                output_path,
            ], capture_output=True)
            return r.returncode == 0

        finally:
            for tf in temp_files:
                try:
                    if os.path.exists(tf):
                        os.unlink(tf)
                except OSError:
                    pass
            if concat_file and os.path.exists(concat_file):
                try:
                    os.unlink(concat_file)
                except OSError:
                    pass

    @staticmethod
    def _timeline_to_rendered(t: float, base_clips: list) -> float:
        """Map a timeline timestamp to the equivalent timestamp in the rendered base video."""
        rendered = 0.0
        for clip in base_clips:
            if clip.timeline_end <= t:
                rendered += clip.duration
            elif clip.timeline_pos < t:
                rendered += t - clip.timeline_pos
                break
        return rendered

    @staticmethod
    def export(clips: List[Clip], output_path: str) -> bool:
        if not clips:
            return False

        base_clips = sorted([c for c in clips if c.track == 0], key=lambda c: c.timeline_pos)
        overlay_clips = sorted([c for c in clips if c.track > 0], key=lambda c: c.timeline_pos)

        if not base_clips:
            raise RuntimeError("El timeline no tiene clips en la pista principal.")

        stamp = int(time.time())
        tmp = tempfile.gettempdir()

        if not overlay_clips:
            return VideoProcessor._render_base(base_clips, output_path, stamp)

        # ── overlay export ────────────────────────────────────────────────────
        base_tmp = os.path.join(tmp, f"pe_base_{stamp}.mp4")
        ov_tmps: list[str] = []

        try:
            if not VideoProcessor._render_base(base_clips, base_tmp, stamp + 1000):
                return False

            info = VideoProcessor.probe(base_tmp)
            vs = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
            out_w = int(vs["width"]) if vs else 1920
            out_h = int(vs["height"]) if vs else 1080
            audio_ok = VideoProcessor.has_audio(base_tmp)

            for i, ov in enumerate(overlay_clips):
                ov_tmp = os.path.join(tmp, f"pe_ov_{stamp}_{i}.mp4")
                ov_tmps.append(ov_tmp)
                r = subprocess.run([
                    "ffmpeg", "-y",
                    "-ss", str(ov.source_start),
                    "-t", str(ov.duration),
                    "-i", ov.source_path,
                    "-c:v", "libx264", "-preset", "fast", "-an",
                    ov_tmp,
                ], capture_output=True)
                if r.returncode != 0:
                    return False

            all_inputs: list[str] = []
            for p in [base_tmp] + ov_tmps:
                all_inputs += ["-i", p]

            filter_parts: list[str] = []
            prev = "[0:v]"
            for i, ov in enumerate(overlay_clips):
                ow_px = max(2, int(ov.overlay_w * out_w))
                oh_px = max(2, int(ov.overlay_h * out_h))
                ox_px = int(ov.overlay_x * out_w)
                oy_px = int(ov.overlay_y * out_h)
                r_start = VideoProcessor._timeline_to_rendered(ov.timeline_pos, base_clips)
                r_end = VideoProcessor._timeline_to_rendered(ov.timeline_end, base_clips)
                out_lbl = "[vout]" if i == len(overlay_clips) - 1 else f"[v{i}]"
                filter_parts.append(
                    f"[{i+1}:v]scale={ow_px}:{oh_px},"
                    f"setpts=PTS-STARTPTS+{r_start}/TB[ov{i}];"
                    f"{prev}[ov{i}]overlay=x={ox_px}:y={oy_px}:"
                    f"enable='between(t,{r_start},{r_end})'{out_lbl}"
                )
                prev = out_lbl

            cmd = ["ffmpeg", "-y"] + all_inputs + [
                "-filter_complex", ";".join(filter_parts),
                "-map", "[vout]",
            ]
            if audio_ok:
                cmd += ["-map", "0:a"]
            cmd += ["-c:v", "libx264", "-preset", "fast", "-c:a", "aac", output_path]

            r = subprocess.run(cmd, capture_output=True)
            return r.returncode == 0

        finally:
            for f in [base_tmp] + ov_tmps:
                try:
                    if os.path.exists(f):
                        os.unlink(f)
                except OSError:
                    pass
