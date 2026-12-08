> 已作废：不满足商用许可约束，TTS 已改用 Qwen3-TTS。理由与现状见 `docs/ROADMAP.md`。

# ChatTTS 对话式韵律控制接入计划（torch-CPU 影子引擎 → 达标切默认）

## 摘要

在现有 MLX 本地链路旁增加第二个 TTS 引擎 ChatTTS，用 LLM 内联标记（`[uv_break]` / `[lbreak]` / `[laugh]`）实现句内韵律控制；先离线 bench，指标达标后才切默认，且切默认仅限非商业 profile（CC BY-NC 4.0 限制）。架构上复用现有 Qwen3-TTS 的「子进程 worker + JSON-lines 协议 + 16k 分块」范式，`brain/speak.py`、`main.py`、`robot/audio.py` 一行不改。

## 一、技术路径（整条链路）

```
mic 16k ──VAD──▶ STT(faster-whisper) ──▶ LLM(Qwen3-4B, mlx_lm.server)
                                            │ 内联标记对白（prosody 契约）
                                            ▼
                              stream_sentences 按句末标点切句（保留标记）
                                            ▼
                       tts.stream(seg)  ← make_tts() 按 TTS_ENGINE 选引擎
                        ├─ qwen3 (默认, MLX, 现有)
                        └─ chattts (新): ChatTTS→24k→16k→1600 样本块
                                            ▼
                       duplex.write → sounddevice 回调 → 扬声器(16k)
                                            ▼
                       回声去重/字幕 = prosody.strip(seg)（无标记文本）
```

关键实现选择（均已定）：

1. **标记由 LLM 产生**：仅当 `TTS_ENGINE=chattts` 时把标记契约追加进 `SYSTEM_PROMPT`；默认 qwen3 不教标记，避免污染现有 Serena 链路。
2. **ChatTTS 走 `skip_refine_text=True`**：保住我们内联的标记（官方 refine 会重写文本并吃掉标记）。代价：句级 `[oral_x][break_x]` 预设不可用，控制面只剩 3 个 token 级标记 + `InferCodeParams` 的 `temperature/top_P/top_K`。这一点写进文档，不再追求句级参数。
3. **固定音色**：worker 用 `torch.manual_seed(CHATTTS_SEED)`（默认 42）+ `sample_random_speaker()` 得到唯一 spk_emb，三次启动必须一致；不允许随机漂移。
4. **CPU only**：`device="cpu"`，`compile=False`。MPS 排除（官方承认 PyTorch MPS 内存泄漏、M2 Pro 曾 OOM、MPS 比 CPU 更慢），ONNX/ORT 与 MLX 移植本轮不做。
5. **隔离依赖**：新 venv（`CHATTTS_VENV_PY`，默认 `~/.venvs/chattts/bin/python`）+ 独立 `requirements-chattts.txt`（torch/torchaudio/ChatTTS），绝不动 `~/reachy-mini-cli/.venv` 与 `~/mlx-audio-venv`。
6. **失败可回退**：worker 起不来或首条 synth 报错且 `TTS_FALLBACK=1`（默认）→ 大声打日志后返回 Qwen3TTS，机器人保持可用。

## 二、延迟与卡点（预期值，均需 bench 实测替换）

现有可对照基线：Qwen3-TTS-0.6B-8bit 走原生 MLX，已实现句内流式（每块约 0.32s 音频），启动日志已打「首块出声耗时」。

| 环节 | ChatTTS 预估 | 依据 / 为什么 |
|---|---|---|
| worker 冷加载 | 3–10s（仅启动一次） | torch + 40k 小时 base 权重 CPU 反序列化 |
| 首句首块出声 | **1.5–6s**，待测 | 4090 上短句 ~0.5s、RTF≈0.3（官方 FAQ）；M4 CPU 反向推理无 fast attention、`torch.compile` 的收益只在 CUDA 路径，预计比 4090 慢 3–10× |
| 稳态 RTF | **可能 >1（慢于实时）**，待测 | AR 逐 token 串行解码在 CPU 上受限于小 batch GEMM 与 GIL |
| 24k→16k 重采样 + base64/管道 | ~20–60ms/块 | 两次 Python 边界跨越 |
| 播放队列欠载 | RTF>1 时必然出现 | `robot/audio.py` 按 16k 实时消费，`_read_spk` 填零即静音断音 |

卡点排序与原因：

1. **AR GPT 解码速率（决定性）**：ChatTTS 主模型是自回归 GPT，一个音频 token 一次前向；CPU 上没有 FlashAttention/TransformerEngine（官方 README 明说这两条不可用），也没有 `torch.compile` 的 CUDA 图收益。→ 短句可能勉强实时，15 字以上句子大概率欠载。缓解：按逗号再切分（>12 字才切）+ 首块前预填 1 块。
2. **首声叠加**：首声 ≈ LLM 出首句时间 + ChatTTS 首块时间。CPU 下 TTS 段可能反超 LLM 段，成为首声主项（现有链路 TTS 首块已打点，bench 直接对比）。
3. **音质稳定性**：自回归通病，官方 FAQ 承认多说话人/音质抖动、建议「多采样挑好的」；英文标注 experimental，开源权重是 40k 小时 base、无 SFT、训练时刻意加高频噪声+MP3 压缩 → 音色一致性和音质上限都要在盲听门槛里卡。
4. **授权**：代码 AGPLv3+、模型 CC BY-NC 4.0（禁商用）。这是 release 级卡点，不是性能问题；因此默认切换只对非商业 profile 生效。
5. **录音链路不变**：打断保护仍从首个非空 PCM 起算；ChatTTS 首声更慢 ⇒ 用户更容易在 THINKING 期插话，现有 `turn_id` + `_drop` 已覆盖，不动门限。

## 三、实施计划（4 个可独立验证的批次）

### 批次 1：韵律契约与文本净化

- 新增 `brain/prosody.py`（≤200 行）：
  - `TAGS = ("[uv_break]", "[lbreak]", "[laugh]")`
  - `prompt_for(engine)`：engine=="chattts" 时返回标记契约（只准这 3 个标记；每 6 字最多 1 个；不放句首；用于犹豫/停顿/轻笑；仍禁 Markdown）；否则返回空串。
  - `sanitize(text)`（送 TTS）：删除白名单外任何 `[...]`、压缩相邻重复标记、总数上限 `max(1, 字数//6)`，防止模型把方括号念出来。
  - `strip(text)`（字幕/历史/回声）：删除全部标记，返回纯文本。
- `brain/llm.py`：`SYSTEM_PROMPT` 变为 `_BASE_PROMPT + prosody.prompt_for(config.tts_engine)`；`_messages` 落库前与 `_is_echo` 比较前用 `prosody.strip` 清洗（历史里不留标记，否则回声比对与去重会被污染）。
- `brain/speak.py`：`tts.stream(prosody.sanitize(seg))`，`on_segment(prosody.strip(seg))`。`main.py` 不动。

行为变化：字幕与 `_spoken_norm` 永远不含标记；TTS 只收到白名单标记。

### 批次 2：ChatTTS 适配器（影子引擎）

- 新增 `brain/chattts_tts.py`（≤200 行），与 `brain/qwen3_tts.py` 同构：`__main__` 跑 worker，`ChatTTS` 类实现 `async def stream(text) -> AsyncIterator[np.ndarray]`，协议复用 `ready/pcm/cancel/done/error`，`CHUNK_SAMPLES=1600`、`SAMPLE_RATE=16000` 从 `robot/audio.py` 取，`_resample`、`_split_segments` 从 `qwen3_tts` 复用（该模块模块级无模型加载，导入安全）。
- worker 侧：`ChatTTS.Chat().load(source=CHATTTS_MODEL_DIR, device="cpu", compile=False)`；`torch.manual_seed(CHATTTS_SEED)`；`chat.infer(text, skip_refine_text=True, split_text=False, stream=True, params_infer_code=InferCodeParams(spk_emb=..., temperature=CHATTTS_TEMPERATURE(0.3), top_P=CHATTTS_TOP_P(0.7), top_K=CHATTTS_TOP_K(20)))`；逐块 24k→16k，`cancelled` 集合中断；异常转 `error`+`done`。
- `brain/tts.py`：`make_tts()` 读 `config.tts_engine`；`chattts` 分支构造失败时按 `config.tts_fallback` 回退 Qwen3TTS 并打警告。启动日志打印生效引擎与（chattts 时）CC BY-NC 提示。
- `config.py` 新增：`tts_engine`（默认 `qwen3`）、`tts_fallback`（默认 true）、`chattts_model_dir`、`chattts_venv_py`、`chattts_seed`、`chattts_temperature`、`chattts_top_p`、`chattts_top_k`。

### 批次 3：离线 TTS bench（无麦克风、无硬件）

- 新增 `scripts/bench_tts.py`（≤200 行）：内置 20 句语料（中文 10 + 英文 10，覆盖短句/长解释/带标记句），`--tts-engine {qwen3,chattts}`、`--repeat 3`、`--out-dir bench_out`。
- 记录每条：`t_first_chunk`、`t_total`、`audio_seconds`、`RTF=t_total/audio_seconds`、`real_underrun`（用假时钟按 16k 消费累加，统计填零次数）、`spk_hash`（三次输出前 0.5s 指纹，验证音色一致）、是否出现「朗读方括号」（文本标记泄漏）。
- 产出：`bench_out/tts-<engine>-<ts>.json`（逐条）+ `bench_out/ab/<随机名>.wav` 与 `mapping.json`（供匿名盲听，中文 10 条 × 2 引擎逐一配对）。
- 命令：`~/reachy-mini-cli/.venv/bin/python scripts/bench_tts.py --tts-engine qwen3`（chattts 用 `CHATTTS_VENV_PY` 起 worker，主进程只做编排）。

### 批次 4：决策、默认值与文档

- 门槛（全部满足才切换默认）：
  - 延迟：首块出声 P50 ≤ **2.0s**、P95 ≤ **3.0s**（同机同句集）。
  - 连续性：单句 ≤12 字时实时回放欠载 0 次；长句 ≤3 次。
  - 韵律：20 条盲听 ChatTTS 胜 ≥12 条；标记被念出 0 次；同 seed 三次 `spk_hash` 一致。
  - 回归：`python -m unittest discover -s tests -v` 全绿（现有 19 条 + 新增）、ruff F401/F841 干净、改动文件 ≤200 行。
- 切换落地（非商业 profile）：`.env` 写 `TTS_ENGINE=chattts` 并更新 `.env.example` 注释；仓库默认值**保持 `qwen3`**。
- 商用 profile：`TTS_ENGINE` 必须 `qwen3`；`DEPLOY_MAC_MINI.md` 增加「ChatTTS 仅非商业（模型 CC BY-NC 4.0、代码 AGPLv3+），商用构建禁用」小节，`scripts/bench_tts.py --tts-engine chattts` 顶部打印该警告。
- 未达标：保留开关与 bench 数据，默认不变，结论写进 `DEPLOY_MAC_MINI.md` 的「实测与未测」。

## 四、测试与验证场景（全部离线、不加载模型、不触网）

- `tests/test_prosody.py`：白名单外标记被删；重复标记被压缩；标记计数超限被截；`strip` 后字幕无方括号；`prompt_for("qwen3")==""`、`prompt_for("chattts")` 含三个标记；标记不破坏 `_SENT_END` 切句（`"好[uv_break]。下一句"` 切出两段）。
- `tests/test_tts_engine.py`：默认返回 Qwen3TTS；`tts_engine="chattts"` 返回 ChatTTS 适配器；构造抛异常且 `tts_fallback=true` 时回退 Qwen3TTS 并打警告；`tts_fallback=false` 时异常上抛。
- `tests/test_chattts_adapter.py`：假 worker（继承现有 test_sim 的假设备思路，`mock.patch("subprocess.Popen")`）验证：ready 握手、pcm 分块长度恒为 1600、24k→16k 连续（无重复/丢样）、`cancel` 后旧 turn 的 pcm 不再 yield、worker 断开时 `stream` 干净结束不抛、错误行转成日志且不打断主循环。
- 现有 `tests/test_tts_voice.py` 保持不变仍绿（默认引擎未改）。
- 手工验收（有硬件后）：实机一句 `"嗯[uv_break]，我想想[laugh]"` 听停顿与笑声自然、打断后无旧音回流；否则标记为未验收。

## 五、假设与默认（已锁定）

- 走 torch-CPU 单一路径；MPS / ONNX / MLX 移植 / ChatTTS.cpp 不在本轮。
- 标记只由 LLM 内联产生，不做规则打标，不用句级 `[oral_x]`。
- 首块门槛取 ≤2.0s（用户选定）；引擎策略取「达标即切默认」，但受授权约束：**默认切换仅限非商业 profile，仓库默认值与商用构建保持 qwen3**。
- ChatTTS 版本按其 PyPI 最新稳定版锁定在 `requirements-chattts.txt`；模型目录由 `CHATTTS_MODEL_DIR` 指向，缺文件时 worker 报干净错误并触发回退。
- 不改 `brain/speak.py` 之外的播放/打断逻辑，不改 `robot/audio.py` 参数，不做 LLM 微调。
