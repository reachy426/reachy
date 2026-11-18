"""Reachy Mini FSM 总控。

M1：仅实现 IDLE 状态（待机呼吸 + 天线波浪）。
后续里程碑在此扩展 LISTENING / THINKING / SPEAKING / DANCING 状态，
由语音/视觉/音乐事件驱动 transition()。
"""

from __future__ import annotations

import asyncio
import signal
from enum import Enum, auto

from motion.idle import IdleAnimation
from robot.connection import ReachyConnection


class State(Enum):
    IDLE = auto()
    LISTENING = auto()
    THINKING = auto()
    SPEAKING = auto()
    DANCING = auto()


class ReachyFSM:
    """显式有限状态机：单一状态独占舵机控制权，避免多线程抢占。"""

    def __init__(self, mini) -> None:
        self.mini = mini
        self.state = State.IDLE
        self._idle = IdleAnimation(mini)

    def transition(self, new_state: State) -> None:
        """状态切换（M2-M4 由语音/视觉/音乐事件驱动）。"""
        self.state = new_state

    async def run(self, stop_event: asyncio.Event) -> None:
        """主循环：按当前状态分发。M1 仅 IDLE。"""
        while not stop_event.is_set():
            if self.state is State.IDLE:
                await self._idle.run(stop_event)
            else:
                # M2-M4 扩展点：LISTENING / THINKING / SPEAKING / DANCING
                await asyncio.sleep(0.1)


def _make_loop() -> tuple[asyncio.AbstractEventLoop, asyncio.Event]:
    """创建事件循环并注册 SIGINT/SIGTERM 处理器，保证优雅退出。"""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    stop_event = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)
    return loop, stop_event


def main() -> None:
    conn = ReachyConnection()
    loop, stop_event = _make_loop()
    try:
        conn.connect()  # 连接 + enable_motors + 上电软启动
        fsm = ReachyFSM(conn.mini)
        loop.run_until_complete(fsm.run(stop_event))
    finally:
        conn.safe_shutdown()  # cancel_move + 平滑归位（内部判断是否已连接）
        loop.close()


if __name__ == "__main__":
    main()
