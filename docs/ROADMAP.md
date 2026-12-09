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
- **DashScope Live**：不替换默认链路；可在控制台显式启用为实验语音后端，配置与录音对照见 [VOICE_BENCH.md](../VOICE_BENCH.md)。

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

## 视觉双轨（Phase 6）

日常离线用本地 `Qwen2.5-VL-3B-Instruct-4bit`（`mlx_vlm.server`，8081 端口）就够玩：一张图约 1 秒、零外网、16GB 里常驻约 2.5GB。
需要更高精度识别小物体、读英文小字，或绕开 3B 模型的安全假拒答时，把 `.env` 里这四项切回云端即可，**零代码改动**：

```
VLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
VLM_MODEL=qwen-vl-plus
VLM_API_KEY=sk-...
VLM_ENABLED=1
```

云端 `qwen-vl-plus` 约 1 元看 800 次。`VLM_MODEL` 留空时会自动从 `/v1/models` 取已加载模型并缓存；仅连接失败或 404/400 才重新探测。
本地文本兜底也可复用同一进程：`LOCAL_LLM_BASE_URL=http://127.0.0.1:8081/v1` + `LOCAL_LLM_MODEL=`（留空自动探测），16GB 专机无需同时常驻 8080 与 8081。

## Phase 7：生命感与主动存在感

- **音乐律动**（`motion/groove.py`，`MUSIC_GROOVE_ENABLED=1`）：纯 numpy 能量包络 + onset + 中位间隔估 BPM。仅 IDLE/LISTENING、无人声、连续稳定 ~2.5s 才淡入；人声/对话/音乐停立刻让位。叠加在 50Hz mixer，最终仍走 `HeadLimiter`（6°/4°/12°/s）。
- **克制主动欢迎**（`brain/proactive.py`，`PROACTIVE_GREET_ENABLED=1`）：离开 `PROACTIVE_AWAY_SEC`（默认 600s）→ 人脸重新稳定 1s → 空闲态 → 距上次 ≥ `PROACTIVE_COOLDOWN_SEC`（默认 1800s）才触发一次 `perk`/`nod`；`PROACTIVE_SPEAK=1` 时补一句「回来啦」。日志 `[PROACTIVE] 触发欢迎`。
- **听歌模式**（Tool `set_music_mode`，或竖掌 `stop` 退出）：开启后 VAD/STT 照常，但歌词片段只打印 `[MUSIC] 忽略歌词片段：…`、不进 LLM、不打断律动；命中「小瑞/大瑞/瑞/停/别动/退出/别唱」才退出并处理该句；`MUSIC_IDLE_EXIT_SEC`（默认 20s）按**音频能量**判定：RMS ≥ `MUSIC_SOUND_FLOOR`（默认 0.006）即续期，间奏/人声段没锁住拍子也不退出，持续安静满时长才退出；其间冻结打盹计时。
- **音频前端**：`motion/audio_dsp.py` 汉宁窗 + 1024 点 rfft → 低频 60–150Hz 半波整流频谱通量 → 快攻 0.65 / 慢放 0.12 包络；15s 滑动 AGC 给相对张力（脱离绝对音量阈值），`SILENT_FLOOR=0.004` 判真静音，每帧 `seq` 去重。`Groove` 用 8s 归一化自相关估 BPM（65–160，冷启动 4s 内 conf=0，抛物线插值 + 半拍纠正），`conf≥0.4` 锁拍走真实 BPM，低置信用 95 BPM 基底，低频瞬态直接叠加点头/天线。
- **音乐态幅度**：常规 pitch 18° / roll 15° / yaw 15° / 40°/s，4/4 重拍脉冲可短时到物理上限 20°；保留 `|head_yaw-body_yaw| ≤ 60°` 颈部保护与非音乐态/打盹原限幅。
- **军鼓瞬态**：`AudioDsp` 新增 `snare`（2–6kHz 高频通量快包络 / 慢基线比值，压制持续人声与铺底），帧级极轻量；命中阈值且冷却结束（`MUSIC_SNARE_ACCENT_ENABLED`、`MUSIC_SNARE_COOLDOWN_SEC` 默认 1.8s）时与 4/4 重拍共用一次大动作与冷却，冷却期内 2/4 拍军鼓只走常规律动；ambient/让位态不触发，仍受 13°/9°/26°/s 与 60° 颈部约束。
- **4/4 重拍门控**：按有效 BPM 维护拍号，只在预设 `accent_bar_beats`（默认小节第 1/3 拍）且低频/张力达标时叠加一次 `accent_gain` 大幅度动作；触发后冷却 ≥1.8s 且至少跨 4 拍，冷却期瞬态压到 0.2× 只留基底正弦，绝不每拍连发；15s AGC 张力按 `ENERGY_VERSE=0.4 → ENERGY_CHORUS=1.0` 映射整体动幅。
- **预设细节**：新增 `pitch_offset/roll_offset/head_lag/antenna_phase/accent_cooldown_sec/accent_beats/accent_min_energy` 与 `ANTENNA_GRAVITY_OFFSET_DEG=10°`；funk 反相天线+每 4 拍轻脉冲、edm 仅高张力（≥0.8）重拍、rock −3° 微仰角+每 8 拍、hiphop +3° 歪头+慢半拍、indie 中频柔和低瞬态、ambient 禁用瞬态；新增 jazz（摇摆 8 拍）、house（四四拍推进）、rnb（慢摇微歪头）、latin（胯摆反相天线）、synthwave（慢半拍镲片）、folk（原声轻晃）。分类关键词同步补齐 bossa/swing、deep house/nu disco、neo soul、reggaeton/afrobeats、retrowave/synth pop、acoustic/singer-songwriter 等。
- **律动表现**：音乐态头部幅度放宽到 pitch 9° / roll 7°，角速度上限 28°/s（非音乐态仍 6°/4°/12°/s）；每 2.5s 打印 `[GROOVE] 锁拍 ~N BPM (conf=…, agc=…)` 或 `[GROOVE] 瞬态/保底 (conf=…, agc=…)`。静音 >1.5s 只淡出回呼吸（保留听歌模式），复声立即恢复，满 `MUSIC_IDLE_EXIT_SEC` 才退出。`motion_loop` 落后超过 3 帧直接对齐当前时刻，不追帧。
- **律动收紧**：有效 BPM 限定 65–160，并要求相邻节拍间隔变异系数 ≤0.30（对输入 RMS 做一阶低通聚焦鼓点低频，兼容带人声/混响的外放），65–160 之外的人声顿挫（实测 175–233 BPM）与非稳定脉冲不再误触；听歌模式未锁出 BPM 时用 ~95 BPM 低幅保底轻晃；VAD 正在收音或打盹态（非听歌模式）时不更新律动。
- **TTS 口音稳定**：混说文本 `TTS_MIXED_LANGUAGE` 默认 `Chinese`（不再 `Auto` 漂移）；无标签的 2–4 字短句在送 0.6B 模型前先合并到下一句。
- **对话可读性**：终端 `[REPLY]` 打印完整回复；每次对话同时写 JSONL（`~/.reachy-mini/dialogue.jsonl`）与 Markdown 镜像 `logs/dialogue.md`（`DIALOGUE_MD` 可改）。

## 音乐律动 v2：元数据 + 曲风预设

- **后台元数据**（`music/metadata.py`）：daemon 线程 `PlaybackWorker` 每 3s 投影 `Playback` 快照，主线程只读 `snapshot()`，网络/osascript 不进 50Hz 循环。双源 `FailoverSource`：Spotify Web API（`SPOTIFY_CLIENT_ID`，纯 stdlib PKCE，token 0600 原子写，`python -m music.spotify` 一次性登录）失败退避 60s 期间自动走 AppleScript（Spotify/Apple Music，零配置）。
- **流派补全**：Spotify 偶发不返回 `artist.genres`（如 AC/DC）。后台 `PlaybackWorker` 用 `music/genre_lookup.py` 查 MusicBrainz（合规 User-Agent、3s 超时、≥1.1s 限流、按 artist|track 缓存，空结果也缓存），合并后再交 `classify_genres`，每曲只打一次 `[GENRE] 曲目=… 歌手=… genres=[…] -> 预设=… (src=spotify|lookup|dsp)`。分类器把 `hard rock / classic rock / heavy metal / punk rock` 等显式摇滚标签优先映射到 rock，歧义时按命中词更长者裁决，不再轻易落 indie。
- **曲风预设**（`music/presets.py`、`music/classifier.py`）：funk/edm/rock/hiphop/indie/ambient/jazz/house/rnb/latin/synthwave/folk 十二套基质（sway、offset、三频增益、body_yaw、头部滞后、天线）；分类先按艺人 genres 最长词匹配，无标签/403/分差 <0.2 时等 ≥4s 真实音频（最长 8s）按 BPM+低频占比兜底。
- **导演**（`music/director.py`）：主线程唯一决策。曲目 ID（缺 ID 用 `name|artist|album`）变化 → 1.2s 换歌上挑脉冲并解锁；每曲只锁一次预设；`is_playing` 映射听歌模式（True→进入并屏蔽歌词插嘴，False→0.8s 淡出并退出）；`snapshot() is None` 视为未知、不伪造暂停；用户口语/竖掌 stop 优先，直到新曲或再次手动开启。
- **动作与安全**：音乐态 pitch/roll ±20°、yaw 15°、角速度 45°/s，叠加 `|head_yaw - body_yaw| ≤ 60°` 线束保护；非音乐态仍 6°/4°/12°/s、打盹 12°。
- **载荷扩展**：`GET /me/player` 提供 `kind`（track/episode/ad）、`volume`、`progress_ms`、`duration_ms`、`device_type`；AppleScript 同步读 `sound volume`（失败 None）。播客→静音陪伴（不打断、不律动），广告→暂停律动，结束自动恢复；曲目按进度做前奏 0.45→1.0、尾奏 1.0→0.5 的 `arc_gain`。音量三档：≤25 深夜 ×0.35 且禁 body_yaw、点头 ≤7°；26–65 ×0.75–1.0；66–100 ×1.0–1.2；未知 ×0.85，最终仍走 20°/45°/s 与 60° 颈部保护。状态行补 `vol=70%×1.04` 与 `type=episode`。
- **诊断与兜底**：启动打印 `[META] 元数据轮询已启动 source=…`；AppleScript 非 0 退出/解析失败首次打印 `[META] AppleScript 失败：…`（同类只打一次）；首次拿到播放中曲目或切歌打印 `[META] 检测到播放：名 - 歌手 (playing/paused)`。曲目脚本按字段独立 `try`，artist/album 缺失用 `""` 兜底；`stopped` 视为暂停。
- **AppleScript 健壮性**：脚本用非保留变量名（`state_text` 等）并逐字段 try，`osacompile` 真机语法校验进 CI；`SPOTIFY_CLIENT_ID` 已配但缺 token/刷新失败时首次提示 `[META] Spotify Web API 未授权（请先运行 python -m music.spotify），已降级 AppleScript`。自相关所有下标经 `_at()` 钳位，任意缓冲长度不越界。
- **无元数据兜底**：`snapshot() is None` 且麦克风 `conf ≥ 0.30` 稳定锁拍 ≥3s → 自动进入音乐态（pitch/roll 20°、45°/s）并冻结打盹；静音 >1.5s 淡出恢复。状态行始终显示最近一次有效 `est BPM`（冷启动才回退 95）；`[GROOVE] 锁拍` 仅在状态切换或 BPM 变化 ≥5 且间隔 ≥2.5s 时打印。
- **顺滑轮询**：`PlaybackWorker` 按 `is_playing` 动态间隔——暂停/停止退避到 `METADATA_PAUSED_POLL_SEC`（默认 8s），检测到播放或 `request_refresh()`（搜歌/切歌/调音量后）立即回到 `METADATA_POLL_SEC`（3s）；Web API 超时/SSL 异常按 15s 短退避并降级 AppleScript，不打断交互。
- **开口降音已移除**：实测反复压低/静音，已删除 ducking 链路；改为听歌模式内直接执行切歌/暂停/继续/音量的本地词汇库（见下）。
- **听歌控制词汇库**（本地直执，不等 LLM）：`下一首/下一曲/换一首/切歌/跳过`、`上一首/前一首/回上一首`、`暂停/停一下/安静一下`、`继续/接着放/恢复播放`、`大点声/小声点`（±20%）、`音量N`、`停止音乐/别放了/关掉音乐`（退出并暂停）、`退出听歌/别动了`（仅退出）；其余判为歌词丢弃，问句/唤醒词退出后交 LLM。
- **播放控制工具**：`next_track`、`previous_track`、`pause_playback`、`resume_playback`、`set_volume` 与 `play_spotify_track` 并列；Web API 优先（401 刷新、404 选设备重试一次，`user-modify-playback-state` scope），无 token/设备时 AppleScript 兜底并如实报错，不编造成功。
- **语音点播**：Tool `play_spotify_track(query, artist?)` 走 Web API `/search`（track limit 1，带 artist 优先精确匹配，搜不到退回宽搜）→ `PUT /me/player/play`；404 无活跃设备时读 `/me/player/devices` 选设备重试一次；401 复用 token 刷新重试；结果字符串交给 LLM 播报（不编造播放）。无 `SPOTIFY_CLIENT_ID`/token 时用 AppleScript 打开 `spotify:search:` 并明确提示需授权，绝不假成功。工具在 `asyncio.to_thread` 执行，不阻塞 50Hz 循环；播放后由 3s 元数据轮询联动进入听歌模式。需重新授权以获取 `user-modify-playback-state`。
- **手势诊断**：`robot/eyes.py` 启动打印 `[GESTURE] 手势检测已启用/未启用（VISION_GESTURES_ENABLED=0）`；相机不可用时 main 打印 `[GESTURE] 相机不可用，手势链路未生效`；每次真实触发打 `[GESTURE] 触发 stop/wave/thumbs_up`。
- **换风格口令**：听歌模式下「换一个动作 / 换个风格 / 换个跳法」不当歌词丢弃，直接按 funk→edm→rock→hiphop→indie→ambient→jazz→house→rnb→latin→synthwave→folk 轮切并锁定当前曲目，打印 `[MUSIC] 手动切换曲风 → <preset>`。
- **无损抓音（macOS 14.2+）**：`tools/audio_tap.swift` 用 `AudioHardwareCreateProcessTap` + 私有聚合设备抓 Spotify/Music 进程音频（不改系统音量），stdout 输出原生 float32 PCM，Python `music/tap.py` 按 stderr 报告的采样率/声道下混+重采样到 16kHz 480 帧；进程重启 3s 退避重连；`MUSIC_AUDIO_SOURCE=auto|tap|blackhole|mic`，失败自动降级 mic 并打印原因。Tap/BlackHole 激活时语音麦克风不再喂 DSP，低频桶切 60–150Hz、锁拍门槛 0.4。
- **静态 BPM 先验**：`music/bpm_lookup.py` 在后台 worker 切歌时用 stdlib urllib 查 Deezer（search→track.bpm，3s 超时，按曲签名缓存，失败/0 静默 None）；`Groove` 把先验 ×2/÷2 折叠进 65–160 并锁定基底正弦，低频通量只做相位微调（PLL）与瞬态冲击，切歌清除先验；状态行显示 `BPM=118(lock)`。
- **延迟补偿**：`MUSIC_AUDIO_DELAY_MS>0` 时用环形队列延后 `Features` 再送 Groove（AirPlay/HomePod 约 1.8–2.0s），0 时零开销直通。
- **采音**：`MUSIC_AUDIO_DEVICE`（如 BlackHole）44.1/48kHz 独立采音只供 DSP，不占语音麦克风；走麦克风时低频桶 80–350Hz、锁拍门槛 0.25。状态行每 2.5s 恒显 `曲风/曲目/est BPM/conf/agc/rms`。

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

## Phase 8：GUI 控制台（SwiftUI + 本地 bridge）

- **架构**：Swift 只做界面；`app/` bridge（FastAPI + WebSocket，同一运行时 venv）持有连接、会话、设置与实验。
  `main.py` 与 bridge 共用 `app/session.py`（`RobotSession`），CLI 行为不变（529 项既有测试全绿）。
- **连接链**：`daemon_probe → daemon_start(start-reachy-lite.fish) → daemon_ready → sdk_connect →
  motors_enabled → neutral_pose → connected`，失败给结构化错误与日志尾部。
- **设置面**：`app/catalog_settings.py` 声明覆盖全部 `config.Settings` 字段（测试断言无遗漏），
  每条带重启语义：`hot` / `tts` / `stt` / `llm` / `vlm` / `session` / `process`；写 `.env` 保留注释与未知行。
- **SwiftUI 焦点验收**：主舞台和每个设置面板均不得出现系统默认焦点圈，不论是常见的蓝色、其他强调色、方形或圆形。用鼠标点击及 Tab／方向键逐项检查；保留键盘焦点、导航和输入，不移除系统辅助功能。
- **快捷键**：设置中的「快捷键」列出当前与默认组合，支持录入、冲突提示和恢复默认。主舞台右上角只保留设置按钮；置顶从「窗口」菜单或快捷键切换，默认 `⌥⌘T`，只作用于当前窗口。
- **密钥**：只走 macOS 钥匙串 + 子进程环境变量，日志统一脱敏。
- **库目录**：表情、舞蹈（含 `cached` 徽标）、5 套声线 FX + 参数滑杆、12 套曲风、WALL·E 拟声、4 种鼓件引擎。
- **实验**：selfcheck（视觉/VAD/满栈）、`bench_voice`、`bench_stt`、`eval_drums`、`tts_ab`、`vlm_probe` 子进程化，
  逐行流入界面、可取消；离线模式拦截外部请求类实验。
- **验收**：`scripts/gui_smoke.py`（无硬件端到端）+ `app-macos` 11 项 Swift 测试 + 协议样例由 pytest 生成。
