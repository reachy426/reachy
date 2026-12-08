#!/usr/bin/env fish
set -l serial auto
if set -q argv[1]
    set serial "$argv[1]"
end

set -lx GST_REGISTRY /tmp/reachy-lite-gst-registry-(id -u).bin
set -lx GST_REGISTRY_FORK no

exec "$HOME/reachy-mini-cli/.venv/bin/python" -c '
import os

from reachy_mini.media.media_server import Gst
from reachy_mini.daemon.app.main import main

# The bundled Python plugin crashes during registry scanning on this Mac.
for name in ("GST_PLUGIN_PATH_1_0", "GST_PLUGIN_SYSTEM_PATH_1_0"):
    paths = os.environ.get(name, "").split(os.pathsep)
    os.environ[name] = os.pathsep.join(
        path for path in paths if path and "/gstreamer_python/" not in path
    )

main()
' --no-wake-up-on-start --no-goto-sleep-on-stop --no-media --serialport "$serial"
