"""嘴巴发声模块：双引擎 TTS 架构（Windows 原生 SAPI5 离线兜底 / OpenAI 兼容 TTS API）。"""

from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, Union, byref, c_byte, c_long, c_longlong, c_short, c_ubyte, c_uint, c_ulong, c_void_p, c_wchar_p, pointer, wintypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import soundfile as sf
from openai import APIStatusError, OpenAI

from config import DEFAULT_OAI_TTS_TIMEOUT_SEC, TTS_ENGINE_OPENAI, TTS_ENGINE_WINDOWS
from url_utils import VoiceFetchResult, fetch_openai_voices, is_local_url, normalize_openai_url


def ensure_local_no_proxy() -> None:
    """确保 localhost / 127.0.0.1 / 0.0.0.0 / ::1 绕过系统代理，避免本机服务 502。"""
    required = ("localhost", "127.0.0.1", "0.0.0.0", "::1")
    for env_key in ("NO_PROXY", "no_proxy"):
        existing = os.environ.get(env_key, "")
        items = [x.strip() for x in existing.split(",") if x.strip()]
        for host in required:
            if host not in items:
                items.append(host)
        os.environ[env_key] = ",".join(items)


ensure_local_no_proxy()

TTS_TEMP_DIR = Path(tempfile.gettempdir()) / "aipet_tts"


@dataclass
class TTSResult:
    wav_path: str
    elapsed_sec: float
    used_spk: str
    instruct_used: str
    engine: str = TTS_ENGINE_WINDOWS
    warnings: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class WindowsVoiceInfo:
    name: str
    culture: str = ""
    gender: str = ""


def _find_ffmpeg() -> Optional[str]:
    found = shutil.which("ffmpeg")
    if found:
        return found
    winget_link = Path.home() / "AppData/Local/Microsoft/WinGet/Links/ffmpeg.exe"
    if winget_link.exists():
        return str(winget_link)
    return None


def _run_ffmpeg_to_wav(input_path: Path, output_wav: Path) -> None:
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError(
            "当前音频格式需要转码为 WAV，但未在系统中找到 ffmpeg；"
            "请在「嘴巴语音」将响应格式切换为 wav/mp3，或安装 ffmpeg 并加入 PATH。"
        )
    cmd = [
        ffmpeg_bin,
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(input_path),
        "-acodec",
        "pcm_s16le",
        "-ar",
        "24000",
        str(output_wav),
    ]
    kwargs: Dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "timeout": 30,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    proc = subprocess.run(cmd, **kwargs)
    if proc.returncode != 0 or not output_wav.exists() or output_wav.stat().st_size < 64:
        err = proc.stderr.decode("utf-8", errors="ignore").strip()
        raise RuntimeError(f"ffmpeg 转换音频失败 (code={proc.returncode}): {err}")


def _cleanup_old_temp_files(max_keep: int = 18) -> None:
    """清理过旧的临时合成目录，避免长期运行堆积磁盘。"""
    try:
        if not TTS_TEMP_DIR.exists():
            return
        entries = sorted(
            TTS_TEMP_DIR.iterdir(),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in entries[max_keep:]:
            if old.is_dir():
                shutil.rmtree(old, ignore_errors=True)
            else:
                old.unlink(missing_ok=True)
    except Exception:
        pass


def _make_job_dir(prefix: str = "tts") -> Path:
    TTS_TEMP_DIR.mkdir(parents=True, exist_ok=True)
    _cleanup_old_temp_files(max_keep=18)
    job_dir = TTS_TEMP_DIR / f"{prefix}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_dir


def cleanup_tts_file(wav_path: str) -> None:
    """清理单次 TTS 合成产生的临时音频及其任务目录（仅作用于 TTS_TEMP_DIR 下）。"""
    if not wav_path:
        return
    try:
        p = Path(wav_path).resolve()
        temp_root = TTS_TEMP_DIR.resolve()
        if temp_root == p.parent.parent:
            shutil.rmtree(p.parent, ignore_errors=True)
        elif temp_root in p.parents:
            p.unlink(missing_ok=True)
    except Exception:
        pass


def _ensure_playable_audio(src_path: Path, out_wav: Path) -> str:
    """确保输出音频可被 soundfile 直接播放：优先直接解码，不支持的容器再调用 ffmpeg 转 WAV。"""
    if src_path.suffix.lower() == ".wav":
        if src_path != out_wav:
            shutil.copy2(src_path, out_wav)
        return str(out_wav)
    try:
        info = sf.info(str(src_path))
        if info.frames > 0 and info.samplerate > 0:
            return str(src_path)
    except Exception:
        pass
    if _find_ffmpeg():
        _run_ffmpeg_to_wav(src_path, out_wav)
        return str(out_wav)
    return str(src_path)


# ==================== 后端 1：Windows 原生 SAPI5 离线语音（纯进程内 COM，零外部进程） ====================

_LCID_TO_CULTURE: Dict[str, str] = {
    "804": "zh-CN",
    "404": "zh-TW",
    "C04": "zh-HK",
    "1004": "zh-SG",
    "409": "en-US",
    "809": "en-GB",
    "C09": "en-AU",
    "1009": "en-CA",
    "411": "ja-JP",
    "412": "ko-KR",
    "40C": "fr-FR",
    "407": "de-DE",
    "C0A": "es-ES",
    "419": "ru-RU",
}


class _GUID(Structure):
    _fields_ = [
        ("Data1", c_ulong),
        ("Data2", wintypes.USHORT),
        ("Data3", wintypes.USHORT),
        ("Data4", c_ubyte * 8),
    ]


class _VARIANT_UNION(Union):
    _fields_ = [
        ("lVal", c_long),
        ("boolVal", c_short),
        ("pdispVal", c_void_p),
        ("llVal", c_longlong),
        ("_pad", c_byte * 16),
    ]


class _VARIANT(Structure):
    _fields_ = [
        ("vt", wintypes.USHORT),
        ("wReserved1", wintypes.USHORT),
        ("wReserved2", wintypes.USHORT),
        ("wReserved3", wintypes.USHORT),
        ("u", _VARIANT_UNION),
    ]


class _DISPPARAMS(Structure):
    _fields_ = [
        ("rgvarg", POINTER(_VARIANT)),
        ("rgdispidNamedArgs", POINTER(c_long)),
        ("cArgs", c_uint),
        ("cNamedArgs", c_uint),
    ]


_IID_IDISPATCH = _GUID(0x00020400, 0x0000, 0x0000, (c_ubyte * 8)(0xC0, 0, 0, 0, 0, 0, 0, 0x46))
_GUID_NULL = _GUID(0, 0, 0, (c_ubyte * 8)(0, 0, 0, 0, 0, 0, 0, 0))

_VT_EMPTY = 0
_VT_I4 = 3
_VT_BSTR = 8
_VT_DISPATCH = 9
_VT_BOOL = 11

_DISPATCH_METHOD = 1
_DISPATCH_PROPERTYGET = 2
_DISPATCH_PROPERTYPUT = 4
_DISPATCH_PROPERTYPUTREF = 8
_DISPID_PROPERTYPUT = -3

_CLSCTX_ALL = 23
_COINIT_APARTMENTTHREADED = 0x2
_SSFM_CREATE_FOR_WRITE = 3
_SVSF_IS_NOT_XML = 0x10  # 同步写入文件且禁用 XML 标签解析，避免 < > & 符号异常


class _SapiComHelper:
    """零依赖纯 ctypes SAPI5 IDispatch 调用封装（不启动 powershell/cmd 子进程，避免安全软件误报）。"""

    def __init__(self) -> None:
        self._ole32 = ctypes.WinDLL("ole32")
        self._oleaut32 = ctypes.WinDLL("oleaut32")

        self._ole32.CoInitializeEx.argtypes = [c_void_p, wintypes.DWORD]
        self._ole32.CoInitializeEx.restype = c_long
        self._ole32.CoUninitialize.argtypes = []
        self._ole32.CoUninitialize.restype = None
        self._ole32.CLSIDFromProgID.argtypes = [c_wchar_p, POINTER(_GUID)]
        self._ole32.CLSIDFromProgID.restype = c_long
        self._ole32.CoCreateInstance.argtypes = [
            POINTER(_GUID),
            c_void_p,
            wintypes.DWORD,
            POINTER(_GUID),
            POINTER(c_void_p),
        ]
        self._ole32.CoCreateInstance.restype = c_long

        self._oleaut32.SysAllocString.argtypes = [c_wchar_p]
        self._oleaut32.SysAllocString.restype = c_void_p
        self._oleaut32.VariantClear.argtypes = [POINTER(_VARIANT)]
        self._oleaut32.VariantClear.restype = c_long

    def co_initialize(self) -> bool:
        """初始化当前线程 COM STA；返回是否需要在退出时配对调用 CoUninitialize。"""
        hr = self._ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        return hr in (0, 1)

    def co_uninitialize(self) -> None:
        self._ole32.CoUninitialize()

    @staticmethod
    def _vtable_func(ptr: int, index: int, restype: Any, *argtypes: Any):
        vtbl = ctypes.cast(ptr, POINTER(POINTER(c_void_p)))[0]
        proto = ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)
        return proto(vtbl[index])

    def release(self, ptr: Optional[int]) -> None:
        if ptr:
            try:
                self._vtable_func(ptr, 2, c_ulong)(ptr)
            except Exception:
                pass

    def create_object(self, progid: str) -> int:
        clsid = _GUID()
        hr = self._ole32.CLSIDFromProgID(progid, byref(clsid))
        if hr < 0:
            raise OSError(f"未找到系统语音组件 {progid} (HRESULT=0x{hr & 0xFFFFFFFF:08X})")
        ptr = c_void_p()
        hr = self._ole32.CoCreateInstance(
            byref(clsid), None, _CLSCTX_ALL, byref(_IID_IDISPATCH), byref(ptr)
        )
        if hr < 0 or not ptr.value:
            raise OSError(f"创建系统语音组件 {progid} 失败 (HRESULT=0x{hr & 0xFFFFFFFF:08X})")
        return int(ptr.value)

    def _get_dispid(self, disp: int, name: str) -> int:
        fn = self._vtable_func(
            disp, 5, c_long, POINTER(_GUID), POINTER(c_wchar_p), c_uint, wintypes.DWORD, POINTER(c_long)
        )
        cname = c_wchar_p(name)
        dispid = c_long()
        hr = fn(disp, byref(_GUID_NULL), byref(cname), 1, 0x0400, byref(dispid))
        if hr < 0:
            raise OSError(f"SAPI5 成员 {name} 不可用 (HRESULT=0x{hr & 0xFFFFFFFF:08X})")
        return dispid.value

    def _make_variant(self, val: Any) -> _VARIANT:
        v = _VARIANT()
        if isinstance(val, bool):
            v.vt = _VT_BOOL
            v.u.boolVal = -1 if val else 0
        elif isinstance(val, int):
            v.vt = _VT_I4
            v.u.lVal = val
        elif isinstance(val, str):
            v.vt = _VT_BSTR
            v.u.pdispVal = self._oleaut32.SysAllocString(val)
        elif isinstance(val, tuple) and len(val) == 2 and val[0] == "disp":
            v.vt = _VT_DISPATCH
            v.u.pdispVal = val[1]
        else:
            v.vt = _VT_EMPTY
        return v

    def invoke(self, disp: int, name: str, flags: int, args: Tuple[Any, ...] = ()) -> Any:
        dispid = self._get_dispid(disp, name)
        fn = self._vtable_func(
            disp,
            6,
            c_long,
            c_long,
            POINTER(_GUID),
            wintypes.DWORD,
            wintypes.USHORT,
            POINTER(_DISPPARAMS),
            POINTER(_VARIANT),
            c_void_p,
            c_void_p,
        )
        rev_args = [self._make_variant(a) for a in reversed(args)]
        arr = (_VARIANT * len(rev_args))(*rev_args) if rev_args else None
        dp = _DISPPARAMS()
        dp.rgvarg = arr
        dp.cArgs = len(rev_args)
        named = c_long(_DISPID_PROPERTYPUT)
        if flags in (_DISPATCH_PROPERTYPUT, _DISPATCH_PROPERTYPUTREF):
            dp.rgdispidNamedArgs = pointer(named)
            dp.cNamedArgs = 1
        result = _VARIANT()
        try:
            hr = fn(disp, dispid, byref(_GUID_NULL), 0x0400, flags, byref(dp), byref(result), None, None)
            if hr < 0:
                raise OSError(f"SAPI5 调用 {name} 失败 (HRESULT=0x{hr & 0xFFFFFFFF:08X})")
            if result.vt == _VT_BSTR:
                val = ctypes.wstring_at(result.u.pdispVal) if result.u.pdispVal else ""
                self._oleaut32.VariantClear(byref(result))
                return val
            if result.vt == _VT_I4:
                return int(result.u.lVal)
            if result.vt == _VT_DISPATCH:
                return int(result.u.pdispVal) if result.u.pdispVal else None
            self._oleaut32.VariantClear(byref(result))
            return None
        finally:
            for v in rev_args:
                if v.vt == _VT_BSTR:
                    self._oleaut32.VariantClear(byref(v))


def _lcid_to_culture(raw_lang: str) -> str:
    """将 SAPI5 Language 属性（如 '804' 或 '804;409'）映射为易读语言码。"""
    first = (raw_lang or "").split(";")[0].strip().upper().lstrip("0")
    if not first:
        return ""
    if first in _LCID_TO_CULTURE:
        return _LCID_TO_CULTURE[first]
    return f"LCID-{first}"


class WindowsSystemTTSClient:
    """Windows 原生 SAPI5 离线语音客户端：纯进程内 COM 渲染 .wav，无子进程、无黑框、不触发安全软件拦截。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._com: Optional[_SapiComHelper] = _SapiComHelper() if sys.platform == "win32" else None

    def _safe_get_attr(self, com: _SapiComHelper, tok: int, attr: str) -> str:
        try:
            return str(com.invoke(tok, "GetAttribute", _DISPATCH_METHOD, (attr,)) or "").strip()
        except Exception:
            return ""

    def list_voices(self, timeout_sec: float = 15.0) -> List[WindowsVoiceInfo]:
        _ = timeout_sec
        if sys.platform != "win32" or self._com is None:
            return []

        com = self._com
        with self._lock:
            need_uninit = com.co_initialize()
            sp_voice: Optional[int] = None
            tokens: Optional[int] = None
            try:
                sp_voice = com.create_object("SAPI.SpVoice")
                tokens = com.invoke(sp_voice, "GetVoices", _DISPATCH_METHOD)
                count = int(com.invoke(tokens, "Count", _DISPATCH_PROPERTYGET) or 0)

                voices: List[WindowsVoiceInfo] = []
                seen = set()
                for i in range(count):
                    tok = com.invoke(tokens, "Item", _DISPATCH_METHOD, (i,))
                    try:
                        name = self._safe_get_attr(com, tok, "Name")
                        if not name:
                            name = str(com.invoke(tok, "GetDescription", _DISPATCH_METHOD) or "").strip()
                        if not name or name in seen:
                            continue
                        seen.add(name)
                        culture = _lcid_to_culture(self._safe_get_attr(com, tok, "Language"))
                        gender = self._safe_get_attr(com, tok, "Gender")
                        voices.append(WindowsVoiceInfo(name=name, culture=culture, gender=gender))
                    finally:
                        com.release(tok)

                voices.sort(key=lambda v: (0 if v.culture.lower().startswith("zh") else 1, v.name.lower()))
                return voices
            finally:
                com.release(tokens)
                com.release(sp_voice)
                if need_uninit:
                    com.co_uninitialize()

    def synthesize(
        self,
        tts_text: str,
        voice: str = "",
        rate: int = 0,
        timeout_sec: float = 30.0,
    ) -> TTSResult:
        _ = timeout_sec
        if sys.platform != "win32" or self._com is None:
            raise RuntimeError("Windows 系统语音仅在 Windows 平台可用，请切换到 OpenAI 兼容 TTS API。")

        clean_text = (tts_text or "").strip()
        if not clean_text:
            raise ValueError("待合成文本为空")

        want_voice = (voice or "").strip()
        clamped_rate = max(-10, min(10, int(rate)))
        job_dir = _make_job_dir("win_tts")
        out_wav = job_dir / "output.wav"

        com = self._com
        t0 = time.perf_counter()
        used_voice = want_voice or "Windows 默认语音"
        warnings: List[str] = []

        try:
            with self._lock:
                need_uninit = com.co_initialize()
                sp_voice: Optional[int] = None
                tokens: Optional[int] = None
                selected_tok: Optional[int] = None
                sp_stream: Optional[int] = None
                stream_opened = False
                try:
                    sp_voice = com.create_object("SAPI.SpVoice")
                    tokens = com.invoke(sp_voice, "GetVoices", _DISPATCH_METHOD)
                    count = int(com.invoke(tokens, "Count", _DISPATCH_PROPERTYGET) or 0)

                    exact_tok: Optional[int] = None
                    exact_name = ""
                    zh_tok: Optional[int] = None
                    zh_name = ""
                    first_tok: Optional[int] = None
                    first_name = ""

                    for i in range(count):
                        tok = com.invoke(tokens, "Item", _DISPATCH_METHOD, (i,))
                        keep = False
                        try:
                            t_name = self._safe_get_attr(com, tok, "Name")
                            t_desc = str(com.invoke(tok, "GetDescription", _DISPATCH_METHOD) or "").strip()
                            display = t_name or t_desc
                            culture = _lcid_to_culture(self._safe_get_attr(com, tok, "Language"))

                            if want_voice and exact_tok is None and want_voice in (t_name, t_desc):
                                exact_tok = tok
                                exact_name = display
                                keep = True
                            elif zh_tok is None and culture.lower().startswith("zh"):
                                zh_tok = tok
                                zh_name = display
                                keep = True
                            elif first_tok is None:
                                first_tok = tok
                                first_name = display
                                keep = True
                        finally:
                            if not keep:
                                com.release(tok)

                    if exact_tok is not None:
                        selected_tok = exact_tok
                        used_voice = exact_name
                        com.release(zh_tok)
                        com.release(first_tok)
                    else:
                        if want_voice:
                            warnings.append(f"未找到指定系统音色「{want_voice}」，已自动回退到本机可用语音。")
                        if zh_tok is not None:
                            selected_tok = zh_tok
                            used_voice = zh_name
                            com.release(first_tok)
                        elif first_tok is not None:
                            selected_tok = first_tok
                            used_voice = first_name

                    if selected_tok is not None:
                        com.invoke(sp_voice, "Voice", _DISPATCH_PROPERTYPUTREF, (("disp", selected_tok),))

                    sp_stream = com.create_object("SAPI.SpFileStream")
                    com.invoke(sp_stream, "Open", _DISPATCH_METHOD, (str(out_wav), _SSFM_CREATE_FOR_WRITE, False))
                    stream_opened = True

                    com.invoke(sp_voice, "AudioOutputStream", _DISPATCH_PROPERTYPUTREF, (("disp", sp_stream),))
                    com.invoke(sp_voice, "Rate", _DISPATCH_PROPERTYPUT, (clamped_rate,))
                    com.invoke(sp_voice, "Volume", _DISPATCH_PROPERTYPUT, (100,))
                    com.invoke(sp_voice, "Speak", _DISPATCH_METHOD, (clean_text, _SVSF_IS_NOT_XML))
                finally:
                    if stream_opened and sp_stream is not None:
                        try:
                            com.invoke(sp_stream, "Close", _DISPATCH_METHOD)
                        except Exception:
                            pass
                    com.release(sp_stream)
                    com.release(selected_tok)
                    com.release(tokens)
                    com.release(sp_voice)
                    if need_uninit:
                        com.co_uninitialize()

            if not out_wav.exists() or out_wav.stat().st_size < 64:
                raise RuntimeError("Windows 系统语音未生成有效 WAV 音频，请确认系统已安装至少一个语音包。")
        except Exception:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise

        elapsed = time.perf_counter() - t0
        rate_tag = f"rate={clamped_rate:+d}" if clamped_rate != 0 else "rate=0"
        return TTSResult(
            wav_path=str(out_wav),
            elapsed_sec=elapsed,
            used_spk=used_voice,
            instruct_used=rate_tag,
            engine=TTS_ENGINE_WINDOWS,
            warnings=warnings,
        )


# ==================== 后端 2：OpenAI 兼容 TTS API ====================


class OpenAITTSClient:
    """标准 OpenAI 兼容 /v1/audio/speech 客户端（支持 OpenAI / 硅基流动 / Kokoro / FishSpeech / CosyVoice OpenAI API）。"""

    @staticmethod
    def fetch_voices(
        base_url: str,
        api_key: str = "",
        timeout_sec: float = 12.0,
    ) -> VoiceFetchResult:
        ensure_local_no_proxy()
        return fetch_openai_voices(base_url=base_url, api_key=api_key, timeout_sec=timeout_sec)

    @staticmethod
    def _build_instructions(instructions_template: str, emotion: str) -> str:
        """按模板构造 OpenAI TTS 的 instructions 语气指令；模板留空时不传该字段。"""
        tmpl = (instructions_template or "").strip()
        if not tmpl:
            return ""
        emo = (emotion or "").strip() or "自然"
        if "{emotion}" in tmpl:
            inst = tmpl.replace("{emotion}", emo)
        else:
            inst = tmpl
        return inst.replace("<|endofprompt|>", "").strip()

    def synthesize(
        self,
        tts_text: str,
        base_url: str,
        api_key: str,
        model: str = "tts-1",
        voice: str = "alloy",
        speed: float = 1.0,
        response_format: str = "mp3",
        timeout_sec: float = float(DEFAULT_OAI_TTS_TIMEOUT_SEC),
        emotion: str = "",
        instructions_template: str = "",
    ) -> TTSResult:
        clean_text = (tts_text or "").strip()
        if not clean_text:
            raise ValueError("待合成文本为空")
        ep = normalize_openai_url(base_url, kind="tts")
        if not ep.valid or not ep.final_endpoint:
            raise ValueError(f"OpenAI 兼容 TTS 的 Base URL 格式无效：{ep.note or base_url}")
        clean_model = (model or "tts-1").strip()
        clean_voice = (voice or "alloy").strip()
        fmt = (response_format or "mp3").strip().lower()
        if fmt not in ("wav", "mp3", "opus", "flac", "aac"):
            fmt = "mp3"
        clamped_speed = max(0.25, min(4.0, float(speed)))
        timeout_val = max(1.0, float(timeout_sec))

        ensure_local_no_proxy()
        raw_key = (api_key or "").strip()
        instructions = self._build_instructions(instructions_template, emotion)
        used_instructions = instructions
        warnings: List[str] = []

        t0 = time.perf_counter()
        if ep.force_raw:
            # Cherry Studio `#` 原样请求：直接用 httpx 向目标地址 POST，避免 SDK 二次拼 /audio/speech
            headers = {"Content-Type": "application/json"}
            if raw_key:
                headers["Authorization"] = f"Bearer {raw_key}"
            payload: Dict[str, Any] = {
                "model": clean_model,
                "voice": clean_voice,
                "input": clean_text,
                "speed": clamped_speed,
                "response_format": fmt,
            }
            if instructions:
                payload["instructions"] = instructions

            trust_env = not is_local_url(ep.final_endpoint)
            with httpx.Client(trust_env=trust_env, timeout=timeout_val, follow_redirects=True) as http:
                http_resp = http.post(ep.final_endpoint, headers=headers, json=payload)
                if instructions and http_resp.status_code in (400, 422):
                    first_code = http_resp.status_code
                    payload.pop("instructions", None)
                    http_resp = http.post(ep.final_endpoint, headers=headers, json=payload)
                    if http_resp.status_code < 400:
                        used_instructions = ""
                        warnings.append(
                            f"OpenAI 兼容 TTS 渠道拒绝了 instructions 字段（HTTP {first_code}），"
                            "已自动移除 instructions 重试成功。"
                        )
            if http_resp.status_code >= 400:
                detail = http_resp.text.strip()[:300]
                raise RuntimeError(
                    f"OpenAI 兼容 TTS 请求失败（HTTP {http_resp.status_code}）[{ep.final_endpoint}]：{detail}"
                )
            audio_bytes = http_resp.content
        else:
            # 部分本地兼容服务（如本地 CosyVoice / Kokoro-FastAPI / FishSpeech）不校验 key，给占位串避免 SDK 报错
            key = raw_key or "sk-no-key-required"
            trust_env = not is_local_url(ep.sdk_base_url)

            def _sdk_call(http_client: httpx.Client, inst: str) -> bytes:
                client = OpenAI(
                    base_url=ep.sdk_base_url,
                    api_key=key,
                    timeout=timeout_val,
                    http_client=http_client,
                )
                kwargs: Dict[str, Any] = {
                    "model": clean_model,
                    "voice": clean_voice,
                    "input": clean_text,
                    "speed": clamped_speed,
                    "response_format": fmt,
                }
                if inst:
                    kwargs["instructions"] = inst
                try:
                    resp = client.audio.speech.create(**kwargs)
                except TypeError:
                    kwargs.pop("instructions", None)
                    if inst:
                        kwargs["extra_body"] = {"instructions": inst}
                    resp = client.audio.speech.create(**kwargs)
                return resp.read()

            with httpx.Client(trust_env=trust_env, timeout=timeout_val, follow_redirects=True) as hc:
                try:
                    audio_bytes = _sdk_call(hc, instructions)
                except APIStatusError as exc:
                    if instructions and exc.status_code in (400, 422):
                        first_code = exc.status_code
                        audio_bytes = _sdk_call(hc, "")
                        used_instructions = ""
                        warnings.append(
                            f"OpenAI 兼容 TTS 渠道不支持 instructions 字段（HTTP {first_code}），"
                            "已自动移除 instructions 重试成功。"
                        )
                    else:
                        raise

        if not audio_bytes:
            raise RuntimeError("OpenAI 兼容 TTS 接口返回了空音频数据")

        job_dir = _make_job_dir("oai_tts")
        raw_path = job_dir / f"speech.{fmt}"
        out_wav = job_dir / "output.wav"
        try:
            raw_path.write_bytes(audio_bytes)
            playable = _ensure_playable_audio(raw_path, out_wav)
        except Exception:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise
        elapsed = time.perf_counter() - t0
        return TTSResult(
            wav_path=playable,
            elapsed_sec=elapsed,
            used_spk=f"{clean_model}/{clean_voice}",
            instruct_used=used_instructions,
            engine=TTS_ENGINE_OPENAI,
            warnings=warnings,
        )


# ==================== 统一双引擎路由器 ====================


class TTSRouter:
    """统一 TTS 入口：按配置路由到 Windows 原生 SAPI5 离线语音或 OpenAI 兼容 TTS API。"""

    def __init__(self) -> None:
        self.windows_tts = WindowsSystemTTSClient()
        self.openai_tts = OpenAITTSClient()

    def list_windows_voices(self, timeout_sec: float = 15.0) -> List[WindowsVoiceInfo]:
        return self.windows_tts.list_voices(timeout_sec=timeout_sec)

    def fetch_openai_voices(
        self,
        base_url: str,
        api_key: str = "",
        timeout_sec: float = 12.0,
    ) -> VoiceFetchResult:
        return self.openai_tts.fetch_voices(base_url=base_url, api_key=api_key, timeout_sec=timeout_sec)

    def synthesize_from_config(self, tts_text: str, emotion: str, tts_cfg: Dict[str, Any]) -> TTSResult:
        engine = str(tts_cfg.get("engine", TTS_ENGINE_WINDOWS)).strip()

        if engine == TTS_ENGINE_OPENAI:
            oai = tts_cfg.get("openai", {})
            return self.openai_tts.synthesize(
                tts_text=tts_text,
                base_url=str(oai.get("base_url", "https://api.openai.com/v1")),
                api_key=str(oai.get("api_key", "")),
                model=str(oai.get("model", "tts-1")),
                voice=str(oai.get("voice", "alloy")),
                speed=float(oai.get("speed", 1.0)),
                response_format=str(oai.get("response_format", "mp3")),
                timeout_sec=float(oai.get("timeout_sec", DEFAULT_OAI_TTS_TIMEOUT_SEC)),
                emotion=emotion,
                instructions_template=str(oai.get("instructions_template", "")),
            )

        # 默认：Windows 系统语音（离线兜底）
        win = tts_cfg.get("windows", {})
        return self.windows_tts.synthesize(
            tts_text=tts_text,
            voice=str(win.get("voice", "")),
            rate=int(win.get("rate", 0)),
            timeout_sec=float(win.get("timeout_sec", 30)),
        )
