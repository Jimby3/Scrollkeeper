import io
import time
import wave

import discord.sinks

SAMPLE_RATE = 48000
CHANNELS = 2
SAMPLE_WIDTH = 2  # 16-bit PCM


class TimedSink(discord.sinks.Sink):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._session_start: float = time.monotonic()
        self._pcm: dict[int, bytearray] = {}
        self._offsets: dict[int, float] = {}

    @discord.sinks.Filters.container
    def write(self, data: bytes, user: int) -> None:
        if user not in self._pcm:
            self._pcm[user] = bytearray()
            self._offsets[user] = time.monotonic() - self._session_start
        self._pcm[user].extend(data)

    def cleanup(self) -> None:
        self.finished = True
        self._pcm.clear()
        self._offsets.clear()

    @property
    def user_ids(self) -> list[int]:
        return list(self._pcm.keys())

    def offset_for(self, user_id: int) -> float:
        return self._offsets.get(user_id, 0.0)

    def to_wav(self, user_id: int) -> io.BytesIO:
        if user_id not in self._pcm:
            raise ValueError(f"No audio recorded for user {user_id}")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(SAMPLE_WIDTH)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(bytes(self._pcm[user_id]))
        buf.seek(0)
        return buf
