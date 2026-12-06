# VLM 后端切换：Qwen2.5-VL（8081）与 Mirage（8082）

`see_camera` 只认 OpenAI 兼容的 `/v1/chat/completions`，所以换模型 = 换 4 个环境变量，
`brain/vision_tool.py` 一行不用改。两个后端可以同时驻留，随时切。

## 两条路的分工

| | Qwen2.5-VL-3B-4bit | Cactus Mirage |
|---|---|---|
| 端口 | 8081（mlx_vlm.server） | 8082（`scripts/vlm_mirage_server.py`） |
| 权重 | ~2 GB（MLX 缓存） | `mirage.cact` 20.6 MB |
| 本机实测（同一张 640×400 JPEG） | 首包/总耗时 ≈ 4007 ms | 78 ms |
| 能力 | 自由问答、开放描述、读少量文字 | 结构化检测/分割/OCR + 短描述，**不做自由对话** |
| 内存 | 常驻 GB 级 | 百 MB 级 |

Mirage 不是 Qwen 的等价替换：它输出 `scene / objects / text / relations` 这类结构化 JSON，
没有语言生成。sidecar 把 JSON 合成一句中文（例如「画面里可见：左上文字、左下蓝色方形。
画面文字：HELLO12。」），所以它擅长「桌上有什么/有没有杯子/牌子上写了什么」，
不适合「这是什么型号/他刚才在做什么」这类需要推理或长句回答的问题。
`VISION_GUARD` 里「看不清就说看不清」由 sidecar 保证：没有达标物体就返回「看不清」。

## 部署 Mirage（一次）

```fish
python3 -m venv ~/cactus-venv
~/cactus-venv/bin/pip install -U cactus-compute pillow
~/cactus-venv/bin/python scripts/vlm_mirage_server.py --port 8082 --warm
# 另开一个终端确认
curl -s 127.0.0.1:8082/v1/models
```

- 首次运行会自动下载 `mirage.cact`（21 MB）并缓存到 HF cache；`--warm` 让模型在启动时就装载，
  否则第一次 `see_camera` 会多等 1–3 s。
- 想常驻可以 `nohup ~/cactus-venv/bin/python scripts/vlm_mirage_server.py --port 8082 --warm > /tmp/vlm-mirage.log 2>&1 &`。
- 端口被占改 `--port`，并把 `VLM_BASE_URL` 一起改。

## 切换（每次开新 shell 或改完重启 main.py）

```fish
source scripts/vlm-use.fish
vlm-use mirage     # 切到 Mirage
vlm-use qwen       # 切回 Qwen2.5-VL
vlm-use show       # 只看当前三元组
```

不用 fish 就直接给环境变量：

```sh
# Mirage
VLM_BASE_URL=http://127.0.0.1:8082 VLM_MODEL=Cactus-Compute/mirage VLM_TIMEOUT=15
# Qwen2.5-VL
VLM_BASE_URL=http://127.0.0.1:8081 VLM_MODEL=mlx-community/Qwen2.5-VL-3B-Instruct-4bit VLM_TIMEOUT=30
```

`VLM_API_KEY` 本地随便填（如 `local`），但必须由 shell 导出——`config._load_dotenv`
会跳过以 `_API_KEY` 结尾的键。`VLM_MODEL` 留空时会自动读 `/v1/models`，
两个 sidecar 都支持，所以忘填也不会 400。切换是进程级的：改完要重启 `main.py`。

## 自检与选型

```sh
python scripts/vlm_probe.py            # 看仓库产物、大小、许可、该用哪条启动命令
python scripts/vlm_probe.py --check --url http://127.0.0.1:8081 \
    --model mlx-community/Qwen2.5-VL-3B-Instruct-4bit --timeout 30
python scripts/vlm_probe.py --check --url http://127.0.0.1:8082 \
    --model Cactus-Compute/mirage --timeout 15
```

`--check` 会合成一张带蓝色方块与文字的 JPEG（有 PIL 时），打印 HTTP 状态、首包、总耗时、
返回文本，并对「看不清/看不到画面」判 `DEGRADED`。两条各跑一次就能比延迟和内容。
应用里看 `[VLM] 画面描述：…`；出现 `[VLM] 超时` 说明该调大 `VLM_TIMEOUT` 或换后端。

## 回退与停止

- 回退：`vlm-use qwen`（或 `unset VLM_BASE_URL VLM_MODEL VLM_TIMEOUT` 恢复默认）。
- 停 Mirage：`pkill -f vlm_mirage_server.py`；Qwen 的 mlx_vlm.server 同理按原方式停。
- 两个模型都保留在磁盘：Qwen 走 HF cache，Mirage 走 `~/cactus-venv` + HF cache，互不覆盖。
