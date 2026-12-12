"""Room presets: how hard the client works to hear one voice.

``profile`` in ``client.json`` picks a preset. ``normal`` keeps the numeric
values from the config file as they are. ``classroom`` is for a single
far-field microphone in a room with other people: the voice detector is more
sensitive (quiet speech still starts a segment), the silence timeout is longer
(a teacher pauses mid-sentence), previews look further back, and the AGC boosts
quiet voices harder. The numbers in the config file act as a floor/ceiling, so
a manual setting can never make ``classroom`` less tolerant.
"""

from __future__ import annotations

from dataclasses import dataclass

PROFILES = ("normal", "classroom")


@dataclass(frozen=True)
class Tunings:
    """Recognition-side numbers derived from the config and the profile."""

    threshold: float
    silence_seconds: float
    min_seconds: float
    preview_window_seconds: float
    agc_target_rms: float
    agc_max_gain: float
    agc_loud_peak: float


def tunings_for(config) -> Tunings:
    """Return the effective tunings for ``config`` (see :data:`PROFILES`)."""
    if getattr(config, "profile", "normal") == "classroom":
        return Tunings(
            threshold=min(config.stream_threshold, 0.012),
            silence_seconds=max(config.stream_silence_seconds, 1.8),
            min_seconds=max(config.stream_min_seconds, 2.0),
            preview_window_seconds=max(config.preview_window_seconds, 6.0),
            agc_target_rms=0.12,
            agc_max_gain=12.0,
            agc_loud_peak=0.12,
        )

    return Tunings(
        threshold=config.stream_threshold,
        silence_seconds=config.stream_silence_seconds,
        min_seconds=config.stream_min_seconds,
        preview_window_seconds=config.preview_window_seconds,
        agc_target_rms=0.09,
        agc_max_gain=6.0,
        agc_loud_peak=0.15,
    )
