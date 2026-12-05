# 混合大脑 v2：实施与验收

## 路线对比

| 路线 | 用途 | 状态 |
| --- | --- | --- |
| faster-whisper small（CPU INT8） | STT 显式回退、评测对照 | 保留 |
| MLX Whisper large-v3-turbo q4（Apple GPU） | 中英混说 | 默认；M4 真权重与语料基线待补 |
| DeepSeek + Qwen3 本地热备 | 深度对话；断网仍可用 | P3 起实施 |

## 已否决路线

- SenseVoiceSmall：权重授权存疑，暂不采用。上游模型卡链接 FunASR 自定义许可，与 ModelScope 的 Apache-2.0 标注不一致。P1 不下载权重、不引入 sherpa-onnx。
- ChatTTS / Ultralytics：分别不满足商用许可约束、依赖许可约束。

## 商用合规

- 分查框架、模型原始权重、量化产物及参考声权授权；不把仓库许可证当作所有产物的许可证。OpenAI Whisper 上游权重标 MIT；发布前核对选用的 MLX 转换版本和来源。
- `mlx-whisper==0.4.3` 的推理入口不导入 PyTorch，发行元数据却强制依赖它；Apple Silicon Python 3.12 下先装推理依赖，再跳过该包的依赖解析。勿直接 `pip install mlx-whisper`。先激活运行时 venv：

  ```sh
  python -m pip install 'mlx>=0.11' numba numpy tqdm more-itertools tiktoken huggingface_hub scipy
  python -m pip install --no-deps mlx-whisper==0.4.3
  STT_ENGINE=mlx_whisper python main.py
  ```

- BSD-3-Clause 已放行（含 `numba`、`scipy`）；仍拦截 BSD-4-Clause、GPL/AGPL 等不合规许可证。独立无 torch 环境已验证 GPU 音频特征，尚未完成真权重识别。
- 可设 `STT_MLX_MODEL` 指向审查通过的本地权重目录或 Hugging Face repo；自动优先有权重且声明 4-bit 的 `~/reachy-mini-cli/models/whisper-large-v3-turbo`，否则由 Hugging Face 下载并缓存 `mlx-community/whisper-large-v3-turbo-q4`。生产证据仍需实麦验证。API Key 只经进程环境输入，不写入文件。
- P3a 云端默认 `DEEPSEEK_MODEL=deepseek-chat`；实 API 联调确认可用 ID 后可通过环境变量覆盖。用 `httpx[http2]` 复用连接。路由配置：`LLM_MODE=auto|cloud|local`、`CLOUD_FIRST_TOKEN_TIMEOUT=1.5`、`CLOUD_STALL_TIMEOUT=4.5`、`CLOUD_RETRY_AFTER=300`、`CLOUD_RECOVER_AFTER=900`，时间单位秒。P3c 已接入 `main.py`；`CLOUD_TEMPERATURE=0.65` / `LOCAL_TEMPERATURE=0.5`。缺 `h2` 时降级 HTTP/1.1。`WEB_SEARCH_ENABLED=1` 时仅 `deepseek-chat` 可调用一次搜索（Tavily 优先、无 Key 时不挂载）；3.5 秒、3 条、800 字。
- 停顿补话：只保留未播原始转写片段（最多 3 段，各自保留 8 秒），拼好后交给新 `turn_id`；进入 `SPEAKING` 或主动打断清空。`VAD_SILENCE_FRAMES=19`（570ms），便于实麦 A/B。

- P3b：最近 18 轮 + 淘汰轮次的异步滚动摘要 + 空闲 180 秒后更新画像（`~/.reachy-mini/profile.json`，下次启动才加载进固定 System Prompt）。云关闭/冷却 → 跳过后台推理，不占用本地 MLX。`MOTION_TAGS=auto` 默认云开、本地关；`1`／`0` 强制开／关。标签动作绑定音频设备回调的首帧；仅标签或标点不合成，直接触发。P3c 已接线；头部最终合成目标硬限 yaw 6°／pitch 4°／12°/s。三句 A/B 可运行 `for lang in Auto Chinese; do TTS_MIXED_LANGUAGE=$lang python -m scripts.tts_ab; done`，输出到系统临时目录。

## M4 16GB 待补基线

1. **STT**（语音链路收口后统一上 M4，默认 `mlx_whisper`）：自备 16 kHz 单声道 PCM16 WAV，至少 8 中 / 6 英 / 6 中英混说或混合短口语；JSONL 每行示例 `{"wav":"clips/001.wav","lang":"mixed","text":"帮我 check 一下"}`。路径相对于清单。运行 `python -m scripts.bench_stt corpus.jsonl --engine both`。输出预热后 `t_p50/t_p95`（ms）、CER、英文词 WER（纯中文为 `null`）、语言过滤误杀率（不含普通空转写）。不强制语言提示，按语种分组。
2. **VAD**：`python scripts/selfcheck.py --vad [--vad-wav speech.wav]` 测离线 ONNX；自定义路径设 `VAD_MODEL`。本机 330ms 实麦偏早；现为 570ms，待复测自然停顿、播报时 12 帧打断及起音完整性。
3. **对话/语音**：云端和本地分别测 TTFT P50/P95、端到端首声及双语同音色；验证断网切换、恢复和首句后不重说。
4. **稳态及冷启动**：M4 满栈 600s，记录进程 RSS、整机内存趋势及 Swap 增量；独立无 PyTorch 虚拟环境可启动完整栈。
