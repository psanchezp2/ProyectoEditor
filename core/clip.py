import uuid
from dataclasses import dataclass, field


@dataclass
class Clip:
    source_path: str
    source_start: float       # seconds from start of source file
    source_end: float         # seconds from start of source file
    source_duration: float    # total duration of source file
    timeline_pos: float = 0.0
    track: int = 0            # 0 = principal, 1 = overlay/PiP
    overlay_x: float = 0.70  # normalized 0-1 within output frame
    overlay_y: float = 0.70
    overlay_w: float = 0.28  # normalized width of PiP
    overlay_h: float = 0.28  # normalized height of PiP
    clip_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    @property
    def duration(self) -> float:
        return self.source_end - self.source_start

    @property
    def timeline_end(self) -> float:
        return self.timeline_pos + self.duration
