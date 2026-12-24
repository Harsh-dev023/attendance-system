"""RTSP address templates for common CCTV brands.

Check the camera or NVR manual if one doesn't work: firmware versions differ.
"main" is the full-resolution stream; "sub" is a smaller one that uses much less
CPU and is usually enough when the camera is close to the door.
"""
from __future__ import annotations

from urllib.parse import quote

PRESETS = {
    # channel 1 main = 101, sub = 102; NVR channel 5 main = 501
    "hikvision": ("rtsp://{auth}{host}:{port}/Streaming/Channels/{channel}{stream_hik}", 554),
    # Dahua and CP Plus (CP Plus NVRs are mostly Dahua-based)
    "dahua": ("rtsp://{auth}{host}:{port}/cam/realmonitor?channel={channel}&subtype={stream_dahua}", 554),
    "cpplus": ("rtsp://{auth}{host}:{port}/cam/realmonitor?channel={channel}&subtype={stream_dahua}", 554),
    "uniview": ("rtsp://{auth}{host}:{port}/unicast/c{channel}/s{stream_num}/live", 554),
    "tplink": ("rtsp://{auth}{host}:{port}/stream{stream_tapo}", 554),  # Tapo / VIGI
    "axis": ("rtsp://{auth}{host}:{port}/axis-media/media.amp?videocodec=h264&camera={channel}", 554),
    "generic": ("rtsp://{auth}{host}:{port}/", 554),
}


def build_url(preset: str, host: str, user: str | None = None, password: str | None = None, channel: int = 1,
              stream: str = "main", port: int | None = None) -> str:
    if preset not in PRESETS:
        raise ValueError(f"Unknown preset '{preset}'. Choose from: {', '.join(sorted(PRESETS))}")
    if stream not in ("main", "sub"):
        raise ValueError("stream must be main or sub")
    template, default_port = PRESETS[preset]
    auth = ""
    if user:
        auth = quote(user, safe="") + (f":{quote(password, safe='')}" if password else "") + "@"
    sub = stream == "sub"
    return template.format(
        auth=auth, host=host, port=port or default_port, channel=channel,
        stream_hik="02" if sub else "01", stream_dahua=1 if sub else 0, stream_num=1 if sub else 0,
        stream_tapo=2 if sub else 1,
    )
