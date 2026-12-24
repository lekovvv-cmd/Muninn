"""Одно распознавание в отдельном процессе. Вход — локальное видео через stdin."""

import sys
from functools import lru_cache
from io import BytesIO

import av
import numpy as np


def decode(raw):
    with av.open(
        BytesIO(raw),
        format="mov" if raw[4:8] == b"ftyp" else "webm",
        options={
            "protocol_whitelist": "pipe",
            "enable_drefs": "0",
            "use_absolute_path": "0",
        },
    ) as clip:
        if not clip.streams.audio:
            return
        stream = clip.streams.audio[0]
        stream.codec_context.thread_count = 1
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        samples = []
        size = 0
        for frame in clip.decode(stream):
            for chunk in resampler.resample(frame):
                size += chunk.samples
                if size > 181 * 16000:
                    return
                samples.append(chunk.to_ndarray().reshape(-1))
        if samples:
            audio = np.concatenate(samples).astype(np.float32) / 32768
            if np.max(np.abs(audio)) > 0.005:
                return audio


@lru_cache(maxsize=1)
def speech_model():
    from faster_whisper import WhisperModel

    return WhisperModel(
        "/weights/whisper",
        device="cpu",
        compute_type="int8",
        cpu_threads=1,
        local_files_only=True,
    )


def transcribe(raw):
    audio = decode(raw)
    if audio is None:
        return ""
    model = speech_model()
    segments, _ = model.transcribe(
        audio, beam_size=1, condition_on_previous_text=False, vad_filter=False
    )
    return "\n".join(
        f"[{int(s.start) // 60:02}:{int(s.start) % 60:02}] {s.text.strip()}"
        for s in segments
        if s.no_speech_prob < 0.7 and s.text.strip()
    )[:24000]


if __name__ == "__main__":
    print(transcribe(sys.stdin.buffer.read()))
