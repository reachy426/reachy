# 千问 Live 实验后端与录音对比

ReachyConsole → 设置 → 声线与 TTS：把语音后端设为 `qwen_live`，填百炼工作空间 ID、选同地域，在「密钥」保存 `DASHSCOPE_API_KEY`，保存设置、重启后端，再手动点「互动」。CLI 共用非密钥设置；Key 只从环境变量读取，不写 `.env`。依赖安装到控制台使用的 Python：`uv pip install --python "$HOME/reachy-mini-cli/.venv/bin/python" -r requirements-live.txt`。

| 非密钥环境变量 | 默认 / 可选 |
| --- | --- |
| `REACHY_VOICE_BACKEND` | `local`（Serena）或 `qwen_live` |
| `QWEN_LIVE_REGION` | `cn-beijing` 或 `ap-southeast-1` |
| `QWEN_LIVE_WORKSPACE_ID` | Live 必填，只填百炼工作空间 ID |
| `QWEN_LIVE_VOICE` | `yunshu`（云舒）、`xiaoman`、`wanfeng`、`qingyou`、`poxiao`、`maiya`、`wulong`、`xuesong` |
| `QWEN_LIVE_INSTRUCTIONS` | 留空沿用小瑞提示词；可写单行替代提示词 |
| `QWEN_LIVE_MAX_SESSION_MINUTES` | `15`，可设 `1–60`；到时断开，不重连 |

Live 持续上传互动中的麦克风音频（含静音），不上传相机。静音和空闲也计费；用完点停止。此模式不使用本地声线 FX、TTS 试听、记忆或工具。插话停播以服务端用户字幕为信号，软件只做文字回声过滤，未做声学回声消除。断网回本地需手动切 `local`。

## 录音回放：比较本地 Serena 与千问 Live

探针不打开麦克风、相机或机器人。默认本地；需要运行中的 MLX 服务，以及本地 Whisper 和 Qwen3-TTS 模型。

```sh
PY="$HOME/reachy-mini-cli/.venv/bin/python"
"$PY" scripts/bench_voice.py --audio bench_out/sample.wav --tail-sample 32000
```

输入为 16 kHz 单声道 PCM16 WAV。`--tail-sample` 标出用户话尾，例如录音第 2 秒为 `32000`；省略则以文件末尾为基准。两种模式请用同一个样本、同一个标记。回复保存在 `bench_out/`，首声指软件播放器消耗首个非静音块，不是扬声器实测。负值表示回复早于标注话尾。

云端冒烟：先在终端安全设置 `DASHSCOPE_API_KEY`，`WORKSPACE_ID` 填同地域工作空间 ID，`REGION` 填 `cn-beijing` 或 `ap-southeast-1`。只用自录或获准的非敏感样本。每次运行只建立一个连接，不重试。

```sh
"$PY" scripts/bench_voice.py --mode live --host "$WORKSPACE_ID.$REGION.maas.aliyuncs.com" \
  --audio bench_out/sample.wav --tail-sample 32000
```

需在同一报告目录保留两份结果时，使用默认的 `local_probe.json` 和 `live_probe.json`；重复同一模式会覆盖，可用 `--out-dir` 区分试次。云端冒烟成功需收到双向字幕及非静音回复。单次录音结果不能代表 P50/P95、自然度、回声或插话表现。
