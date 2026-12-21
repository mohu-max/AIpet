"""大脑识图模块：调用 OpenAI 兼容多模态 API（支持自动看屏吐槽与主动对话）。"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

import httpx
from openai import BadRequestError, OpenAI

from config import DEFAULT_FORMAT_PROMPT
from url_utils import is_local_url, normalize_openai_url
from usage_tracker import TokenUsage, extract_usage_from_response

VALID_ACTIONS = ("talk", "happy", "tease", "shock")
VALID_REASONING_EFFORTS = ("low", "medium", "high")
DEFAULT_MAX_TOKENS = 8192

_WEEKDAY_ZH = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def format_local_timestamp(dt: Optional[datetime] = None) -> str:
    """格式化本地时间戳（精确到分钟并含星期），例如 '2026-12-21 17:46 周一'。"""
    now = dt if dt is not None else datetime.now()
    weekday = _WEEKDAY_ZH[now.weekday()]
    return f"{now.strftime('%Y-%m-%d %H:%M')} {weekday}"


def format_current_time_tag(dt: Optional[datetime] = None, timestamp: Optional[str] = None) -> str:
    """构造追加到最新 user 消息末尾的时间戳标签，严格避免污染 System Prompt 与历史前缀缓存。"""
    ts = (timestamp or "").strip() or format_local_timestamp(dt)
    return f"[当前时间: {ts}]"


def has_format_instructions(system_prompt: str, format_prompt_text: str = "") -> bool:
    """检测人设提示词中是否已包含输出格式要求，用于防重复拼接及判断响应解析模式。"""
    base = (system_prompt or "").strip()
    if not base:
        return False
    fmt = (format_prompt_text or "").strip()
    if fmt and fmt in base:
        return True
    if "【输出格式要求】" in base or "【重要输出约束】" in base:
        return True
    if '"text"' in base and '"action"' in base:
        return True
    return False


def assemble_system_prompt(
    system_prompt: str,
    append_format_prompt: bool = True,
    format_prompt_text: str = "",
) -> str:
    """
    根据「自动附加输出格式要求」开关与自定义模板组装最终发给 VLM 的 System Prompt：
    - 开关关闭：严格按人设原文返回，不附加任何格式约束；
    - 开关开启：若人设原文尚未包含格式要求，用双换行拼接自定义模板（空模板则使用默认模板）。
    """
    base = (system_prompt or "").strip()
    if not append_format_prompt:
        return base

    fmt = (format_prompt_text or "").strip() or DEFAULT_FORMAT_PROMPT
    if has_format_instructions(base, fmt):
        return base
    return f"{base}\n\n{fmt}" if base else fmt


@dataclass
class MemoryEntry:
    """单轮交互记忆：区分自动看屏吐槽与用户双向对话，保留该轮原始时间戳（绝不动态篡改旧记录）。"""

    kind: str  # "watch" | "chat"
    assistant_text: str
    user_text: str = ""
    timestamp: str = ""

    def format_line(self, index: int) -> str:
        ts_prefix = f"[{self.timestamp.strip()}] " if self.timestamp.strip() else ""
        if self.kind == "chat" and self.user_text.strip():
            return (
                f"{index}. {ts_prefix}[用户对话] 用户：{self.user_text.strip()} "
                f"-> [桌宠回复] 桌宠：{self.assistant_text.strip()}"
            )
        return f"{index}. {ts_prefix}[自动看屏吐槽] 桌宠：{self.assistant_text.strip()}"


def format_history_block(recent_history: Sequence[Any]) -> str:
    """将最近 N 轮交互记忆格式化为清晰的上下文列表（兼容 MemoryEntry / dict / str）。"""
    lines: List[str] = []
    for item in recent_history:
        idx = len(lines) + 1
        if isinstance(item, MemoryEntry):
            if item.assistant_text.strip():
                lines.append(item.format_line(idx))
        elif isinstance(item, dict):
            kind = str(item.get("kind", "watch"))
            u_txt = str(item.get("user_text", "")).strip()
            a_txt = str(item.get("assistant_text", "")).strip()
            ts = str(item.get("timestamp", "") or "").strip()
            if a_txt:
                lines.append(
                    MemoryEntry(
                        kind=kind,
                        user_text=u_txt,
                        assistant_text=a_txt,
                        timestamp=ts,
                    ).format_line(idx)
                )
        elif isinstance(item, str) and item.strip():
            lines.append(f"{idx}. [自动看屏吐槽] 桌宠：{item.strip()}")
    return "\n".join(lines)


@dataclass
class BrainResult:
    text: str
    emotion: str
    action: str
    raw_response: str
    elapsed_sec: float
    used_fallback: bool = False
    finish_reason: str = ""
    reasoning_chars: int = 0
    usage: TokenUsage = field(default_factory=TokenUsage)
    warnings: List[str] = field(default_factory=list)
    request_timestamp: str = ""


def _strip_thinking_tags(raw: str) -> str:
    """移除部分推理模型可能夹带的 <think>...</think> 思考段。"""
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


def _extract_first_json_object(text: str) -> Optional[Dict[str, Any]]:
    """从文本中尽力提取第一个合法 JSON 对象。"""
    # 1. 直接解析
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass

    # 2. 提取 ```json ... ``` 或 ``` ... ``` 代码块
    fence_matches = re.findall(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    for block in fence_matches:
        try:
            obj = json.loads(block.strip())
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue

    # 3. 括号平衡扫描提取第一个 {...}
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = False
        escape = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        candidate = text[start : i + 1]
                        try:
                            obj = json.loads(candidate)
                            if isinstance(obj, dict):
                                return obj
                        except Exception:
                            break
        start = text.find("{", start + 1)

    return None


def _clean_spoken_text(text: str) -> str:
    """清理多余引号、代码围栏和换行，确保台词干净适合气泡与 TTS。"""
    t = text.strip()
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t).strip()
    t = re.sub(r"\s+", " ", t)
    # 去掉整段外层成对引号
    if len(t) >= 2 and ((t[0] == '"' and t[-1] == '"') or (t[0] == "“" and t[-1] == "”")):
        t = t[1:-1].strip()
    return t


def parse_vlm_response(
    raw_response: str,
    elapsed_sec: float = 0.0,
    expect_json: bool = True,
) -> BrainResult:
    """
    解析模型返回：
    - 优先按 JSON 解析 text / emotion / action；
    - 若模型返回纯文本，直接提取为 text（action="talk"、emotion=""），
      仅在预期 JSON 模式下标记 used_fallback=True。
    """
    cleaned = _strip_thinking_tags(raw_response or "")
    obj = _extract_first_json_object(cleaned)

    if isinstance(obj, dict):
        text_val = obj.get("text") or obj.get("reply") or obj.get("content") or obj.get("message")
        if isinstance(text_val, str) and text_val.strip():
            emotion_val = str(obj.get("emotion") or "").strip()
            action_val = str(obj.get("action") or "talk").strip().lower()
            if action_val not in VALID_ACTIONS:
                action_val = "talk"
            return BrainResult(
                text=_clean_spoken_text(text_val),
                emotion=emotion_val,
                action=action_val,
                raw_response=raw_response,
                elapsed_sec=elapsed_sec,
                used_fallback=False,
            )

    # 纯文本 / 降级路径：尝试从类似 "text": "..." 的残缺 JSON 里抢救，否则直接取纯文本
    m = re.search(r'"text"\s*:\s*"([^"]+)"', cleaned)
    if m and m.group(1).strip():
        fallback_text = _clean_spoken_text(m.group(1))
    else:
        fallback_text = _clean_spoken_text(cleaned)

    if not fallback_text:
        fallback_text = "哎呀，刚刚走神了，屏幕上是啥好东西呀？"

    # 限制极端情况下的超长纯文本，避免 TTS 合成过久
    if len(fallback_text) > 120:
        fallback_text = fallback_text[:120].rstrip("，,、 ") + "……"

    return BrainResult(
        text=fallback_text,
        emotion="",
        action="talk",
        raw_response=raw_response,
        elapsed_sec=elapsed_sec,
        used_fallback=bool(expect_json),
    )


class BrainClient:
    """多模态 VLM 客户端（OpenAI 兼容接口，支持自动看屏吐槽与用户双向对话）。"""

    @staticmethod
    def _extract_content_and_meta(resp_or_dict: Any) -> tuple[str, str, int]:
        raw_content = ""
        finish_reason = ""
        reasoning_chars = 0

        if isinstance(resp_or_dict, dict):
            choices = resp_or_dict.get("choices") or []
            if choices and isinstance(choices[0], dict):
                choice = choices[0]
                finish_reason = str(choice.get("finish_reason") or "")
                msg = choice.get("message") or {}
                if isinstance(msg, dict):
                    content = msg.get("content")
                    if isinstance(content, str):
                        raw_content = content
                    elif isinstance(content, list):
                        parts = [
                            p.get("text", "") if isinstance(p, dict) else str(p)
                            for p in content
                        ]
                        raw_content = "".join(parts)
                    rc = msg.get("reasoning_content")
                    if isinstance(rc, str):
                        reasoning_chars = len(rc)
            return raw_content, finish_reason, reasoning_chars

        choices = getattr(resp_or_dict, "choices", None)
        if choices:
            choice = choices[0]
            finish_reason = str(getattr(choice, "finish_reason", "") or "")
            msg = choice.message
            content = getattr(msg, "content", None)
            if isinstance(content, str):
                raw_content = content
            elif isinstance(content, list):
                parts = [
                    p.get("text", "") if isinstance(p, dict) else str(p)
                    for p in content
                ]
                raw_content = "".join(parts)
            rc = getattr(msg, "reasoning_content", None)
            if isinstance(rc, str):
                reasoning_chars = len(rc)
        return raw_content, finish_reason, reasoning_chars

    @staticmethod
    def _should_drop_optional_param(err_text: str, has_thinking: bool, has_effort: bool) -> Optional[str]:
        low = (err_text or "").lower()
        if has_effort and ("reasoning_effort" in low or "reasoning" in low):
            return "reasoning_effort"
        if has_thinking and (
            "thinking" in low
            or "extra_body" in low
            or "unknown field" in low
            or "unrecognized" in low
            or "not allowed" in low
            or "invalid parameter" in low
            or "additional properties" in low
        ):
            return "thinking"
        return None

    def _invoke_chat_api(
        self,
        messages: List[Dict[str, Any]],
        base_url: str,
        api_key: str,
        model: str,
        temperature: float,
        disable_thinking: bool,
        reasoning_effort: str,
        timeout_sec: float,
        expect_json: bool = True,
    ) -> BrainResult:
        if not api_key or not api_key.strip():
            raise ValueError("尚未配置大脑 VLM 的 API Key，请先在「大脑配置」中填写。")
        if not base_url or not base_url.strip():
            raise ValueError("尚未配置大脑 VLM 的 Base URL。")
        if not model or not model.strip():
            raise ValueError("尚未配置大脑 VLM 的 Model 名称。")

        ep = normalize_openai_url(base_url, kind="chat")
        if not ep.valid or not ep.final_endpoint:
            raise ValueError(f"大脑 VLM 的 Base URL 格式无效：{ep.note or base_url}")

        warnings: List[str] = []
        clean_key = api_key.strip()
        clean_model = model.strip()
        effort = (reasoning_effort or "low").strip().lower()
        if effort not in VALID_REASONING_EFFORTS:
            effort = "low"

        t0 = time.perf_counter()

        if ep.force_raw:
            # Cherry Studio `#` 防补全语法：直接通过 httpx 原样 POST 目标地址，避免 SDK 二次拼接路径
            payload: Dict[str, Any] = {
                "model": clean_model,
                "messages": messages,
                "temperature": float(temperature),
                "max_tokens": DEFAULT_MAX_TOKENS,
            }
            if disable_thinking:
                payload["thinking"] = {"type": "disabled"}
            else:
                payload["reasoning_effort"] = effort

            headers = {
                "Authorization": f"Bearer {clean_key}",
                "Content-Type": "application/json",
            }
            trust_env = not is_local_url(ep.final_endpoint)
            resp_obj: Any = None
            with httpx.Client(trust_env=trust_env, timeout=float(timeout_sec), follow_redirects=True) as http:
                for _attempt in range(3):
                    http_resp = http.post(ep.final_endpoint, headers=headers, json=payload)
                    if http_resp.status_code == 400:
                        drop = self._should_drop_optional_param(
                            http_resp.text,
                            has_thinking="thinking" in payload,
                            has_effort="reasoning_effort" in payload,
                        )
                        if drop == "reasoning_effort":
                            payload.pop("reasoning_effort", None)
                            warnings.append("目标接口不支持 reasoning_effort 参数，已自动降级重试。")
                            continue
                        if drop == "thinking":
                            payload.pop("thinking", None)
                            warnings.append("目标接口不支持 thinking 开关参数，已自动降级重试。")
                            continue
                    if http_resp.status_code >= 400:
                        detail = http_resp.text.strip()[:400]
                        raise RuntimeError(
                            f"VLM 请求失败（HTTP {http_resp.status_code}）[{ep.final_endpoint}]：{detail}"
                        )
                    resp_obj = http_resp.json()
                    break
        else:
            # 标准 OpenAI SDK 路径：喂给 SDK 不含终结点后缀的 sdk_base_url，严防双重拼接 404
            trust_env = not is_local_url(ep.sdk_base_url)
            # 思考模式下 reasoning_content 与最终 content 共用 max_tokens，
            # 设为 8192 避免思考过程耗尽额度导致正文为空或中途截断。
            request_kwargs: Dict[str, Any] = {
                "model": clean_model,
                "messages": messages,
                "temperature": float(temperature),
                "max_tokens": DEFAULT_MAX_TOKENS,
            }
            if disable_thinking:
                request_kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
            else:
                request_kwargs["reasoning_effort"] = effort

            resp_obj = None
            with httpx.Client(trust_env=trust_env, timeout=float(timeout_sec), follow_redirects=True) as hc:
                client = OpenAI(
                    base_url=ep.sdk_base_url,
                    api_key=clean_key,
                    timeout=float(timeout_sec),
                    http_client=hc,
                )
                for _attempt in range(3):
                    try:
                        resp_obj = client.chat.completions.create(**request_kwargs)
                        break
                    except BadRequestError as exc:
                        drop = self._should_drop_optional_param(
                            str(exc),
                            has_thinking="extra_body" in request_kwargs,
                            has_effort="reasoning_effort" in request_kwargs,
                        )
                        if drop == "reasoning_effort":
                            request_kwargs.pop("reasoning_effort", None)
                            warnings.append("目标接口不支持 reasoning_effort 参数，已自动降级重试。")
                            continue
                        if drop == "thinking":
                            request_kwargs.pop("extra_body", None)
                            warnings.append("目标接口不支持 thinking 开关参数，已自动降级重试。")
                            continue
                        raise

        elapsed = time.perf_counter() - t0
        raw_content, finish_reason, reasoning_chars = self._extract_content_and_meta(resp_obj)
        usage = extract_usage_from_response(resp_obj)

        result = parse_vlm_response(raw_content, elapsed_sec=elapsed, expect_json=expect_json)
        result.finish_reason = finish_reason
        result.reasoning_chars = reasoning_chars
        result.usage = usage
        result.warnings = warnings
        return result

    @staticmethod
    def _prepare_system_prompt(
        system_prompt: str,
        append_format_prompt: bool = True,
        format_prompt_text: str = "",
    ) -> str:
        return assemble_system_prompt(
            system_prompt=system_prompt,
            append_format_prompt=append_format_prompt,
            format_prompt_text=format_prompt_text,
        )

    def analyze_screen(
        self,
        image_base64: str,
        system_prompt: str,
        recent_history: Sequence[Any],
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.85,
        disable_thinking: bool = True,
        reasoning_effort: str = "low",
        timeout_sec: float = 45.0,
        append_format_prompt: bool = True,
        format_prompt_text: str = "",
    ) -> BrainResult:
        sys_text = self._prepare_system_prompt(
            system_prompt,
            append_format_prompt=append_format_prompt,
            format_prompt_text=format_prompt_text,
        )
        expect_json = bool(append_format_prompt) or has_format_instructions(
            system_prompt, format_prompt_text
        )

        # 严格护缓存：当前时间戳仅追加到最新 user 消息末尾，绝不写入 System Prompt 或修改历史记录
        now_ts = format_local_timestamp()
        time_tag = format_current_time_tag(timestamp=now_ts)

        json_hint = "（严格返回 JSON）" if expect_json else ""
        user_instruction = (
            f"这是用户当前的电脑屏幕截图，请结合画面里的具体内容，用你的口吻简短吐槽或搭话一句{json_hint}。"
        )
        hist_block = format_history_block(recent_history)
        if hist_block:
            user_instruction += (
                "\n\n【最近交互记忆（按时间顺序，请保持连贯，绝对不要重复说过的话或同一个梗）】\n"
                f"{hist_block}"
            )
        user_instruction += f"\n\n{time_tag}"

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": sys_text},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_instruction},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"},
                    },
                ],
            },
        ]
        result = self._invoke_chat_api(
            messages=messages,
            base_url=base_url,
            api_key=api_key,
            model=model,
            temperature=temperature,
            disable_thinking=disable_thinking,
            reasoning_effort=reasoning_effort,
            timeout_sec=timeout_sec,
            expect_json=expect_json,
        )
        result.request_timestamp = now_ts
        return result

    def chat_with_user(
        self,
        user_text: str,
        image_base64: Optional[str],
        system_prompt: str,
        recent_history: Sequence[Any],
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.85,
        disable_thinking: bool = True,
        reasoning_effort: str = "low",
        timeout_sec: float = 45.0,
        append_format_prompt: bool = True,
        format_prompt_text: str = "",
    ) -> BrainResult:
        """用户主动与桌宠对话（支持可选附带当前屏幕截图，自适应 JSON 或纯文本输出模式）。"""
        clean_user = (user_text or "").strip()
        if not clean_user:
            raise ValueError("用户输入内容不能为空。")

        sys_text = self._prepare_system_prompt(
            system_prompt,
            append_format_prompt=append_format_prompt,
            format_prompt_text=format_prompt_text,
        )
        expect_json = bool(append_format_prompt) or has_format_instructions(
            system_prompt, format_prompt_text
        )
        hist_block = format_history_block(recent_history)

        parts: List[str] = []
        if hist_block:
            parts.append(
                "【最近交互记忆（按时间顺序，请紧扣上下文接梗，保持连贯）】\n"
                f"{hist_block}"
            )

        # 严格护缓存：当前时间戳仅追加到最新 user 消息末尾，绝不写入 System Prompt 或修改历史记录
        now_ts = format_local_timestamp()
        time_tag = format_current_time_tag(timestamp=now_ts)

        tail_hint = "（简短口语 1~2 句，严格返回 JSON）" if expect_json else "（简短口语 1~2 句）"
        if image_base64:
            parts.append(
                f"【用户刚刚主动对你说话（并附带了当前电脑屏幕截图）】\n"
                f"用户说：{clean_user}\n\n"
                f"请直接回应用户的话，并结合屏幕画面和最近聊天记录自然接腔{tail_hint}。\n\n"
                f"{time_tag}"
            )
            user_content: Any = [
                {"type": "text", "text": "\n\n".join(parts)},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"},
                },
            ]
        else:
            parts.append(
                f"【用户刚刚主动对你说话（纯文本，未附带截图）】\n"
                f"用户说：{clean_user}\n\n"
                f"请结合最近聊天记录自然直接地回应用户{tail_hint}。\n\n"
                f"{time_tag}"
            )
            user_content = "\n\n".join(parts)

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": sys_text},
            {"role": "user", "content": user_content},
        ]
        result = self._invoke_chat_api(
            messages=messages,
            base_url=base_url,
            api_key=api_key,
            model=model,
            temperature=temperature,
            disable_thinking=disable_thinking,
            reasoning_effort=reasoning_effort,
            timeout_sec=timeout_sec,
            expect_json=expect_json,
        )
        result.request_timestamp = now_ts
        return result
