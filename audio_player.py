"""音频播放模块：基于 soundfile + sounddevice，支持预加载、实时音量控制与可中断播放。"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Optional

import numpy as np
import sounddevice as sd
import soundfile as sf


@dataclass
class LoadedAudio:
    data: np.ndarray
    sample_rate: int
    duration_sec: float
    path: str


class AudioPlayer:
    """线程安全的本地音频播放器，支持独立音量缩放（防爆音）与随时中断，绝不阻塞主线程。"""

    def __init__(self, volume_percent: int = 100) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._playing = False
        self._volume = max(0.0, min(1.0, float(volume_percent) / 100.0))

    @property
    def is_playing(self) -> bool:
        with self._lock:
            return self._playing

    def set_volume_percent(self, percent: int) -> None:
        """设置全局播放音量（0 ~ 100），播放过程中实时生效。"""
        gain = max(0.0, min(1.0, float(percent) / 100.0))
        with self._lock:
            self._volume = gain

    def get_volume_percent(self) -> int:
        with self._lock:
            return int(round(self._volume * 100.0))

    def load_audio(self, wav_path: str) -> LoadedAudio:
        """预读取音频文件到内存，保证气泡弹出与音频起播毫秒级同步。"""
        data, sr = sf.read(wav_path, dtype="float32", always_2d=False)
        if data.size == 0:
            raise ValueError(f"音频文件为空: {wav_path}")
        duration = float(len(data)) / float(sr) if sr > 0 else 0.0
        return LoadedAudio(data=data, sample_rate=int(sr), duration_sec=duration, path=wav_path)

    def play_loaded(self, audio: LoadedAudio, volume_percent: Optional[int] = None) -> None:
        """
        在工作线程中阻塞播放已预加载的音频，直到完整播完或被 stop() 中断。
        播放前/中按音量系数缩放波形并 np.clip 防止爆音。
        """
        with self._lock:
            if volume_percent is not None:
                self._volume = max(0.0, min(1.0, float(volume_percent) / 100.0))
            self._stop_event.clear()
            self._playing = True

        done_event = threading.Event()
        frames = audio.data
        if frames.ndim == 1:
            frames = frames[:, np.newaxis]
        # 确保 float32 并先归一化限制在安全区间
        frames = np.asarray(frames, dtype=np.float32)
        total_frames = frames.shape[0]
        channels = frames.shape[1]
        cursor = [0]

        def callback(outdata, frame_count, _time_info, _status):
            if self._stop_event.is_set():
                outdata.fill(0)
                done_event.set()
                raise sd.CallbackStop()

            gain = self._volume
            pos = cursor[0]
            end = min(pos + frame_count, total_frames)
            chunk_len = end - pos
            if chunk_len > 0:
                scaled = np.clip(frames[pos:end] * gain, -1.0, 1.0)
                outdata[:chunk_len] = scaled
            if chunk_len < frame_count:
                outdata[chunk_len:].fill(0)
                cursor[0] = end
                done_event.set()
                raise sd.CallbackStop()
            cursor[0] = end

        try:
            with sd.OutputStream(
                samplerate=audio.sample_rate,
                channels=channels,
                dtype="float32",
                callback=callback,
                finished_callback=done_event.set,
            ):
                while not done_event.is_set():
                    if self._stop_event.wait(timeout=0.05):
                        break
        finally:
            with self._lock:
                self._playing = False

    def play_file(self, wav_path: str, volume_percent: Optional[int] = None) -> LoadedAudio:
        audio = self.load_audio(wav_path)
        self.play_loaded(audio, volume_percent=volume_percent)
        return audio

    def stop(self) -> None:
        """立即中断当前播放（用于程序退出或紧急静音）。"""
        self._stop_event.set()
        try:
            sd.stop()
        except Exception:
            pass
