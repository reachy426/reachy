# 项目约定
- 模块化目录：robot/（硬件连接/音频采集播放/视觉采样）、motion/（头部姿态/天线动作/节拍舞蹈）、brain/（DeepSeek 对话/情绪生成）、main.py（CLI 入口）。
- GUI 控制台：app/（本地 bridge：会话编排/设置清单/事件总线/实验）、app-macos/（SwiftUI App + SwiftPM 工程）。main.py 与 bridge 共用 `app/session.py`。
- 单文件 ≤200 行；主循环禁用阻塞式 time.sleep，改用 asyncio.sleep 或时间戳调度。
- 舵机角度须 clamp 限幅 + 平滑插值，退出前归位中立姿态。
- 思考中一旦得出可执行结论（原因、取舍、下一步），立刻用一行提醒输出，然后继续当前工作，不为此停下来等待。
- 路线与验收基线见 `docs/ROADMAP.md`；M4 部署、环境变量与自检命令见 `DEPLOY_MAC_MINI.md`；GUI 见 `app-macos/README.md`。
- 新增代码自查：`python scripts/check_file_size.py`、`python scripts/gui_smoke.py`（无硬件端到端）。
- 每次修改后先完成验证，再从仓库根目录运行 `REACHY_CONSOLE_OUT=/Applications sh app-macos/Scripts/bundle.sh`，重新生成并安装 `/Applications/ReachyConsole.app`；安装未成功须明确报告，不把仅编译通过当作安装完成。
