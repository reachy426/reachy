# 录音回放：比较本地 Serena 与千问 Live

探针不打开麦克风、相机或机器人。默认本地；需要运行中的 MLX 服务，以及本地 Whisper 和 Qwen3-TTS 模型。

```sh
PY="$HOME/reachy-mini-cli/.venv/bin/python"
"$PY" scripts/bench_voice.py --audio bench_out/sample.wav --tail-sample 32000
```

输入为 16 kHz 单声道 PCM16 WAV。`--tail-sample` 标出用户话尾，例如录音第 2 秒为 `32000`；省略则以文件末尾为基准。两种模式请用同一个样本、同一个标记。回复保存在 `bench_out/`，首声指软件播放器消耗首个非静音块，不是扬声器实测。负值表示回复早于标注话尾。

云端冒烟：装可选依赖，先在终端安全设置 `DASHSCOPE_API_KEY`，只用自录或获准的非敏感样本。每次运行只建立一个连接，不重试。静音也计费。

```sh
"$PY" -m pip install -r requirements-live.txt
"$PY" scripts/bench_voice.py --mode live --audio bench_out/sample.wav --tail-sample 32000
```

需在同一报告目录保留两份结果时，使用默认的 `local_probe.json` 和 `live_probe.json`；重复同一模式会覆盖，可用 `--out-dir` 区分试次。云端冒烟成功需收到双向字幕及非静音回复。单次录音结果不能代表 P50/P95、自然度、回声或插话表现。
