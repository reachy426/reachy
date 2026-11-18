# 项目约定
- 模块化目录：robot/（硬件连接/音频采集播放/视觉采样）、motion/（头部姿态/天线动作/节拍舞蹈）、brain/（DeepSeek 对话/情绪生成）、main.py（FSM 总控）。
- 单文件 ≤200 行；主循环禁用阻塞式 time.sleep，改用 asyncio.sleep 或时间戳调度。
- 舵机角度须 clamp 限幅 + 平滑插值，退出前归位中立姿态。
