# AIpet

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](#快速上手)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](#方式二从源码运行)

> 🌐 **国内免翻墙直链下载官网**：[https://mewpix.com/aipet/](https://mewpix.com/aipet/)（免网盘 · 自动同步最新版 ZIP / APK）
> 📱 **Android 手机版传送门**：[AIpet-Android (安卓移动端)](https://github.com/mohu-max/AIpet-Android)

一款轻量、高颜值的 Windows 桌面 AI 看屏陪玩桌宠：定时观察你的电脑屏幕并用你喜欢的性格随口吐槽、支持主动聊天、开箱即用的离线系统语音、通用 OpenAI 兼容视觉大模型（VLM）与语音合成（TTS），以及可视化立绘换装。

---

## 功能亮点

- **智能看屏陪玩**：定时截屏并进行帧间画面变化率检测，画面静止时自动跳过请求，省钱防复读；支持 Windows 截屏隐身（`WDA_EXCLUDEFROMCAPTURE`），桌宠和气泡绝不自拍入镜。
- **双向主动对话与记忆持久化（v1.1.0）**：右键桌宠或从系统托盘打开轻量悬浮输入框，随时和桌宠聊天，可选附带当前屏幕截图，支持排队防丢弃与多轮上下文记忆；记忆独立原子持久化至 `memory.json`，彻底关闭应用重启后依然保留上下文（调小或临时设 0 不销毁历史，仅手动点「清空当前记忆」时清空）。
- **时间感知与前缀缓存保护（v1.2.0）**：每次看屏吐槽与主动对话仅在最新 `user` 消息末尾附带本地当前时间（如 `[当前时间: 2026-12-21 17:46 周一]`），严禁污染 `System Prompt` 或篡改历史记录，最大化 DeepSeek / OpenAI 的 KV / Prefix 缓存命中率，同时在 `memory.json` 中保留各轮原始时间戳。
- **开箱即用三引擎 TTS 语音（v1.3.0）**：
  - **Windows 系统语音（离线兜底，默认首选）**：无需任何 API Key、零费用、不占显存，自动扫描本机中文/英文系统语音包并离线渲染为音频播放，下载即听。
  - **OpenAI 兼容 TTS API（深度适配硅基流动）**：支持 OpenAI、硅基流动等云端接口，以及本地自部署的 **Kokoro-FastAPI** / **CosyVoice 3** / **GPT-SoVITS** / **FishSpeech** 等 OpenAI 兼容服务；内置多渠道方案管理、一键拉取模型与音色（自动识别硅基流动并置顶用户云端音色 + 追加带模型前缀的 8 个官方预设）、情绪注入方式切换（同时兼容 `instructions` 字段与 `<|endofprompt|>` 文本前缀，保留 400/422 自动降级保护）、内置 **硅基流动参考音色上传与管理弹窗**，以及 `180s` 默认长超时（可按渠道在 `10 ~ 600s` 调节）。
  - **阿里云百炼 (Qwen-Audio-TTS)（v1.3.0 新增）**：独立多渠道管理，支持北京 / 新加坡 / 法兰克福及自定义完整端点、业务空间 ID (`WorkspaceId`) 实时预览端点、`qwen-audio-3.1-tts-flash / plus` 与 `3.0` 系列模型、语速 / 格式 (`mp3`/`wav`) / 超时配置，以及折叠式高级设置（单数 `instruction` 情绪指令带 400 自动降级重试、`language_hints`、`sample_rate` 与默认开启的 `enable_markdown_filter`）。
  - 三种引擎共享统一播放器、**独立音量滑块**与**气泡/语音毫秒级同步**。
- **多角色人设工坊**：内置 3 套性格预设（古灵精怪吐槽搭子 / 严谨高效督学助手 / 软萌好奇小助手），支持新建、重命名、另存为以及「自动在人设末尾附加 JSON 输出格式要求」开关与自定义模板。
- **通用 OpenAI 兼容大脑（VLM）**：支持任意 OpenAI Chat Completions 视觉接口， URL 自动补全（末尾加 `#` 原样直连）、多渠道方案管理、一键拉取模型列表、深度思考开关与思考强度配置、连续报错自动熔断保护。
- **可视化外观立绘**：无自定义立绘时自动展示清爽可爱的程序自绘 Q 版占位小人；支持一键导入 `.png` / `.gif` / `.webp` 自定义立绘、卡片墙实时切换与 **30%～400%** 高清缩放（v1.2.0，大尺寸下自动优化 GIF 内存与气泡边缘避让）。
- **现代双主题 + 中英双语控制台 + Windows 原生右键菜单（v1.1.0 / v1.2.0）**：左侧导航栏支持浅色/深色主题热切换（同步 Win11 深色标题栏）与 **「中 / EN」全局中英文一键热切换**（无需重启、绝不改写已保存的人设正文）；全局文本输入框统一采用 **Windows 原生 Win32 右键菜单**（v1.2.0，支持中英双语、高 DPI 精准定位、只读/密码框精准置灰保护）；实时统计本次会话与今日累计 Token 消耗，支持日志分级筛选。
- **双源自动更新检测（v1.1.0）**：监控日志页底部内置新版本更新推送通知栏，启动时后台静默检测（优先请求国内免翻墙版本接口，失败自动静默回退 GitHub Releases），点「前往下载」按当前中/英文界面自动分流官网下载页或 GitHub Releases。

---

## 🔒 隐私与数据安全说明

- **截屏全程仅在内存中处理，不写入本地磁盘**：`screen_watcher.py` 通过 `mss` 抓取画面后直接在内存（`io.BytesIO`）中完成缩放、JPEG 压缩与 Base64 编码，不在硬盘保存任何历史截图文件。
- **零遥测、匿名只读版本查询**：本项目不含任何数据收集、使用埋点或第三方中转逻辑。截图与对话上下文**仅直接发送至你在「大脑模型」中自行配置的 VLM API 接口**（若配置本地多模态模型，则数据完全不出本机）。软件启动时仅发起一次**匿名只读版本查询请求**（优先 `mewpix.com/aipet/version.json`，失败自动回退 GitHub Releases API，不携带任何用户数据、截图或配置信息），仅用于新版本更新提醒。
- **临时语音即用即删**：TTS 合成产生的临时音频在预加载入内存后（或发生异常/取消时）会立刻删除清理，不长期堆积临时文件。
- **配置与记忆本地保管**：你的 API Key、个性化设置与持久化对话记忆仅保存在程序同级目录的 `config.json` 与 `memory.json` 中（均已被 `.gitignore` 忽略），请注意妥善保管，切勿将包含真实 Key 或私人对话的本地文件上传至公开仓库。

---

## 下载与 Windows 安全拦截提示

> **关于 Windows Defender SmartScreen 蓝框提示**：
> 本项目为个人开源软件，**未购买商业代码签名证书**。首次双击预打包的 `AIpet.exe` 时，Windows 可能会弹出「Windows 已保护你的电脑」蓝色提示框（SmartScreen 拦截）。
> - 若你信任本项目 Releases 页面下载的官方包：点击蓝框中的 **「更多信息」→「仍要运行」** 即可正常启动；
> - 若你更希望完全透明可审计：欢迎直接克隆源码，按照下方 [方式二：从源码运行](#方式二从源码运行) 使用自己的 Python 环境运行或自行打包。

---

## 快速上手

### 方式一：直接运行预打包版本（推荐新手）

1. 在 Releases 页面下载并解压压缩包，双击 `AIpet.exe` 即可运行（无需安装 Python）。
2. 首次启动会自动在 `AIpet.exe` 同级目录生成干净的默认 `config.json`，并弹出后台控制台与桌面 Q 版小人。
3. **默认语音已开箱就绪**：软件默认使用「Windows 系统语音（离线兜底）」，你可以先切到左侧 **「🗣️ 嘴巴语音」** 点击 **「🔊 测试发声」** 立刻试听效果。
4. 进入左侧 **「🧠 大脑模型」** 页面配置识图大模型：
   - 填写你的多模态视觉模型（VLM）服务商 **Base URL**、**API Key** 与 **Model 名称**（点击「🔄 获取模型」可自动拉取并模糊搜索）。
   - 点击 **「💾 保存大脑配置」**，再用 **「🧪 立刻测试识图」** 验证连通性。
5. 打开左侧栏底部的 **「自动看屏」** 开关，或双击桌面小人即可立刻看屏吐槽一次！

### 方式二：从源码运行

需要 Python 3.10+（推荐 Python 3.11，Windows 10/11）：

```bash
pip install -r requirements.txt
python main.py
```

---

## 开箱即用 & 进阶 TTS 推荐指南

在控制台 **「🗣️ 嘴巴语音」** 页顶部的 **「TTS 引擎」** 下拉框中，可以按你的硬件与预算随时切换语音方案：

| 方案档位 | 适用人群 | 配置方式 | 特点 |
| --- | --- | --- | --- |
| **1. Windows 系统语音（离线兜底）** | **所有新手 / 开箱即用** | 保持默认引擎即可；点击「🔄 刷新系统音色」可选本机中文/英文语音包（如 `Microsoft Huihui Desktop`）并调节语速 | 零配置、免 API Key、离线免费、不占显卡显存 |
| **2. 云端硅基流动 / OpenAI 兼容 API** | **零显卡 / 追求自然或云端克隆音色** | 切换引擎为 `OpenAI 兼容 TTS API`，填入 `https://api.siliconflow.cn/v1`、API Key 与模型（如 `FunAudioLLM/CosyVoice2-0.5B`），点「🔄 获取音色」或展开高级设置上传云端参考音色 | 自动拉取云端自建音色 + 8 个带模型前缀的官方预设；支持 `<|endofprompt|>` 情绪前缀与可视化音色管理 |
| **3. 阿里云百炼 (Qwen-Audio-TTS)** | **零显卡 / 高拟真中文及多语种情绪表达** | 切换引擎为 `阿里云百炼 (Qwen-TTS)`，选择地域并填写 `WorkspaceId`（或自定义端点）、API Key、模型（默认 `qwen-audio-3.1-tts-flash`）与音色 ID（如 `longanhuan_v3.1`） | 独立多渠道方案，支持情绪 `instruction`（400 自动降级）、语言提示、采样率与 Markdown 符号自动过滤 |
| **4. 本地 Kokoro-FastAPI** | **零显卡或轻度本地部署** | 本地启动 Kokoro-FastAPI 后，选择 `OpenAI 兼容 TTS API`，Base URL 填 `http://127.0.0.1:8880/v1`（Key 留空），点「获取模型 / 获取音色」 | 开源轻量、CPU 亦可流畅运行、无接口费用 |
| **5. 本地 CosyVoice 3 / GPT-SoVITS** | **有独立显卡 / 二次元高拟真音色克隆** | 另行部署支持 OpenAI `/v1/audio/speech` 的 **CosyVoice 3** 或 **GPT-SoVITS** API 服务，填入本地地址（如 `http://127.0.0.1:50000/v1`）即可一键拉取音色 | 还原度极高；情绪注入方式选 `instructions 字段（默认）` 并填 `用{emotion}的语气说` 即可透传 VLM 情绪 |

### 🎙️ 硅基流动参考音色上传与情绪前缀指南（v1.3.0）

1. 在 **「🗣️ 嘴巴语音」** 页选择引擎 **`OpenAI 兼容 TTS API`**，填写 Base URL `https://api.siliconflow.cn/v1`、你的 API Key，以及 Model `FunAudioLLM/CosyVoice2-0.5B`。
2. **直接使用官方预设音色**：点击 **「🔄 获取音色」**，AIpet 会优先拉取你已上传的云端音色并排在列表最前，随后自动追加带当前模型前缀的 8 个官方预设（如 `FunAudioLLM/CosyVoice2-0.5B:anna`、`...:alex` 等），选中即可直接发声。
3. **上传制作自己的参考音色**：展开下方 **「高级设置」** 折叠卡片，点击 **「🎙️ 上传 / 管理云端参考音色（兼容硅基流动）」**（直接读取当前表单，无需先保存）：
   - 选择一段 **8~10 秒、不超过 30 秒** 的清晰单人声本地音频（`.mp3` / `.wav` / `.opus` / `.pcm`）；
   - 填写自定义音色名称（`customName`，建议仅含字母/数字/下划线/连字符）与该音频对应的准确文字内容（`text`）；
   - 点击 **「☁️ 上传并制作音色」**，成功后会自动将生成的 `speech:...` URI 填入主界面 `Voice` 框并刷新下方列表，列表支持一键「选用」与二次确认「删除」。
4. **开启 CosyVoice2 情绪控制**：在高级设置中将 **「情绪注入方式」** 切换为 **`文本前缀 <|endofprompt|>`**，并在「情绪指令模板」填写如 `用{emotion}的语气说`（留空则不拼接），发送时会自动拼成 `{rendered_emotion}<|endofprompt|>{text}` 且不再携带 `instructions` 字段。

### ☁️ 阿里云百炼 (Qwen-Audio-TTS) 配置指南（v1.3.0）

1. 在 **「🗣️ 嘴巴语音」** 页将 **「TTS 引擎」** 切换为 **`阿里云百炼 (Qwen-TTS)`**（支持独立的渠道方案保存 / 另存为 / 重命名 / 删除）。
2. 选择 **服务地域**（华北2北京 `cn-beijing` / 新加坡 `ap-southeast-1` / 德国法兰克福 `eu-central-1`）并填写百炼控制台的 **业务空间 ID (`WorkspaceId`)**，下方会实时预览最终端点：
   `https://{WorkspaceId}.{region}.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer`（也可切换为「自定义完整端点 URL」手动指定）。
3. 填入百炼 **API Key**，选择或手动输入模型（内置 `qwen-audio-3.1-tts-flash`、`qwen-audio-3.1-tts-plus`、`qwen-audio-3.0-tts-flash`、`qwen-audio-3.0-tts-plus`），并在 **Voice** 中选用示例音色 `longanhuan_v3.1` 或填入任意系统音色 ID / 音色复刻与音色设计返回的自定义音色 ID。
4. 按需展开 **「高级设置」** 配置情绪指令模板（写入单数 `input.instruction`，若模型不支持返回 400 会自动去除该字段重试并记 `WARN`）、目标语言提示（`language_hints`）、采样率（`sample_rate`）与「自动过滤 Markdown」（默认开启）。

---

## OpenAI 兼容 VLM / TTS URL 补全规则（Cherry Studio 风格）

- 填写纯域名（如 `https://api.openai.com`）时，会自动补全为 `/v1/chat/completions` 或 `/v1/audio/speech`。
- 路径末尾已包含 `/v1`、`/api/v3`、`/api/paas/v4`、`/compatible-mode/v1` 等版本段时，直接拼接目标端点，不会重复拼接 `/v1`。
- 若中转站或自定义服务使用非标准固定路径，可在 URL 末尾加上 **`#`**（例如 `https://example.com/custom/chat#`）开启原样直连，输入框下方会实时预览最终请求地址。

---

## 自定义桌宠立绘

1. 打开控制台 **「🖼️ 外观立绘」** 页面。
2. 点击 **「➕ 导入立绘」**，单选或多选透明背景 `.png`、动态 `.gif` 或 `.webp` 图片，即可自动复制到 `assets/skins/` 并立即切换生效。
3. **进阶多状态立绘**：你也可以将按状态命名的图片（`idle.png`、`think.png`、`talk.png`、`happy.png`、`tease.png`、`shock.png`、`drag.png`，同样支持 `.gif` / `.webp`）放入 `AIpet.exe` 同级的 `assets/` 目录，并选中「内置小人 / 多状态目录」卡片，桌宠就会根据思考、说话、开心、调侃、惊讶、拖拽状态自动切换对应画面。

---

## 常见问题（FAQ）

### Q1：开了系统代理（如 Clash / v2ray）后，连接本地 `127.0.0.1` 的 TTS 或 VLM 报错（502 / 超时）？
- AIpet 在程序启动入口已自动为 `localhost`、`127.0.0.1`、`0.0.0.0`、`::1` 注入 `NO_PROXY`，并且对本机回环地址的 HTTP 请求自动设置 `trust_env=False` 绕过系统代理。
- 如果仍无法连通，请检查：
  1. 本地 TTS / VLM 服务是否确实监听在对应端口且已启动；
  2. 若使用了 TUN 模式虚拟网卡，请在代理规则中将本机回环/局域网地址设为直连（`DIRECT`）；
  3. 确认 Base URL 填写的是 `http://127.0.0.1:端口/v1` 而不是误写成 `https://`。

### Q2：怎么导入自己的 `.png` / `.gif` / `.webp` 立绘？会影响开源目录吗？
- 在控制台左侧 **「🖼️ 外观立绘」** 点击 **「➕ 导入立绘」** 即可导入（支持多选，自动处理重名），导入的文件保存在 `AIpet.exe` 同级的 `assets/skins/` 目录中。
- 源码仓库的 `.gitignore` 已默认忽略 `assets/skins/`、`config.json`、`usage_stats.json`、`memory.json` 和 `aipet_crash.log`，放心使用与二次开发，不用担心误提交私人立绘、历史对话或 API Key。

### Q3：为什么自动看屏连续报错 3 次后就自动暂停了？
- 这是内置的**防风控熔断保护**：当 API Key 失效、余额不足、网络断连或接口限流时，连续失败达到阈值（默认 3 次）后会自动暂停定时看屏，并在控制台与系统托盘给出提示，避免后台无休止重试触发服务商风控或白白报错。
- 排查完网络、API 余额或模型名称后，在控制台左侧栏重新打开 **「自动看屏」** 开关（或右键桌宠点击「恢复自动看屏」）即可恢复。

### Q4：Windows 系统语音里没有中文女声，或者想增加更多系统音色怎么办？
- 打开 Windows **设置 → 时间和语言 → 语音 → 管理语音 → 添加语音**，安装「中文（简体，中国）」语音包后，回到 AIpet 点击 **「🔄 刷新系统音色」** 即可在下拉框中选中。

### Q5：无黑框运行闪退或遇到异常怎么排查？
- 程序运行期的未捕获异常会自动记录在 `AIpet.exe` 同级目录的 `aipet_crash.log` 中；常规接口报错和 Token 统计可直接查看控制台 **「📊 监控日志」** 页面。

---

## 本地自行打包 `.exe`

安装 `pyinstaller` 后，在项目根目录运行：

```bat
build_exe.bat
```

打包产物位于 `dist\AIpet\AIpet.exe`（`--onedir` + `--windowed` 模式）。运行时生成的所有个人配置文件（`config.json`、`usage_stats.json`、`memory.json`、`assets/skins/`）以及异常日志（`aipet_crash.log`）均保存在 `AIpet.exe` 同级目录，方便迁移与备份。

---

## 开源协议

本项目采用 **[GNU General Public License v3.0 (GNU GPLv3)](LICENSE)** 开源协议发布。你可以自由使用、修改和再分发本项目，但衍生作品在分发时须同样以 GPLv3 开源并保留原始版权声明。
