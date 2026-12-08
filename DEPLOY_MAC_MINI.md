# Mac mini (16GB) 部署适配

目标机：M4 Mac mini 16GB，无内置麦/摄像头，外接 Reachy Mini + USB 相机/麦克风。
开发机：M5 Pro 24GB。视觉 CPU 运行；实测见文末「实测与未测」。

## 1. 同步

```bash
rsync -av --delete \
  --exclude '.deltabox/' --exclude 'bench_out/' --exclude '__pycache__/' \
  --exclude '*.pyc' --exclude '.git/' --exclude '.env' \
  ~/Documents/ChatGPT/Reachy/ macmini:~/Reachy/

rsync -av ~/reachy-mini-cli/   macmini:~/reachy-mini-cli/     # SDK + 常驻 daemon + 运行时 venv
rsync -av ~/mlx-audio-venv/    macmini:~/mlx-audio-venv/      # Qwen3-TTS 推理 venv
rsync -av ~/mlx-venv/          macmini:~/mlx-venv/            # mlx_lm.server（本地热备）
rsync -av ~/reachy-mini-cli/models/ macmini:~/reachy-mini-cli/models/
```

路径不同用 `.env` 覆盖（`TTS_MODEL_DIR`、`MLX_AUDIO_VENV_PY`），**勿改代码里的硬编码**。

## 2. 初始化（无 torch）

```bash
# 运行时 venv（Python 3.12）：Reachy SDK + 视觉 + STT
source ~/reachy-mini-cli/.venv/bin/activate
pip install -r requirements.txt

# mlx-whisper：发行元数据强制依赖 torch，必须拆两步，避免把 torch 拖进来
python -m pip install 'mlx>=0.11' numba numpy tqdm more-itertools tiktoken huggingface_hub scipy
python -m pip install --no-deps mlx-whisper==0.4.3
python -c "import mlx_whisper, sys; assert 'torch' not in sys.modules; print('no-torch OK')"

# Silero VAD v6.2.1（仅 ONNX 权重，不装 silero-vad 包）
mkdir -p ~/reachy-mini-cli/models
curl -fL https://raw.githubusercontent.com/snakers4/silero-vad/v6.2.1/src/silero_vad/data/silero_vad.onnx \
  -o ~/reachy-mini-cli/models/silero_vad.onnx
python scripts/selfcheck.py --vad      # 可加 --vad-wav speech.wav

cp .env.example .env                   # 设备名用 python scripts/list_devices.py 查
```

## 3. macOS 权限

- 系统设置 > 隐私与安全性 > **相机** / **麦克风**：允许运行 main.py 的终端或 Python。
- 未授权时视觉降级为 no-op，不崩；设备被占用或拔除 → 自动降级，重插后重启进程。

## 4. 启动

```bash
# 本地热备 LLM：限制 KV 与 Prompt Cache，避免 16GB 被吃满
~/mlx-venv/bin/mlx_lm.server --model mlx-community/Qwen3-4B-4bit --port 8080 \
  --max-tokens 512 \
  --prompt-cache-size 4 --prompt-cache-bytes 536870912 \
  --kv-bits 4 --kv-group-size 64 --quantized-kv-start 0 \
  --prefill-step-size 512

# 主程序（设备自适应，读 .env）
~/reachy-mini-cli/.venv/bin/python -u main.py
```

- `--kv-bits 4 --kv-group-size 64`：量化 KV，配合 `--quantized-kv-start 0` 从首 token 生效。
- `--prompt-cache-size/--prompt-cache-bytes`：限制常驻前缀缓存条数与字节（上例 4 条 / 512MB）。
- `--max-tokens 512`：本地回复长度上限；`Qwen3-4B-4bit` 常驻约 2.4GB，留足 TTS + STT 空间。
- 不加 `--pipeline`、不做 speculative decoding，串行解码更省内存。
- LLM 在别的机器时把 `.env` 的 `LLM_BASE_URL` 指向该机 IP。

## 5. 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `LLM_MODE` | `auto` | `auto`/`cloud`/`local`；auto 云失败切本地 |
| `LLM_BASE_URL` / `LLM_MODEL` | `http://127.0.0.1:8080/v1` / `mlx-community/Qwen3-4B-4bit` | 本地 OpenAI 兼容端点 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 云端模型 ID |
| `DEEPSEEK_API_KEY` | — | 仅进程环境；缺省则纯本地 |
| `TAVILY_API_KEY` / `BRAVE_API_KEY` | — | 云端联网搜索，Tavily 优先 |
| `WEB_SEARCH_ENABLED` | `1` | `0` 完全不挂载 `web_search` |
| `CLOUD_FIRST_TOKEN_TIMEOUT` / `CLOUD_STALL_TIMEOUT` | `3.0` / `4.5` | 首 token 与块间超时（秒） |
| `CLOUD_RETRY_AFTER` / `CLOUD_RECOVER_AFTER` | `300` / `900` | 粘滞与三次失败后的冷却（秒） |
| `CLOUD_TEMPERATURE` / `LOCAL_TEMPERATURE` | `0.65` / `0.5` | 采样温度 |
| `STT_ENGINE` | `mlx_whisper` | `whisper` 回退 CPU INT8 |
| `STT_MLX_MODEL` | `mlx-community/whisper-large-v3-turbo-q4` | 显式给 `…-q4` 才复用本地 4bit 快照 |
| `STT_INITIAL_PROMPT` | 空 | 保持空；填指令会被 Whisper 念出来 |
| `VAD_SILENCE_FRAMES` / `VAD_MAX_SPEECH_SEC` | `19` / `15` | 570ms 收尾；单段硬切上限 |
| `VAD_MODEL` | `~/reachy-mini-cli/models/silero_vad.onnx` | ONNX 权重路径 |
| `TTS_MODEL_DIR` / `TTS_MODEL_SIZE` | 0.6B CustomVoice 8bit / `0.6b` | `1.7b` 仅换默认目录 |
| `TTS_VOICE_MODE` | `preset` | `clone` 需 `*-Base` 权重 |
| `TTS_SPEAKER` | `Serena` | 仅 `preset` 模式；可在「设置 → 声音 → TTS 预设音色」切换，如 `Vivian`（清亮女声） |
| `TTS_REF_AUDIO` / `TTS_REF_TEXT` | 空 | clone 必填，24kHz 参考音频 + 逐字文本 |
| `TTS_MIXED_LANGUAGE` | `Auto` | 混说段语言，可设 `Chinese` 做 A/B |
| `TTS_ZH_TEMPERATURE` / `TTS_EN_TEMPERATURE` / `TTS_TOP_P` / `TTS_REPETITION_PENALTY` | `0.55` / `0.5` / `0.85` / `1.15` | 显式采样，避免回退到库默认 |
| `MOTION_TAGS` | `auto` | `auto` 云开本地关；`1`/`0` 强制 |
| `DIALOGUE_LOG` | `~/.reachy-mini/dialogue.jsonl` | 完整对话 JSONL（0600） |
| `MLX_AUDIO_VENV_PY` | `~/mlx-audio-venv/bin/python` | TTS worker 解释器 |
| `REACHY_HOST` / `REACHY_PORT` / `REACHY_MEDIA_BACKEND` | `reachy-mini.local` / `8000` / `no_media` | 连接参数 |
| `AUDIO_DEVICE_KEYWORD` / `AUDIO_DEVICE_INDEX` | `Reachy Mini Audio` / — | 声卡匹配 |
| `CAMERA_KEYWORDS` / `CAMERA_INDEX` | `Reachy Mini Camera` / — | 相机匹配 |
| `VISION_ENABLED` / `VISION_FPS` / `VISION_LOST_SECONDS` | `true` / `5` / `2.5` | 视觉开关与频率 |
| `VISION_MAX_YAW_DEG` / `VISION_MAX_PITCH_DEG` / `VISION_RATE_DEG_S` | `6` / `4` / `12` | 注视限幅与限速 |
| `VISION_DEAD_ZONE` / `VISION_EMA` / `VISION_INVERT_*` | `0.08` / `0.25` / `false` | 死区、平滑、方向 |
| `DRUM_DEBUG_UI` / `DRUM_DEBUG_PORT` | `0` / `8765` | 本地频谱+标注台；`1` 才启动，关闭时主链路零开销 |

## 6. 防休眠与自检

```bash
caffeinate -dimsu ~/reachy-mini-cli/.venv/bin/python -u main.py

python scripts/selfcheck.py --vision-seconds 5      # 设备/视觉/整机 RSS
python scripts/selfcheck.py --vad --vad-wav speech.wav
python scripts/selfcheck.py --full-stack-seconds 600   # 满栈浸泡 + 断网演练
```

验收红线：视觉常驻内存增量 < 200MB、CPU 运行、整机 RSS 在 16GB 预算内、转头平滑（EMA+限速+死区）、
语音打断正常（视觉不阻塞 30Hz 控制循环）、600s 浸泡 Swap 无持续增长。

`--full-stack-seconds` 会真实加载 STT/TTS/LLM 并先做一次预热解码，再每 5s 采样主进程与 TTS 子进程 RSS、CPU；
结束写 `bench_out/soak_<N>s.json`，含 `rss_peak_main_mb`、`rss_peak_tts_mb`、`swap_before/after/delta`、`vision_fps`、
`cpu_peak_pct` 与 `drill`（云端 → 模拟断网 → 恢复三段的 engine 判定）。无 `DEEPSEEK_API_KEY` 时 `drill.skipped`。

## 7. 实测与未测

本机（M5 Pro 24GB）实测：
- 视觉：检测 3.6 FPS、CPU 峰值 13.6%、视觉内存增量 ≈39MB、整机总 RSS 10706 MB（2026-11-19）。
- 语音：云端 `deepseek-chat` 稳态、长期记忆生效、15s 长段录写完整、TTS 首块 0.1–0.3s（2026-11-2x 实麦）。
- 浸泡：`--full-stack-seconds 25` 冒烟通过——主进程 686MB、TTS worker 148MB、SwapΔ 0MB（预热后）。

未测 / 待真机：
- M4 16GB 上的视觉内存、CPU、FPS 与 600s 浸泡数字：未实测，勿用开发机数字顶替。
- clone 声纹：本地只有 0.6B CustomVoice（`speaker_encoder=None`），需下载 `…-Base-8bit` 才能验证。
- 真实 Tavily/Brave 搜索结果质量与 `web_search` 端到端时延。
- 转头平滑、开着视觉时的语音打断、真实点头幅度：未在真机测完。
- SDK 机械上限（相对偏航 65°、机身 160°）是电机行程，不是稳定站立范围；注视已封顶 yaw 6° / pitch 4° / 12°/s。
- 猫跟随：无人脸时才小幅跟随「正在动的最大猫」，不识别个体（robot/vision.py）。

## 8. 鼓点调试台（可选，默认关）

`DRUM_DEBUG_UI=1` 才会启动，监听 `127.0.0.1:${DRUM_DEBUG_PORT:-8765}`；v2 与 legacy 引擎都接同一套遥测，
关闭时主链路只剩一次模块属性读取，不改检测与运动逻辑。

```bash
# 只抓音 + 开调试台，不连机器人（一边 Spotify 听歌一边标注）
# 音源默认 Process Tap（tools/audio_tap.swift，16kHz 无损）；tap 不可用它才降级麦克风
DRUM_DEBUG_UI=1 ~/reachy-mini-cli/.venv/bin/python scripts/drum_ui.py

# 备份：BlackHole 虚拟声卡
DRUM_DEBUG_UI=1 MUSIC_AUDIO_SOURCE=blackhole MUSIC_AUDIO_DEVICE="BlackHole 2ch" \
  ~/reachy-mini-cli/.venv/bin/python scripts/drum_ui.py

# 随主程序一起开
DRUM_DEBUG_UI=1 ~/reachy-mini-cli/.venv/bin/python -u main.py
```

首次用 tap 要先给终端「系统设置 > 隐私与安全性 > 屏幕与系统音频录制」权限，否则 `audio_tap`
读不到声音（日志会提示降级）。tap 走 `music/tap.py` 的 `kill_stale()`，不会和 `main.py` 抢同一个 tap。

浏览器打开 `http://127.0.0.1:8765/`：顶栏歌名/`mm:ss.s`/母类/BPM/RMS；左上 12 频段柱（红虚线=本曲地板，
超出高亮）；右上 KICK/SNARE/TOM/HAT 分数条与 `FIRE(0.32)` 刻度；中间 6s 四轨时间轴。
快捷键 `1/2/3/4` 标 FN（自动回退 300ms 补偿人耳延迟）、`Q/W/E/R` 标 FP（取最近 1s 内该类最后一次程序命中）、
`Space` 冻结；点轨道上的程序点=FP，点空白=FN。标记落 `logs/drum_annotations.jsonl`（0600，含 ±200ms 特征窗与
曲目元数据），撤销写墓碑记录不改旧行；底栏可导出 JSONL/CSV。

legacy 引擎只有 6 个窄频段，映射到 12 谱带轴：kick→sub+kick_body、tom→low/mid/high_tom、snare_body、
kick_click→kick_click、snare_snap→snare_snap、hihat→metallic；`drum_res`/`attack_mid`/`high_air` 恒 0
（legacy 无此段），地板线也不显示。

## 9. GUI 控制台（SwiftUI）

原生单窗口 App，打开即拉起本地后端、确保 daemon 在线并连上 Lite；所有能力复用现有 Python 栈。

```bash
# 打包并运行（ad-hoc 签名，够本机双击；首次会申请相机/麦克风权限）
cd app-macos && sh Scripts/bundle.sh && open build/ReachyConsole.app

# 开发调试：先勾选「设置 > 演示替身」可无硬件跑界面
cd app-macos && swift run --build-system native ReachyConsole

# 后端契约冒烟（不碰真机/音频，CI 用）
python scripts/gui_smoke.py
```

- 后端：`<python> -u -m app.bridge --handshake <tmp>/handshake.json`，cwd 为仓库根；只绑 `127.0.0.1`，
  端口随机，令牌写 0600 握手文件，App 读文件后带 `Authorization: Bearer` 连 HTTP/WS。
- 默认解释器 `~/reachy-mini-cli/.venv/bin/python`（需含 `reachy_mini`/`sounddevice`；`fastapi`/`uvicorn`
  已在运行时 venv 内）。daemon 由 `start-reachy-lite.fish <serial>` 拉起（Lite USB 直连、`--no-media`）。
- 退出语义：关窗口只收起；⌘Q 停会话 → 平滑归位 → 停本次拉起的 daemon；⌘. 急停归位但保留 daemon。
- 设置：`hot` 立即生效，`tts/stt/llm/vlm` 重建子系统，`session` 重开会话，`process` 下次生效；
  写 `.env` 保留注释/未知行、0600、原子替换，保存前界面显示 diff。
- 密钥只进 macOS 钥匙串，启动后端时以环境变量注入（不在 `.env`、日志、事件流里出现）。
- 实验室可运行：视觉自检、VAD 自检、满栈浸泡、`bench_voice`（local/live）、`bench_stt`、鼓件评估、
  `tts_ab`、VLM probe；输出逐行流入界面，可取消，产物仍在 `bench_out/`。
- 已知边界：DashScope Live 仅 WAV 回放对照；未缓存的库动作首次播放需联网；单帧抓拍与常驻人脸跟随互斥。
- 自查：`python scripts/check_file_size.py`（app/ 与 app-macos/ ≤200 行）、`cd app-macos && swift test`。

## 内存与残留进程（实测）

24 GiB 机器曾出现 `vm.swapusage used ≈ 48 GiB`：原因是 Console 反复重启留下 **孤儿 bridge**。
`ps` 的 RSS 只有百来 MB，但 `footprint` 实测单个 15–29 GB（unified memory 不进 RSS），
两台孤儿加 3 GB 的 `mlx_lm.server` 就能把整机压进 swap。

```sh
sysctl vm.swapusage; ps -Ao pid,ppid,command | grep app.bridge | grep -v grep
footprint <pid> | grep phys_footprint   # 真实占用，别看 RSS
python scripts/reclaim.py  # 只列出候选遗留进程与内存占用
```

避免复发：一次只跑一套（`main.py` 与 Console 都要 TTS + UAC 设备）；`app/bridge.py` 现带
parent watchdog，父进程退出后 bridge 自行收摊。Console 启动默认不清理其他进程。

需要清理时，先用 `python scripts/reclaim.py` 核对候选 PID；确认是遗留进程后再加 `--kill`。
手动启动 bridge 的 `--reclaim` 也会清理，但必须先取得互动会话锁。swap 由内核逐步回收。
