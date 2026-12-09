"""tests/test_sim.py — 纯软件模拟验收：不连真机、不加载真实模型。"""
import asyncio
import os
import unittest
from unittest import mock

import numpy as np

import main
from app import fake
from app.session import RobotSession
from brain import llm as llm_mod


class FakeMini:
    def __init__(self):
        self.targets = []

    def set_target(self, head=None, antennas=None, body_yaw=0.0):
        self.targets.append((antennas, body_yaw))


class FakeDuplex:
    def __init__(self):
        self.is_playing = False
        self.writes = 0
        self.started = self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    async def read(self, timeout=None):
        await asyncio.sleep(0.001)

    async def write(self, chunk):
        self.writes += 1

    def clear_spk(self):
        pass

    def drain(self):
        pass


class FakeVAD:
    def __init__(self, speech=False):
        self.speech = speech
        self.reset_count = 0

    def reset(self):
        self.reset_count += 1

    def is_speech(self, frame):
        return self.speech


class FakeSTT:
    async def transcribe(self, audio):
        return ""


class FakeTTS:
    def __init__(self, n=3):
        self.n = n

    async def stream(self, seg):
        for _ in range(self.n):
            yield np.ones(1600, dtype=np.float32)
            await asyncio.sleep(0)


class FakeLLM:
    def __init__(self, sentences=None, break_after=None, warmup_raises=False):
        self.sentences = sentences or ["你好呀。"]
        self.break_after = break_after
        self.warmup_raises = warmup_raises

    async def warmup(self):
        if self.warmup_raises:
            raise RuntimeError("初始化失败")

    async def stream_sentences(self, text):
        for i, s in enumerate(self.sentences):
            if self.break_after is not None and i >= self.break_after:
                raise RuntimeError("LLM 断流")
            yield s
            await asyncio.sleep(0)


class SimTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(mock.patch("brain.turn.append_turn"))
        self.enterContext(mock.patch("main.RobotSession", side_effect=lambda mini, factories:
                                     RobotSession(mini, factories=factories | fake.factories())))

    async def test_1_idle_stop(self):
        """空闲停止：三协程启动后置 stop，_run 干净退出并释放 duplex。"""
        duplex = FakeDuplex()
        stop = asyncio.Event()

        ready = asyncio.Event()

        def stage(kind, **data):
            if kind == "stage" and data.get("stage") == "session_ready":
                ready.set()

        async def stopper():
            await ready.wait()
            stop.set()

        listen, speak = FakeVAD(), FakeVAD()
        with mock.patch.object(RobotSession, "_emit", side_effect=stage):
            await asyncio.wait_for(asyncio.gather(
                main._run(FakeMini(), stop, duplex=duplex, vad_listen=listen,
                          vad_speak=speak, stt=FakeSTT(), tts=FakeTTS(), llm=FakeLLM()),
                stopper(),
            ), 3)
        self.assertTrue(duplex.started)
        self.assertTrue(duplex.stopped)
        self.assertEqual((listen.reset_count, speak.reset_count), (1, 1))

    async def test_2_init_failure(self):
        """初始化失败：warmup 抛错 → _run 重抛，但仍释放 duplex。"""
        duplex = FakeDuplex()
        stop = asyncio.Event()
        with self.assertRaisesRegex(RuntimeError, "初始化失败"):
            await main._run(FakeMini(), stop, duplex=duplex, vad_listen=FakeVAD(),
                            vad_speak=FakeVAD(), stt=FakeSTT(), tts=FakeTTS(),
                            llm=FakeLLM(warmup_raises=True))
        self.assertTrue(duplex.stopped)

    async def test_3_llm_stream_break(self):
        """LLM 断流：首句后抛错，_generate_and_speak 吞掉异常且不拖垮 FSM。"""
        fsm = main.ReachyFSM(FakeMini())
        fsm.turn_id = 1
        duplex = FakeDuplex()
        llm = FakeLLM(sentences=["第一句话。", "第二句话。"], break_after=1)
        stop = asyncio.Event()
        await fsm._generate_and_speak(1, "问", llm, FakeTTS(n=2), duplex, stop)  # 不应抛
        self.assertGreater(duplex.writes, 0)      # 首句已播
        self.assertEqual(fsm.current_rms, 0.0)    # finally 已归零

    async def test_5_mlx_defaults_and_extra(self):
        """MLX 默认配置：8080 端点、无 Ollama 专用字段、关闭思考。"""
        with mock.patch.dict(os.environ, {}, clear=True):
            chat = llm_mod.MLXChat()
            self.assertEqual(chat.base_url, "http://127.0.0.1:8080/v1")
            self.assertEqual(chat.model, "mlx-community/Qwen3-4B-4bit")
            self.assertEqual(chat._extra()["chat_template_kwargs"], {"enable_thinking": False})
            self.assertGreater(chat._extra()["repetition_penalty"], 1.0)
            self.assertTrue(chat._messages[0]["content"].endswith("/no_think"))

    async def test_4_stale_turn_discarded(self):
        """旧 PCM 回流：turn_id 自增后，旧轮 LLM/TTS 结果被丢弃。"""
        fsm = main.ReachyFSM(FakeMini())
        fsm.turn_id = 1
        duplex = FakeDuplex()
        llm = FakeLLM(sentences=[f"第{i}句。" for i in range(50)])
        stop = asyncio.Event()
        task = asyncio.create_task(fsm._generate_and_speak(1, "问", llm, FakeTTS(n=3), duplex, stop))
        await asyncio.sleep(0.02)
        writes_at_bump = duplex.writes
        fsm.turn_id = 2  # 用户开口 → 废弃旧轮
        await asyncio.wait_for(task, timeout=2.0)
        self.assertEqual(fsm.turn_id, 2)
        self.assertLessEqual(duplex.writes - writes_at_bump, 1)  # 旧轮停止出声

    def test_6_interrupt_guard_constants(self):
        """打断门限：播报期需持续 ≥12 帧人声，Hangover ≥700ms。"""
        self.assertGreaterEqual(main.SPEAK_START_FRAMES, 12)
        self.assertGreaterEqual(main.SPEAK_HANGOVER, 0.7)


if __name__ == "__main__":
    unittest.main()
