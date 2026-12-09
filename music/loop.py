"""music/loop.py — 把元数据/导演接进 50Hz 循环（本模块不做阻塞 I/O）。"""

from __future__ import annotations

import math
from dataclasses import replace

from brain.music import music
from config import config
from motion import drum_debug_bus as debug
from motion.drum_profiles import profile_for
from motion.groove import fold_bpm
from music.bpm_lookup import lookup as deezer_bpm
from music.delay import FeatureDelay
from music.director import director
from music.genre_lookup import lookup as genre_lookup
from music.metadata import PlaybackWorker, build_source
from music.presets import get, is_night, volume_gain
from music.spotify import SpotifyWebApi

STATUS_SEC = 2.5
BEAT_SEC, BEAT_MIN = 0.15, 0.30   # [BEAT] 日志节流与触发门槛
ZERO = (0.0, 0.0, 0.0, 0.0, 0.0)


def style_for(name: str, volume: int | None):
    """深夜档强制 body_yaw=0 且 pitch≤7°；其余按预设原样。"""
    preset = get(name)
    if is_night(volume):
        return replace(preset, body_yaw=0.0, pitch=min(preset.pitch, 7.0))
    return preset


def estimate_bpm(groove) -> float:
    """最近一次有效估算；从未锁过拍才回退 95。"""
    return float(getattr(groove, "bpm", 0.0)) or 95.0


def format_status(preset: str, track: str, bpm: float, groove, features,
                  *, volume: int | None = None, gain: float = 0.85,
                  kind: str = "track") -> str:
    """状态行永远显示估算 BPM、音量倍率与内容类型，便于实机核对。"""
    prior = getattr(groove, "prior_bpm", None)
    label = f"BPM={prior:.0f}(lock)" if prior else f"est=~{(bpm if bpm > 0 else 95.0):.0f} BPM"
    conf = getattr(groove, "confidence", 0.0)
    agc = getattr(features, "tension", 1.0) if features else 1.0
    rms = getattr(features, "level", 0.0) if features else 0.0
    vol = f"{volume}%" if volume is not None else "--"
    extra = "" if kind == "track" else f" type={kind}"
    return (f"[GROOVE] 曲风={preset} 曲目={track or '-'}{extra} | {label} "
            f"(vol={vol}×{gain:.2f}, conf={conf:.2f}, agc={agc:.2f}, rms={rms:.3f})")


class MusicRuntime:
    """持有后台 worker + 导演；每 tick 输出 (律动偏移, 机身附加角, 状态行)。"""

    def __init__(self, dsp=None, *, stage_beat=None, metadata: bool = True) -> None:
        self.dsp = dsp                        # AudioDsp：切歌时热切换混音模板
        self.stage_beat = stage_beat
        self._dsp_key = ""
        self.worker = None
        if metadata and config.music_meta_source != "off":
            api = SpotifyWebApi(config.spotify_client_id) if config.spotify_client_id else None
            self.worker = PlaybackWorker(build_source(api=api), lookup=deezer_bpm,
                                         interval_fn=self._poll_interval, genre_lookup=genre_lookup)
            self.worker.start()
        self.preset_name, self._next_status, self._next_beat = "indie", 0.0, 0.0
        self.mic_music = False       # 无元数据时，麦克风稳定锁拍 ≥3s 后启用音乐态
        self._mic_since: float | None = None
        self.delay = FeatureDelay(config.music_audio_delay_ms)
        self._last_meta = self._prior_track = self._prior_logged = ""
        self.pulse = 0.0
        if metadata and debug.ACTIVE:  # 标注瞬间用 AppleScript 位置修正轮询滞后
            from music.applescript import position

            debug.bus.set_calibrator(position)

    def _apply_template(self, preset: str) -> None:
        # 曲风变化时热切换 8 大混音母类模板（干扰切除 + 鼓件门限/死区）
        if self.dsp is None or preset == self._dsp_key:
            return
        self._dsp_key = preset
        self.dsp.set_genre(preset)
        print(f"[MIX] 混音模板={profile_for(preset).name} (预设={preset})", flush=True)

    def _beat_log(self, features, now: float) -> None:
        # [BEAT] 四路鼓点触发与强度，150ms 节流，便于实机核对分离效果
        if features is None or features.paused or now < self._next_beat:
            return
        hits = [(label, getattr(features, attr)) for attr, label in
                (("kick", "kick"), ("tom", "tom"), ("snare", "snare"), ("hat", "hihat"))
                if getattr(features, attr) >= BEAT_MIN]
        if not hits:
            return
        self._next_beat = now + BEAT_SEC
        print("[BEAT] " + " ".join(f"{name} {value:.2f}" for name, value in hits), flush=True)

    def _track_meta(self, playback) -> None:
        if playback is None:
            return
        key = f"{playback.name}|{playback.artist}|{playback.is_playing}"
        if key == self._last_meta:
            return
        self._last_meta = key
        state = "playing" if playback.is_playing else "paused"
        print(f"[META] 检测到播放：{playback.name} - {playback.artist} ({state})", flush=True)

    def _update_mic_music(self, playback, features, groove, now: float) -> None:
        """snapshot() 为 None（手机外放）时，稳定锁拍 3s 自动进入音乐态。"""
        if playback is not None or not config.music_groove_enabled:
            self._mic_since, self.mic_music = None, False
            return
        if features is not None and features.paused:
            self._mic_since, self.mic_music = None, False
            return
        if groove.locked and groove.confidence >= 0.30:
            self._mic_since = now if self._mic_since is None else self._mic_since
            if now - self._mic_since >= 3.0 and not self.mic_music:
                self.mic_music = True
                print("[GROOVE] 麦克风稳定锁拍，进入音乐态（无元数据）", flush=True)
        elif features is not None and features.paused:
            self._mic_since, self.mic_music = None, False

    @staticmethod
    def _poll_interval(playback) -> float:
        # 暂停/停止时退避到 8s，播放中回到 3s
        if playback is None or not playback.is_playing:
            return config.metadata_paused_poll_sec
        return config.metadata_poll_sec

    def _apply_mode(self, decision, now: float, playback=None) -> None:
        if decision.music_mode is True and not music.enabled:
            volume = getattr(playback, "volume", None)
            print(f"[MUSIC] 播放器在播放（音量={volume if volume is not None else '未知'}%），"
                  "自动进入音乐模式", flush=True)
            music.enter(now)
        elif decision.music_mode is False and music.enabled and not music.manual:
            music.exit("播放器暂停" if decision.paused else "播放器停止")

    def tick(self, now: float, t: float, features, groove) -> tuple[tuple, float, str]:
        worker = self.worker
        playback = worker.snapshot() if worker is not None else None
        features = self.delay.feed(features, now)  # AirPlay/HomePod 延迟补偿，0 时直通
        track_key = f"{playback.name}|{playback.artist}" if playback is not None else ""
        if track_key != self._prior_track:  # 切歌重置先验与延迟队列
            self._prior_track = track_key
            self.delay.reset()
            self._prior_logged = ""
        self.pulse = 0.0
        folded = fold_bpm(playback.prior_bpm if playback is not None else None)
        if folded is not None and self._prior_logged != track_key:
            self._prior_logged = track_key
            name = playback.name if playback is not None else ""
            print(f"[META] 静态 BPM 锁定：{name} → {folded:.0f} BPM (source=deezer)", flush=True)
        self._beat_log(features, now)
        decision = director.tick(playback, features, now, bpm=groove.bpm,
                                 low_ratio=min(1.0, float(features.low_flux) * 20.0) if features else 0.0)
        self.pulse = decision.pulse
        self._apply_mode(decision, now, playback)
        self._track_meta(playback)
        self._update_mic_music(playback, features, groove, now)
        if self.stage_beat is not None:
            self.stage_beat(features, now, active=music.enabled or self.mic_music)
        if worker is not None and features is not None and features.level > 0.01 and worker.poll_sec > config.metadata_poll_sec:
            worker.poll_sec = config.metadata_poll_sec  # 有活跃音频：立刻恢复高频
        self.preset_name = decision.preset
        self.tom_bias = float(getattr(getattr(self.dsp, "last_frame", None), "tom_bias", 0.0))
        self._apply_template(decision.preset)
        volume = playback.volume if playback is not None else None
        gain = volume_gain(volume)
        night = is_night(volume)
        preset = style_for(decision.preset, volume)
        active = (music.enabled or self.mic_music) and decision.groove
        beat = ZERO
        if features is not None and not features.paused and active:
            beat = groove.pose_at(t, features, preset, gain=gain * decision.arc,
                                  pitch_cap=7.0 if night else 20.0,
                                  sway=config.music_bpm_sway)
        bpm = estimate_bpm(groove)  # 用最近一次有效估算，冷启动才回退 95
        if decision.pulse:
            beat = (beat[0] + math.radians(2.0) * decision.pulse, *beat[1:])
        body = 0.0
        if config.music_bpm_sway and config.music_bpm_motion:  # 默认关闭，机身只跟底鼓
            body = (math.radians(preset.body_yaw) * math.sin(2 * math.pi * (bpm / 60.0) * t)
                    * 0.5 * gain * decision.arc)
        if active and groove.active:
            body += groove.body_offset(t, preset) * gain
        status = ""
        if now >= self._next_status:
            status = format_status(decision.preset, decision.track, bpm, groove, features,
                                   volume=volume, gain=gain, kind=decision.kind)
            self._next_status = now + STATUS_SEC
        return beat, body, status

    def close(self) -> None:
        if self.worker is not None:
            self.worker.stop()
