#!/usr/bin/env fish
# scripts/start.fish — Reachy 律动链路一键启动（默认 DRUM_ENGINE=adtof）
#
#   scripts/start.fish                  # 真机主程序（main.py，ADTOF 四类滑窗）
#   scripts/start.fish ui               # 无硬件调试台（scripts/drum_ui.py，:8765）
#   scripts/start.fish --debug          # 真机 + DRUM_DEBUG_UI=1
#   scripts/start.fish --engine v2      # 临时 A/B：adtof|v2|legacy|rt
#   scripts/start.fish --low-cpu        # ADTOF_STEP=5 低功耗档（≈8% CPU）
#
# 启动前自动清理：残留 audio_tap 进程 + 占用 8765 的旧服务。

set -l root (dirname (status filename))/..
cd $root; or exit 1

set -l py ~/reachy-mini-cli/.venv/bin/python
set -l mode main
set -l engine adtof
set -l debug_ui 0
set -l step 2

while set -q argv[1]
    switch $argv[1]
        case ui
            set mode ui
        case --debug
            set debug_ui 1
        case --low-cpu
            set step 5
        case --engine
            if not set -q argv[2]
                echo "--engine 缺少取值（adtof|v2|legacy|rt）"; exit 2
            end
            set engine $argv[2]
            set -e argv[2]
        case '*'
            echo "未知参数：$argv[1]（可用：ui / --debug / --engine <引擎> / --low-cpu）"
            exit 2
    end
    set -e argv[1]
end

set -gx DRUM_ENGINE $engine
set -gx ADTOF_STEP $step
if test $debug_ui = 1
    set -gx DRUM_DEBUG_UI 1
end

# --- 清理残留 -----------------------------------------------------------------
# 只杀真正的 tap 二进制（与 music/tap.py:kill_stale 同路径），避免误伤同名命令
set -l tap_bin $HOME/.reachy-mini/bin/audio_tap
set -l stale (pgrep -f $tap_bin 2>/dev/null)
if test -n "$stale"
    kill $stale 2>/dev/null; sleep 0.3; kill -9 $stale 2>/dev/null
    echo "[START] 已清理残留 audio_tap（"(count $stale)" 个）"
end
set -l port_pids (lsof -ti tcp:8765 2>/dev/null)
if test -n "$port_pids"
    kill $port_pids 2>/dev/null; sleep 0.3; kill -9 $port_pids 2>/dev/null
    echo "[START] 已释放 8765 端口（"(count $port_pids)" 个进程）"
end

# --- 启动 ---------------------------------------------------------------------
echo "[START] DRUM_ENGINE=$DRUM_ENGINE ADTOF_STEP=$ADTOF_STEP mode=$mode debug_ui=$debug_ui"
if test $mode = ui
    exec $py scripts/drum_ui.py
else
    exec $py -u main.py
end
