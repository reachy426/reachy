# Home 同步歌词

音乐模式下，Home 图形上方显示曲名，下方只显示当前一句歌词。两者默认开启；可在「设置 → 外观 → 音乐文字」分别关闭、选择中英文字体和调整字号。

没有匹配到同步歌词时只显示曲名；暂停或退出音乐模式时两者留空。拖动进度后在下一次播放器轮询重新对齐。歌词不作为转录，也不送入对话模型。

默认先匹配 [LRCLIB](https://lrclib.net/docs)（曲名、歌手、专辑、时长），无同步歌词或接口失败时再请求 [Lyrica](https://github.com/Wilooper/Lyrica)（曲名、歌手），跳过 Lyrica 内部的 LRCLIB。Lyrica 默认地址 `http://127.0.0.1:9999`；可在 Reachy `.env` 用 `REACHY_LYRICA_URL` 指向其他实例，设为空字符串则禁用备用源。离线模式不查询任何歌词源。

本机 Lyrica 建议独立安装稳定版，仅监听回环地址。按上游说明装依赖后，在 Lyrica 目录启动：

```sh
.venv/bin/python -m gunicorn --bind 127.0.0.1:9999 --workers 1 --threads 4 src.app:app
curl -fsS http://127.0.0.1:9999/health
```

播放器需允许 Reachy 读取播放状态（本机 AppleScript 自动化权限或现有 Spotify Web API 配置）。歌词由第三方匹配，不保证与播放器内置版本相同。未配置 Musixmatch；其同步歌词需要自己的开发者授权。
