# Mac mini (16GB) 部署适配

目标机：M4 Mac mini 16GB，无内置麦/摄像头，外接 Reachy Mini + USB 相机/麦克风。
开发机：M5 Pro 24GB。视觉 CPU 运行；本机实测见文末「实测与未测」，验收预算见「自检」。

## 1. 同步

```bash
# 从开发机同步代码（排除协作状态/产物/缓存）
rsync -av --delete \
  --exclude '.deltabox/' --exclude 'bench_out/' --exclude '__pycache__/' \
  --exclude '*.pyc' --exclude '.git/' \
  ~/Documents/ChatGPT/Reachy/ macmini:~/Reachy/

# 同步运行时依赖（一次性，体积大）
rsync -av ~/reachy-mini-cli/   macmini:~/reachy-mini-cli/     # SDK + 常驻 daemon
rsync -av ~/mlx-audio-venv/    macmini:~/mlx-audio-venv/      # Qwen3-TTS 推理 venv
rsync -av ~/mlx-venv/          macmini:~/mlx-venv/            # mlx_lm.server（可选，看 LLM 部署方式）
rsync -av ~/reachy-mini-cli/models/ macmini:~/reachy-mini-cli/models/
```

模型与 venv 路径若不同，用 `.env` 覆盖（见下），**勿再改代码里的硬编码**。

## 2. 初始化

```bash
# 进入 Reachy 运行时 venv（Python 3.12）
source ~/reachy-mini-cli/.venv/bin/activate
# 安装 M4 视觉依赖（pyobjc 原生框架，锁定 13.0）
pip install -r requirements.txt

# Silero VAD v6.2.1（仅 ONNX 权重；不安装 silero-vad Python 包）
mkdir -p ~/reachy-mini-cli/models
curl -fL https://raw.githubusercontent.com/snakers4/silero-vad/v6.2.1/src/silero_vad/data/silero_vad.onnx \
  -o ~/reachy-mini-cli/models/silero_vad.onnx
python scripts/selfcheck.py --vad  # 可加 --vad-wav speech.wav 验证语音

# 配置
cp .env.example .env
# 编辑 .env：CAMERA_KEYWORDS 改成外接 USB 相机名、AUDIO_DEVICE_KEYWORD 改成外接声卡名
```

设备名称用 `python scripts/list_devices.py` 查询后填入 `.env`。

## 3. macOS 权限

- 系统设置 > 隐私与安全性 > **相机**：允许运行 main.py 的终端/Python。
- 系统设置 > 隐私与安全性 > **麦克风**：允许（sounddevice 拾音）。
- 首次运行会弹授权框；未授权时视觉自动降级为 no-op，不崩。
- 相机/麦克风被占用或拔除 → 视觉/音频自动降级，重插后需重启进程。

## 4. 启动

```bash
# 先起 LLM 服务（若 LLM 部署在本机 mlx_lm.server）
~/mlx-venv/bin/mlx_lm.server --model mlx-community/Qwen3.5-2B-4bit --port 8080 &

# 再起主程序（串口/设备自适应，读 .env）
~/reachy-mini-cli/.venv/bin/python main.py
```

LLM 若部署在别的机器，把 `.env` 的 `LLM_BASE_URL` 指向该机 IP（去掉本地环回）。

### 默认 STT 与可选搜索

首次使用 `mlx_whisper`，按 [无 torch 安装步骤](docs/ROADMAP.md) 准备运行环境和 q4 权重；
需要回退时在启动命令前设 `STT_ENGINE=whisper`。`VAD_SILENCE_FRAMES` 默认为 `19`。
默认 `LLM_MODE=auto`；通过进程环境提供 `DEEPSEEK_API_KEY`，另设 `TAVILY_API_KEY`（优先）或 `BRAVE_API_KEY` 可启用云端搜索。
没有搜索 Key 或设置 `WEB_SEARCH_ENABLED=0` 时仍可正常对话。不要把 Key 写进文件。

## 5. 防休眠

```bash
# 会话内防休眠（Ctrl-C 退出）
caffeinate -dimsu ~/reachy-mini-cli/.venv/bin/python main.py
# 或长期关闭系统睡眠
sudo pmset -a sleep 0
```

## 6. 自检

```bash
python scripts/selfcheck.py --vision-seconds 5
# 期望：视觉内存增量 < 200MB、检测 3–5 FPS、有人脸时输出 (dx,dy)
python scripts/list_devices.py
```

验收红线：视觉常驻内存增量 < 200MB、CPU 运行（不抢 GPU）、整机总 RSS 在 16GB 预算内、
转头平滑（EMA+限速+死区）、语音打断正常（视觉不影响 30Hz 控制循环）。

## 7. 实测与未测

本机（M5 Pro 24GB）`python scripts/selfcheck.py --vision-seconds 4` 实测（2026-11-19）：
检测 3.6 FPS、CPU 峰值 13.6%、视觉内存增量 39488 KB（≈39MB）、整机总 RSS 10706 MB。
相机命中「Reachy Mini Camera」；无人脸时输出超时，有人脸时输出 (dx,dy)。

未在真机测完 / 未测：
- M4 Mac mini 16GB 上的视觉内存、CPU、FPS：未实测，不要用开发机数字顶替。
- 转头平滑（EMA+限速+死区）、开着视觉时的语音打断：未在真机测完。
- SDK 机械上限相对偏航 65°、机身偏航 160° 是电机行程，不是稳定站立范围；
  注视已封顶 yaw 6° / pitch 4° / 12°/s（motion/gaze.py + config.py），避免把底座带着转。
- 猫跟随：没有人脸时才小幅度跟随「正在动的最大猫」，不识别某一只具体猫（robot/vision.py）。
