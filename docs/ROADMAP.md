# 混合大脑 v2：实施与验收

## 当前架构（P3.5 已实麦验证）

| 层 | 实现 | 状态 |
| --- | --- | --- |
| STT | `mlx-whisper` large-v3-turbo q4（默认，`STT_ENGINE=mlx_whisper`）；`faster-whisper small` INT8 为显式回退 | 实麦通过；M4 语料基线待补 |
| VAD | Silero ONNX 帧级（480/512+64 窗口），570ms 默认收尾、15s 硬切 | 实麦通过 |
| LLM | DeepSeek `deepseek-chat` 主 + `mlx_lm.server` 本地热备；`LLM_MODE=auto\|cloud\|local` | 云端稳态通过 |
| 联网 | 按需 `web_search`（Tavily 优先，Brave 次选），单轮 3.5s / 3 条 / 800 字 | 代码就绪，M4 质量待测 |
| TTS | Qwen3-TTS 12Hz 8bit，Serena 单声双语；`TTS_VOICE_MODE=preset\|clone` | 首块 0.1–0.3s；clone 需 Base 权重 |
| 记忆 | 18 轮窗口 + 6 轮异步滚动摘要 + 空闲 180s 画像 | 长期记忆已生效 |
| 动作 | `[nod][shake][tilt][perk]` + 思考/确认微动作；最终 yaw 6° / pitch 4° / 12°/s | 通过 |

## 已否决路线

- **SenseVoiceSmall**：上游模型卡走 FunASR 自定义许可，与 ModelScope 的 Apache-2.0 标注冲突。改用纯 MIT 链路的 `mlx-whisper`，不引入 `sherpa-onnx`、`torch`、`funasr`。
- **ChatTTS / Ultralytics**：前者不满足商用许可约束，后者依赖许可约束；见根目录 `ChatTTS-Plan.md`（已作废）。
- **DashScope Live（`scripts/voice_live.py`）**：仅保留显式 opt-in 的对照基线，非生产路径。

## 商用合规清单

| 组件 | 许可证 | 结论 |
| --- | --- | --- |
| 仓库自身代码 | MIT | 可商用 |
| OpenAI Whisper 上游权重 | MIT | 可商用；需核对所用 MLX 转换版本来源 |
| `mlx` / `mlx-whisper` | MIT | 可商用（`mlx-whisper` 元数据强依赖 `torch`，按下方免 torch 方式安装） |
| Silero VAD v6.2.1 | MIT | 可商用（仅取 ONNX 权重） |
| Qwen3-TTS 12Hz 8bit | Apache-2.0 | 可商用；`clone` 模式必须确认参考音频的声纹授权 |
| DeepSeek API | 商业 API 条款 | 按服务条款使用，Key 只走进程环境 |
| Tavily / Brave Search API | 商业 API 条款 | 按量计费，结果视为不可信数据 |
| `numba` / `scipy` | BSD-3-Clause | 已放行 |
| BSD-4-Clause / GPL / AGPL / CC-BY-NC | — | 一律拦截 |

分查框架、模型原始权重、量化产物与参考声纹授权；不把仓库许可证当作所有产物的许可证。API Key 只经进程环境输入，不写入任何文件。

## 关键运行参数

- 路由：`LLM_MODE=auto|cloud|local`；`CLOUD_FIRST_TOKEN_TIMEOUT=3.0`（`tool_calls` delta 也算进度）、`CLOUD_STALL_TIMEOUT=4.5`、`CLOUD_RETRY_AFTER=300`、`CLOUD_RECOVER_AFTER=900`；`CLOUD_TEMPERATURE=0.65`、`LOCAL_TEMPERATURE=0.5`。
- 失败语义：云失败 + 本地成功 → 粘滞 300s；本地连接失败（`APIConnectionError` 等）→ 不粘滞、不计入冷却、下一轮重试云端；无回复的失败轮清空未播缓冲。
- 语音：`STT_INITIAL_PROMPT=`（空即不注入，避免指令泄漏）、`VAD_SILENCE_FRAMES=19`、`VAD_MAX_SPEECH_SEC=15`。
- TTS：`TTS_MODEL_SIZE=0.6b|1.7b`、`TTS_VOICE_MODE=preset|clone`、`TTS_REF_AUDIO`/`TTS_REF_TEXT`（clone 必填）、`TTS_MIXED_LANGUAGE=Auto|Chinese`、`TTS_ZH_TEMPERATURE=0.55`/`TTS_EN_TEMPERATURE=0.5`/`TTS_TOP_P=0.85`/`TTS_REPETITION_PENALTY=1.15`。每轮播完回空闲态调 `mx.clear_cache()`。
- 停顿补话：只保留未播原始转写片段（≤3 段、各 8s 过期），拼好后交给新 `turn_id`；进入 `SPEAKING` 或主动打断清空。
- 幻觉过滤：字幕署名（含 `优优独播剧场` / `YoYo Television`）、句首字幕横杠、纯标点整段丢弃。

## 端到端基线工具

```bash
# 双脑对比（各 3 次；产出 bench_out/probe_cloud.json / probe_local.json）
python scripts/bench_voice.py --mode local --llm-mode cloud --runs 3 --audio clips/ask_16k.wav
python scripts/bench_voice.py --mode local --llm-mode local --runs 3 --audio clips/ask_16k.wav

# 满栈浸泡（RSS/Swap/FPS/CPU + 断网切本地再回云）
python scripts/selfcheck.py --full-stack-seconds 600
```

`probe_*.json` 记录每次的 `stt_ms`、`ttft_ms`、`e2e_first_sound_ms` 及三者 P50/P95；`soak_600s.json` 记录主进程与 TTS 子进程 RSS 峰值、`sysctl vm.swapusage` 前后差值、视觉 FPS、CPU 峰值与断网演练结果。

## M4 16GB 待补基线（真机空白槽位）

1. **STT 语料**：自备 16 kHz 单声道 PCM16 WAV，≥8 中 / 6 英 / 6 中英混说；JSONL 每行 `{"wav":"clips/001.wav","lang":"mixed","text":"帮我 check 一下"}`，路径相对清单。运行 `python -m scripts.bench_stt corpus.jsonl --engine both`，记录预热后 `t_p50/t_p95`、CER、英文 WER、语言过滤误杀率。
2. **VAD**：`python scripts/selfcheck.py --vad [--vad-wav speech.wav]`；复测自然停顿、播报期 12 帧打断、起音完整性。
3. **双脑**：上表 `bench_voice` 两条命令各跑一遍，记录 cloud/local 的 TTFT 与端到端首声 P50/P95，确认断网切换与恢复不重说。
4. **稳态**：`selfcheck.py --full-stack-seconds 600`，确认无 Swap 持续增长、TTS 子进程 RSS 无爬升、视觉 FPS 与 CPU 达标。
5. **声纹**：clone 需下载 `Qwen3-TTS-12Hz-*-Base-8bit` 并设 `TTS_MODEL_DIR`；用自录双语音频做 A/B 试听与授权确认。
