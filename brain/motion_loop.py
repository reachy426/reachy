"""brain/motion_loop.py — 50Hz 动作主循环：三层混合 + 手势反应 + 情绪推演。

从 brain/runtime.py 拆出以守住 200 行上限。THINKING/SPEAKING 期间冻结打盹计时；
打盹或摆手等手势经 FSM 反应；最终目标仍由 mixer → HeadLimiter 硬限幅。
"""

from __future__ import annotations

import asyncio
import math
import time
from dataclasses import replace

from app.finish_task import finish
from brain.music import music
from brain.proactive import Greeter
from config import config
from motion.audio_dsp import Features
from motion.beat_pll import BeatPLL
from motion.groove import STATUS_INTERVAL, Groove
from motion.hit_motion import HitMotion
from motion.jitter import Jitter
from motion.life_moves import apply as life_moves
from motion.mixer import library_limits
from music.loop import MusicRuntime
from music.presets import clamp_neck
from music.stage_beats import StageBeats
from music.stage_lyrics import StageLyrics

STATUS_SEC = STATUS_INTERVAL
_EMPTY = Features(0, 0.0, 0.0, 1.0, True)


async def _speak_canned(fsm, text: str, stop_event: asyncio.Event) -> None:
    """主动问候的固定短句：直接走 TTS 播放，不经过 LLM。"""
    tts, duplex = getattr(fsm, "_tts", None), getattr(fsm, "_duplex", None)
    if tts is None or duplex is None:
        return
    from brain.turn import speak_fixed

    try:
        await speak_fixed(fsm, text, tts, duplex, stop_event)
    except Exception as exc:  # noqa: BLE001 — 问候失败只记录，不影响主循环
        print(f"[PROACTIVE] 语音问候失败({type(exc).__name__})，仅做动作", flush=True)


def _head_yaw(head) -> float:
    return math.atan2(head[1, 0], head[0, 0])


async def run_motion(fsm, stop_event: asyncio.Event, vision=None) -> None:
    from brain.runtime import State  # 延迟导入避免与 runtime 循环依赖

    groove = Groove(config.music_groove_enabled,
                    conf_gate=0.25 if not config.music_audio_device else 0.4)
    pll = BeatPLL()
    hits, jitter = HitMotion(pll), Jitter()
    pll_marks = [0.0, ""]          # (已消费的事件时刻, 曲目标识)
    emit = getattr(fsm, "dialogue", None)
    engine = MusicRuntime(getattr(fsm, "dsp", None), stage_beat=StageBeats(emit) if emit else None,
                          metadata=getattr(fsm, "media_metadata", True))
    lyrics = StageLyrics(emit) if emit else None
    pet = getattr(fsm, "pet_engine", None)     # walle：姿态 + 音频
    pet_audio = pet or getattr(fsm, "pet_audio", None)  # voice：只出声，不动姿态
    greeter = Greeter(config.proactive_greet_enabled, config.proactive_away_sec,
                      config.proactive_cooldown_sec)
    t0 = last = time.monotonic()
    canned: asyncio.Task | None = None

    try:
      while not stop_event.is_set():
        now = time.monotonic()
        dt = now - last
        if dt > fsm.mixer.period * 3:  # 被上游阻塞：跳到当前时刻，不连续追帧
            dt = fsm.mixer.period
        last = now
        t = now - t0
        pet_pose = pet.tick_50hz(now, dt) if pet is not None else None
        dsp = getattr(fsm, "dsp", None)
        features = dsp.snapshot() if dsp is not None else None
        snapshot = engine.worker.snapshot() if engine.worker is not None else None
        music_on = music.enabled or engine.mic_music
        paused = bool(features and features.paused)
        busy = music_on or fsm.state in (State.THINKING, State.SPEAKING)
        fsm.affect.update(now, active=busy)  # 忙态/听歌冻结空闲计时：不打盹
        eyes = getattr(vision, "_eyes", None) if vision is not None else None
        if eyes is not None:
            fsm.react_gesture(eyes.poll(now), now)
        idle = fsm.state in (State.IDLE, State.LISTENING)
        voice = now < getattr(fsm, "_voice_until", 0.0)
        if features is None:
            groove.update(_EMPTY, now, voice=voice, allowed=False)
            beat = (0.0, 0.0, 0.0, 0.0, 0.0)
        else:
            groove_ok = (idle and not fsm.affect.dozing and config.music_groove_enabled
                         and not paused and (music_on or not voice))
            groove.update(features, now, voice=voice and not music_on, allowed=groove_ok,
                          prior_bpm=snapshot.prior_bpm if snapshot else None)
            if music_on:
                music.note_sound(features.level, now)  # 有声即续期：间奏/人声不退出
                if music.expired(now):
                    music.exit("音乐停止，恢复对话")
            # sway 只吃律动与瞬态摆动：把鼓点速度清零，避免与 hit 层重复
            sway_features = replace(features, kick=0.0, snare=0.0, hat=0.0, tom=0.0)
            beat = groove.pose_at(t, sway_features)
        beat, body_extra, status = engine.tick(now, t, features, groove)
        if lyrics is not None:
            lyrics.tick(snapshot, now, active=music.enabled)
        # 锁相预测：吃掉本次新入队的 kick/snare 真实时刻（已扣流水线延迟）
        if music_on and features is not None:
            track = getattr(snapshot, "name", "")
            pll.set_prior(getattr(snapshot, "prior_bpm", None) or 0.0)
            if paused or (track and track != pll_marks[1]):
                pll.reset(); hits.reset()
                pll_marks[0], pll_marks[1] = 0.0, track
            for event in getattr(features, "events", ()):
                if event.t > pll_marks[0]:
                    pll_marks[0] = event.t
                    pll.note(event.drum_class, event.t)
            pll.update(now)
        hit_pose = None
        if music_on and features is not None:
            hits.note(features, now, bpm=groove.bpm,
                      tom_bias=getattr(engine, "tom_bias", 0.0))
            hit_pose = hits.pose(now)
            body_extra += hits.body(now)          # 底鼓带动的机身纽动
            beat = jitter.add(beat, features, now)  # 小动作折进 sway 预算
        if pet_audio is not None:   # 拟声 PCM 只在这里出队，与 50Hz 姿态同拍
            duplex = getattr(fsm, "_duplex", None)
            for chunk in pet_audio.drain():
                if duplex is not None:
                    await duplex.write(chunk)
        if status:
            print(status, flush=True)
        face = vision.latest() if vision is not None else None
        greeting = greeter.update(now, face is not None, idle and not music_on)
        if greeting:
            print("[PROACTIVE] 触发欢迎", flush=True)
            fsm.affect.on_speech(now); fsm.overlay.trigger("perk", now)
            if config.proactive_speak and (canned is None or canned.done()):
                canned = asyncio.create_task(_speak_canned(fsm, greeting, stop_event))
        if stop_event.is_set():
            break
        if (mini := fsm.mini) is None:
            await asyncio.sleep(fsm.mixer.period)
            continue
        life_moves(fsm, now, face=face, idle=idle, music_on=music_on)
        moves = getattr(fsm, "moves", None)
        clip = None
        if moves is not None and not music_on and fsm.state not in (
                State.SPEAKING, State.DANCING):
            clip = moves.sample(now)
        if fsm.state is State.DANCING:
            head, antennas, body = fsm._dance.pose_at(t)
            head = fsm.head_limit.apply(head, dt, **library_limits())
        elif clip is not None:
            head, antennas, body = clip
            head = fsm.head_limit.apply(head, dt, **library_limits())
            antennas, body = list(antennas), float(body)
        else:
            gain = config.idle_gain if fsm.state is State.IDLE else config.dialogue_gain
            think = fsm.think.pose(now) if fsm.state is State.THINKING else None
            head, antennas, body = fsm.mixer.compose(
                now, dt, t, speaking=fsm.state is State.SPEAKING, rms=fsm.current_rms,
                face=face, gaze_gain=gain, think=think,
                groove=beat if (idle and (music.enabled or engine.mic_music)) else None,
                hit=hit_pose, preset=getattr(engine, "preset_name", None),
                music_pulse=getattr(engine, "pulse", 0.0) > 0.5, pet=pet_pose)
            if music.enabled or engine.mic_music:
                body += body_extra
            _yaw, body = clamp_neck(_head_yaw(head), body)
        if (attached_at := getattr(fsm, "hardware_attached_at", None)) is not None:
            from robot.connection import SOFT_START_DURATION, blend_from_home

            if now - attached_at < SOFT_START_DURATION:
                head, antennas, body = blend_from_home(head, antennas, body, now - attached_at)
            else:
                fsm.hardware_attached_at = None
        try:
            mini.set_target(head=head, antennas=antennas, body_yaw=body)
        except Exception as exc:  # SDK writes must not stop the Mac audio session.
            if (hardware_lost := getattr(fsm, "hardware_lost", None)) is None:
                raise
            hardware_lost(mini, exc)
        await asyncio.sleep(fsm.mixer.period)
    finally:
        if lyrics is not None:
            lyrics.close()
        if canned is not None and not canned.done():
            canned.cancel()
            await asyncio.gather(canned, return_exceptions=True)
        if engine.worker is not None:
            await finish(asyncio.to_thread(engine.close))
