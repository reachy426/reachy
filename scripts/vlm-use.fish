# 切换 see_camera 的 VLM 后端：source scripts/vlm-use.fish 后可用 vlm-use。
# 只改当前 shell 的全局环境变量，不写 .env、不重启任何服务。

function vlm-use --description '切换 see_camera 的 VLM 后端（qwen | mirage | show）'
    set -l target "$argv[1]"
    switch "$target"
        case qwen
            set -gx VLM_BASE_URL http://127.0.0.1:8081
            set -gx VLM_MODEL mlx-community/Qwen2.5-VL-3B-Instruct-4bit
            set -gx VLM_TIMEOUT 30
        case mirage
            set -gx VLM_BASE_URL http://127.0.0.1:8082
            set -gx VLM_MODEL Cactus-Compute/mirage
            set -gx VLM_TIMEOUT 15
        case show
        case '*'
            echo "用法: vlm-use qwen|mirage|show" >&2
            return 1
    end
    # config._load_dotenv 会跳过 *_API_KEY，所以 Key 必须由 shell 给
    if not set -q VLM_API_KEY
        set -gx VLM_API_KEY local
    end
    echo "VLM_BASE_URL=$VLM_BASE_URL"
    echo "VLM_MODEL=$VLM_MODEL"
    echo "VLM_TIMEOUT=$VLM_TIMEOUT"
    echo "VLM_API_KEY=$VLM_API_KEY"
end
