# 小瑞的下一步：先测真机，再试实时语音 {#reachy-voice}

**保留 Serena 离线模式，另做云端语音试验。** 先测首声、打断和回声，再决定默认用哪条链路。

- 本地链路已有语音、视觉和动作，19 项单测通过，目标机整链路待验收。[](source:fsm)
- Live 有机会改善语气和接话节奏，但不是本地文本模型的直接替换。[](source:live)
- 扬声器回声要在音频层处理；云端双工不能代替回声消除。[](source:audio)

@meta locale=zh-CN
@answer scope="Reachy e400257 · 代码与文档核对 · 未跑云端或真机对话"
@source fsm title="本地对话和保护状态" path=main.py lines=75:142
@source audio title="麦克风与扬声器回调" path=robot/audio.py lines=55:88
@source brain title="本地文本对话和流式切句" path=brain/llm.py lines=20:132
@source settings title="当前代码默认配置" path=config.py lines=67:102
@source stream title="TTS 测量范围和限制" path=scripts/bench_streaming.py lines=1:12
@source live title="千问 Live 模型与计费" url=https://platform.qianwenai.com/docs/models/qwen-audio-3-1-live
@source wire title="千问 Live WebSocket 接入" url=https://platform.qianwenai.com/docs/api-reference/qwen-audio-live/websocket-access
@source session title="Live 前台模型、双工配置与音色列表" url=https://platform.qianwenai.com/docs/api-reference/qwen-audio-live/client-events
@source guide title="Live 会话与 Client 工具委派" url=https://platform.qianwenai.com/docs/developer-guides/speech/qwen-audio-live

## 已经能做什么？ {#status}

@workflow id=local-flow title="当前本地语音链路"
| role frontend | 音频设备 |
| role backend | 本地处理 |
| mic | 麦克风 | frontend | source:audio |
| stt | 端点检测与转写 | backend | source:fsm |
| llm | 逐句生成回复 | backend | source:brain |
| tts | Serena 流式合成 | backend |
| speaker | 扬声器 | frontend | source:audio |
| mic > stt | |
| stt > llm | |
| llm > tts | |
| tts > speaker | |

已有中英对话、本机时钟、头部和天线动作、视觉注视、节拍舞蹈。代码默认 Qwen3-4B；示例配置与部署文档仍写 2B。目标机实际运行版本待核。[](source:settings)

保护从首个非空音块开始。打断要求连续 12 帧，约 360 毫秒。700 毫秒缓冲从合成管线返回起算，不是从喇叭播完起算。文本去重也不是声学回声消除。[](source:fsm) [](source:audio)

## Live 怎么接？ {#live-mode}

| 模式 | 取舍 |
| --- | --- |
| 本地 Serena | 音色不变、断网可用；仍需依次转写、生成文字、合成。 |
| 云端 Live | 直接收发音频；语调和节奏值得实测。需联网并上传麦克风音频。Serena 不在文档音色清单。[](source:session) |

先跑官方录音示例。`qwen-audio-3.1-live` 是服务入口。用 `session.update` 选择 `qwen-audio-4.0-realtime-preview` 前台和 `duplex`，等 `session.updated` 确认。[](source:wire) [](source:session)

WebSocket 支路复用音频设备和动作层。上行 16 kHz 单声道 PCM16；下行 24 kHz PCM16，连续重采样到 16 kHz 再播。云端断线时清空旧音频，下一轮切回本地。[](source:wire)

先测闲聊。后续用 Client 模式接本机时钟和白名单舞蹈指令；不让模型直接驱动舵机。[](source:guide)

Live 按每秒 ¥0.003330 计费，连接一小时约 ¥11.99（乘以 3600）。静音也收费，最少计 3 秒；后台模型另计。只在显式开启会话时连云。[](source:live)

## 怎么更自然、更快？ {#quality}

先回应具体内容，再给简短答案。闲聊一两句，解释可以展开；必要时才追问。打断后只保留用户听到的部分；动作跟随实际听说状态。

分别记录话尾、确认结束、转写完成、首词、首个可播短句、首块 PCM、扬声器起声。现有基准只覆盖 TTS；本地端点已等约 390 毫秒静音。[](source:stream) [](source:fsm)

若端点最慢，小步缩短静音判定并查吞尾。若转写最慢，试流式转写；若切句最慢，先给短而完整的首句。若打断不灵，先用扬声器输出做回声消除参考，再降门限。

## 真机怎么验收？ {#checks}

- [ ] 核对 M4 实际加载模型、设备和内存。
- [ ] 本地与 Live 各跑同一组中英短问、停顿、长解释和插话。
- [ ] 独立录音测尾音到实际首声、插话到停声，记录中位数和第 95 百分位。
- [ ] 记录误打断、漏打断、吞尾和音色偏好；断网验证本地回退。
