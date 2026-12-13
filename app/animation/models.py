"""Configuration snapshots and media metadata shared by GUI and services."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from math import ceil, isfinite
from typing import Any

FORMATS = {"GIF": ".gif", "APNG": ".png", "WebP": ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".wmv", ".m4v"}
SPEEDS = [0.25, 0.5, 0.75, 1.0, 2.0, 3.0, 4.0, 5.0]
RESOLUTIONS = ["Original", "2160p", "1440p", "1080p", "720p", "480p", "360p", "Custom"]
FPS_CHOICES = ["Original", "5 FPS", "10 FPS", "15 FPS", "20 FPS", "24 FPS", "25 FPS", "30 FPS", "50 FPS", "60 FPS", "Custom"]


def number(value: Any, default: float, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return default
    try:
        return min(high, max(low, value)) if isfinite(value) else default
    except OverflowError:
        return default


@dataclass
class FormatSettings:
    resolution: str = "Original"
    width: int = 1920
    height: int = 1080
    lock_aspect: bool = True
    fps: str = "Original"
    custom_fps: float = 29.97
    speed: str = "1x"
    custom_speed: float = 1.0
    loop: str = "Infinite"
    loop_count: int = 1
    reverse: bool = False
    gif_quality: str = "Maximum Quality"
    palette: str = "Global Palette"
    colors: str = "256"
    dithering: str = "Sierra"
    apng_effort: str = "Balanced"
    webp_mode: str = "Lossless"
    webp_quality: int = 100
    webp_effort: str = "Fast"

    @classmethod
    def from_dict(cls, data: Any) -> FormatSettings:
        result = cls()
        if not isinstance(data, dict):
            return result
        choices = {
            "resolution": RESOLUTIONS, "fps": FPS_CHOICES,
            "speed": [f"{s:g}x" for s in SPEEDS] + ["Custom"],
            "loop": ["Infinite", "Play Once", "Custom"],
            "gif_quality": ["Maximum Quality", "Standard Quality", "Custom"],
            "palette": ["Global Palette", "Per-Frame Palette"],
            "colors": ["256", "128", "64", "32", "16"],
            "dithering": ["Sierra", "Floyd-Steinberg", "Bayer", "None"],
            "apng_effort": ["Fast", "Balanced", "Maximum"],
            "webp_effort": ["Fast", "Balanced", "Maximum"],
            "webp_mode": ["Lossless", "Lossy"],
        }
        for key, allowed in choices.items():
            if isinstance(data.get(key), str) and data[key] in allowed:
                setattr(result, key, data[key])
        for key in ("lock_aspect", "reverse"):
            if isinstance(data.get(key), bool):
                setattr(result, key, data[key])
        for key, low, high in (("width", 1, 32768), ("height", 1, 32768), ("loop_count", 1, 999999), ("webp_quality", 1, 100)):
            setattr(result, key, int(number(data.get(key), getattr(result, key), low, high)))
        for key, low, high in (("custom_fps", 0.001, 1000), ("custom_speed", 0.001, 100)):
            setattr(result, key, float(number(data.get(key), getattr(result, key), low, high)))
        return result

    def resize_custom(self, media: MediaInfo, axis: str, value: int, *, aspect=None) -> FormatSettings:
        """Update an edited dimension, using display aspect (including SAR and rotation)."""
        if axis not in ("width", "height"):
            raise ValueError("The edited dimension must be width or height.")
        bound = lambda dimension: max(1, min(32768, round(dimension)))
        value = bound(value)
        if not self.lock_aspect:
            return replace(self, **{axis: value})
        if aspect is None:
            aspect = media.display_aspect or (
                media.width / media.height if media.width and media.height else self.width / self.height)
        if not isfinite(aspect) or aspect <= 0:
            raise ValueError("Aspect ratio must be positive and finite.")
        if axis == "width":
            return replace(self, width=value, height=bound(value / aspect))
        return replace(self, height=value, width=bound(value * aspect))

    def with_gif_quality(self, quality: str) -> FormatSettings:
        if quality == "Custom":
            return replace(self, gif_quality=quality)
        if quality == "Maximum Quality":
            return replace(self, gif_quality=quality, palette="Global Palette", colors="256", dithering="Sierra")
        if quality == "Standard Quality":
            return replace(self, gif_quality=quality, palette="Global Palette", colors="128",
                           dithering="Floyd-Steinberg")
        raise ValueError("Unknown GIF quality preset.")

    @property
    def playback_speed(self) -> float:
        return self.custom_speed if self.speed == "Custom" else float(self.speed[:-1])


@dataclass
class AppSettings:
    output_format: str = "GIF"
    formats: dict[str, FormatSettings] = field(default_factory=lambda: {k: FormatSettings() for k in FORMATS})
    output_folder: str = ""
    preview_speed: float = 1.0
    play_selected_range: bool = False
    loop_preview: bool = True
    advanced_expanded: bool = False
    basic_expanded: bool = True
    geometry: str = ""
    splitter: list[int] = field(default_factory=lambda: [980, 340])

    @property
    def current(self) -> FormatSettings:
        return self.formats[self.output_format]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> AppSettings:
        result = cls()
        if not isinstance(data, dict):
            return result
        if isinstance(data.get("output_format"), str) and data["output_format"] in FORMATS:
            result.output_format = data["output_format"]
        if isinstance(data.get("formats"), dict):
            result.formats = {k: FormatSettings.from_dict(data["formats"].get(k)) for k in FORMATS}
        for key in ("output_folder", "geometry"):
            if isinstance(data.get(key), str):
                setattr(result, key, data[key])
        for key in ("advanced_expanded", "basic_expanded", "play_selected_range", "loop_preview"):
            if isinstance(data.get(key), bool):
                setattr(result, key, data[key])
        if data.get("preview_speed") in SPEEDS:
            result.preview_speed = data["preview_speed"]
        sizes = data.get("splitter")
        if isinstance(sizes, list) and len(sizes) == 2 and all(type(x) is int and 100 <= x <= 10000 for x in sizes):
            result.splitter = sizes
        return result


@dataclass(frozen=True)
class MediaInfo:
    path: str = ""
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    duration_ms: int | None = None
    total_frames: int | None = None
    file_size: int | None = None
    simulated: bool = False
    container: str = ""
    codec: str = ""
    pixel_format: str = ""
    time_base: str = ""
    rotation: int = 0
    display_aspect: float | None = None
    color_space: str = ""
    variable_rate: bool = False
    timing_note: str = ""


@dataclass(frozen=True)
class OutputConfiguration:
    """One self-contained request; times are source milliseconds, loops are total plays.

    Preset resolution denotes target height with source aspect ratio. Original
    remains a sentinel until real metadata is available. No automatic reduction.
    A backend must reject simulated sources and validate real metadata itself.
    """
    source_path: str
    output_path: str
    output_format: str
    settings: FormatSettings
    start_ms: int
    end_ms: int | None
    simulated_source: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def output_resolution(settings: FormatSettings, media: MediaInfo) -> tuple[int, int] | None:
    if settings.resolution == "Custom":
        return settings.width, settings.height
    if media.width is None or media.height is None:
        return None
    if settings.resolution == "Original":
        return media.width, media.height
    height = int(settings.resolution[:-1])
    return max(1, round((media.display_aspect or media.width / media.height) * height)), height


def target_fps(settings: FormatSettings, media: MediaInfo) -> float | None:
    if settings.fps == "Original":
        return media.fps
    return settings.custom_fps if settings.fps == "Custom" else float(settings.fps.split()[0])


def estimated_frames(duration_ms: float, fps: float) -> int:
    return max(1, ceil(duration_ms / 1000 * fps))


def valid_output_name(name: str) -> bool:
    # Windows file-name rules apply even when tests run on another platform.
    if not name or len(name.encode("utf-16-le", errors="surrogatepass")) // 2 > 250 or name in {".", ".."} or name.endswith((".", " ")):
        return False
    if any(c in '<>:"/\\|?*' or ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in name):
        return False
    stem = name.split(".")[0].upper()
    return stem not in {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)], *[f"LPT{i}" for i in range(1, 10)]}
