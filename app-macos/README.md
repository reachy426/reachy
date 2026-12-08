# Reachy 控制台（macOS · SwiftUI）

本仓库全部能力的单窗口控制台：打开即确保 daemon 在线并连上 USB 直连的 Reachy Mini Lite，
然后在一个界面里玩声线、对话脑、动作/舞蹈库、音乐的律动、视觉与实验。
机器人逻辑全在 Python（`app/` bridge），Swift 只做界面。

## 快速开始

```bash
# 1. 无硬件体验：打开右上角设置 → 设备概览 → 播放本机演示，可选「显示我的转录」
cd app-macos && swift run --build-system native ReachyConsole --demo
# 演示只在 Mac 播放内置中英样本，不启动 Python、不联网、不使用麦克风。
# 要联调动作库和设置，正常启动后在「设置」勾选「演示替身」并重启后端。

# 2. 打包成本机 App（ad-hoc 签名；仅首次或更新代码后需要）
cd app-macos && REACHY_CONSOLE_OUT=/Applications sh Scripts/bundle.sh

# 固定启动方式（任意目录可运行）：
open /Applications/ReachyConsole.app
# 想改用无硬件演示，先 ⌘Q 退出当前实例，再运行：
open /Applications/ReachyConsole.app --args --demo

# 3. 后端契约冒烟（CI 用，无需硬件）
python scripts/gui_smoke.py
```

开发启动和打包统一使用 SwiftPM 的 `native` 后端，避免 [Swift Build 的 SDK 版本记录问题](https://github.com/swiftlang/swift-build/issues/1887)让 macOS 回退到会绘制默认焦点圈的旧版控件。

App 启动后端：`<python> -u -m app.bridge --handshake <tmp>/handshake.json --watch-stdin`，
cwd 为仓库根目录。默认解释器 `~/reachy-mini-cli/.venv/bin/python`，可在「设置」里改成任何
装了 `reachy_mini` 与 `sounddevice` 的解释器；勾选「演示替身」则用 `--fake-mini`。

## 架构

```
ReachyConsole.app (SwiftUI)
   │ HTTP 命令 + WS 事件流（127.0.0.1，随机端口，Bearer 令牌，0600 握手文件）
   ▼
app.bridge (FastAPI/uvicorn，跑在运行时 venv)
   ├─ daemon_supervisor → 复用 127.0.0.1:8000；未运行时以同一 Python 启动 Lite（--no-media）
   ├─ session.RobotSession → 现有 brain/ motion/ music/ robot/ 全部能力
   ├─ catalog → 全部 Settings 字段 + 表情/舞蹈/声线/曲风/鼓件目录
   ├─ labs → selfcheck / bench_voice / bench_stt / eval_drums / vlm_probe 子进程
   └─ events → 1Hz 遥测 + 日志 + 转写 + 动作/音乐/实验事件（seq 单调，可补洞）
```

- **退出即停止**：⌘Q 会停会话 → 平滑归位 → 关闭本次 App 拉起的 daemon；关窗口只是收起来。App 意外退出时 bridge 同样收尾。使用真机时，不同时运行 `main.py` 和 GUI。
- **切换**：Voice / WALL·E 共用音频、相机和音乐抓音，切回 Voice 复用已加载模型。空闲时可直接开听歌，不加载语音模型。
- **⌘. 急停**：取消动作、清队列、静音、回中立位，不杀 daemon。
- **设置**：`hot` 立即生效；`tts/stt/llm/vlm` 重建子系统；`session` 需重开会话；
  `process` 下次启动生效。写 `.env` 时保留注释与未知行（0600、临时文件 + rename）。
- **密钥**：只进 macOS 钥匙串，启动后端时作为环境变量注入，不落 `.env`、不进日志。
- **限幅**：所有姿态经 `motion/safety.py` 限幅；手动姿态面板仅会话停止时可用，
  值域由服务端二次夹紧（Stewart 联合包络 ≤24°、天线 ≤120°）。

## 面板

**对话舞台**默认打开。右上角打开设置。需要启动即进全屏时，可加 `--fullscreen`。
启动时光带播放一次并收成圆环。说话时的底光在「外观 → 光晕样式」选择：烟雾、经典光晕、游戏特效、自制矢量、极光薄纱、水波焦散、浮游星尘、镜头漏光、地形光纹。随机光晕在进入倾听或播报时选一种，不连续重复；烟雾、游戏特效和自制矢量还各有多张素材。用户默认青蓝、小瑞默认暖琥珀，可独立换色。窗口与全屏的舞台时钟都最多请求 60 Hz。
「减少动态效果」跳过开场，并固定光晕位置、轮廓和亮度。
窗口模式下，「窗体模糊」用同一条 0–100% 滑杆（也可输入数字）控制底色与窗后模糊的比例：0% 实色，100% 完全露出窗后模糊。默认使用 macOS 原生材质，开启「实时透底模糊」并授权后切换为 ScreenCaptureKit。全屏舞台仍使用静态背景，不启动窗后模糊。
启用「实时透底模糊」需要 macOS 屏幕录制权限；窗后画面只在本机内存处理，不保存、不上传。未授权时用系统模糊，「减少透明度」改用不透明背景。按钮的原生 Liquid Glass 不受影响。
「设备概览 → 对话舞台」提供「显示我的转录」和「底部氛围光」。转录默认关闭；开启后最近一句按长度显示 2.5～6 秒，下一句开始时清除。
小瑞字幕从 PCM 开始输出时出现，播完淡出，插话、停止或断线立即清除；历史仍在声音和设备概览。
转录可见时，底光从整个下缘向上渐隐。「减少动态效果」保留静态底光并取消字幕位移。
界面使用 macOS 系统字体；简体中文由系统回退到苹方，无需安装字体。
设置区用留白分组；分类和预设的选中态为玻璃胶囊（旧系统或「减少透明度」时为实色胶囊）。
「外观」可切换界面语言，自选玻璃颜色、光晕、底光与图形强调色。31 款舞台图形随音量、音高和重音变化；讲话节奏越密，图形运动越快。图形在两侧随机转向、漂移，支持预览、0.25～2.5 倍基础速度和「随声音／自由呼吸／随机形变」三种模式。Glitch 和 Stripe 只作用于图形；CRT 是全舞台直线扫描纹。全屏 OLED 只把舞台背景变成 `#000000`，不改变图形与字幕。

「窗口 → 窗口置顶」或 `⌥⌘T` 切换当前窗口置顶，不跨空间，也不在重启后保留。右上角或 `⌘,` 打开设置；「快捷键」可查看默认值、更改快捷键和恢复默认。开启自动隐藏后，移入对应角落即显示，移出 700 ms 后隐藏；全屏交通灯由 macOS 管理。「外观」里的「我的转录」和「小瑞字幕」分别设置中英文字体和字号（8～40 pt），支持搜索 macOS 已安装并启用的字体，即时预览。字体不可用时回退到系统字体。

新图形参考 [《2001》狭缝扫描](https://airandspace.si.edu/stories/editorial/making-2001s-star-gate-sequence)、[《遗落战境》光台](https://gmunk.com/OBLIVION-GFX/Print)、[《星际穿越》仪表](https://www.chriskieffer.com/work/interstellar)、[《火星救援》](https://territorystudio.com/project/the-martian/)、[《星际探索》](https://territorystudio.com/project/adastra/)、[《普罗米修斯》](https://territorystudio.com/project/prometheus/)、[《机械姬》](https://territorystudio.com/project/ex_machina/)、[《月球》](https://ilikeinterfaces.com/2015/04/07/ui-review-moon/)及《千钧一发》。另有 Nothing OS × Apple 点阵焦点和《超时空要塞》启发的赛璐珞座舱；不包含片中素材或品牌标志。
「音乐」使用 Process Tap 时，首次从本机 Spotify 或音乐 App 抓音由 macOS 请求系统音频录制权限（与麦克风权限不同）。若此前拒绝，使用「打开系统音频录制权限」允许控制台，再退出并重开。Tap 连续收到 4 秒静音时显示未收到有效音频，不把抓音进程启动当成 PCM 已就绪。
「监控」打开时读取 Mac CPU 与估算内存、后端 CPU 与峰值常驻内存，分列本地 HTTP 往返和最近一次从语音检测结束到首段 PCM 输出的延迟。缺少样本显示 `—`。
「高级设置 → 版本与兼容性」只读显示 daemon 与后端依赖。稳定版查询必须手动触发；符合版本范围不代表通过兼容测试，不会自动更新。Lite daemon 不提供电机固件版本。

以下面板均在「展开设置」里：设备概览（对话开关/演示/阶段时间线/遥测/转写）· 声音（FX 预设+参数滑杆、TTS/STT、试听）·
动作（表情库/舞蹈库搜索播放、WALL·E 拟声）· 音乐（律动部位、12 套曲风锁定、鼓件引擎）·
模型（路由/离线开关/VLM）· 视觉（单帧抓拍、注视与手势）· 实验室（可运行、可取消）·
日志（筛选/搜索/复制）· 设置（路径、串口、密钥、`.env` diff）。

## 约定与检查

```bash
python scripts/check_file_size.py        # app/ 与 app-macos/ 单文件 ≤200 行
swift test --build-system native         # 协议解码、事件归约、舞台渲染
python -m pytest tests/test_catalog.py tests/test_settings_store.py \
  tests/test_events.py tests/test_bridge_contract.py tests/test_session_lifecycle.py \
  tests/test_labs.py tests/test_bridge_fixtures.py -q
```

`app-macos/Tests/ReachyConsoleTests/Fixtures/*.json` 由
`tests/test_bridge_fixtures.py` 从真实 bridge 响应生成；字段漂移会立刻让 Swift 测试失败。

## 已知边界

- DashScope Live 只做既有 WAV 回放对照（`bench_voice --mode live`），实时麦克风双工未接。
- 日期和时间使用本机时钟与时区；天气走 Open-Meteo，查询未指定城市时先追问。天气只发送城市名或地理查询返回的坐标，不上传语音。关闭联网搜索或启用离线后，不发天气请求。
- 离线对话只使用回环地址上的本地 LLM，不调用云对话、网页搜索或远程视觉。不是系统级断网；动作库首次下载、音乐服务等另有网络需求。
- 单帧抓拍会短暂抢占同一台相机，与常驻人脸跟随互斥。
