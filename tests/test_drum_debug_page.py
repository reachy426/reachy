"""调试台页面静态防回归：内联脚本必须先声明 el 再用、且能通过 node 语法与加载检查。

历史事故（f78eaf3）：新增「跟拍/补标」按钮时把 `el("mkb")` 写在 `const el` 之前，
浏览器抛 `Cannot access 'el' before initialization`，整页停止渲染（ws off、卡片空白）。
"""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "motion" / "drum_debug.html"

STUBS = r"""
const noop = () => {};
const ctx = new Proxy({}, {get: () => noop, set: () => true});
const node = new Proxy({style: {}, classList: {add: noop, remove: noop}, dataset: {}}, {
  get(t, k) {
    if (k in t) return t[k];
    if (k === "getContext") return () => ctx;
    if (k === "clientWidth") return 800;
    if (k === "width" || k === "height") return 200;
    if (k === "children") return [];
    if (k === "querySelectorAll") return () => [];
    return noop;
  },
  set(t, k, v) { t[k] = v; return true; },
});
globalThis.document = {
  getElementById: () => node,
  createElement: () => node,
  documentElement: {},
  addEventListener: noop,
};
globalThis.getComputedStyle = () => ({getPropertyValue: () => "#fff"});
globalThis.location = {host: "127.0.0.1:8765"};
globalThis.WebSocket = class { constructor() { this.readyState = 0; } send() {} };
globalThis.fetch = async () => ({ok: true, json: async () => ({}), text: async () => "", blob: async () => null});
globalThis.setInterval = () => 0;
globalThis.addEventListener = noop;
globalThis.Blob = class {};
globalThis.URL = {createObjectURL: () => "blob:x"};
"""


def _inline_script() -> str:
    html = PAGE.read_text(encoding="utf-8")
    blocks = re.findall(r"<script>(.*?)</script>", html, flags=re.DOTALL)
    if not blocks:
        raise AssertionError("页面里找不到内联 <script>")
    return blocks[-1]


class DebugPageTest(unittest.TestCase):
    def test_el_declared_before_use(self) -> None:
        """`el` 必须先声明再用（TDZ），否则整页脚本中断。"""
        js = _inline_script()
        decl = re.search(r"\b(?:const|let|var)\s+el\s*=", js)
        self.assertIsNotNone(decl, "找不到 el 的声明")
        first_use = re.search(r"\bel\(", js)
        self.assertIsNotNone(first_use)
        assert decl is not None and first_use is not None      # 便于类型检查
        self.assertLess(decl.start(), first_use.start(),
                        "el 在声明之前就被调用了（会抛 Cannot access 'el' before initialization）")

    def test_script_parses_and_boots(self) -> None:
        """node --check 语法 + 用 DOM 桩跑一遍顶层代码，必须零异常。"""
        node = shutil.which("node")
        if node is None:
            self.skipTest("未安装 node")
        js = _inline_script()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "page.js"
            path.write_text(STUBS + js, encoding="utf-8")
            check = subprocess.run([node, "--check", str(path)], check=False, capture_output=True,
                                   text=True)
            self.assertEqual(check.returncode, 0, check.stderr[-400:])
            run = subprocess.run([node, str(path)], check=False, capture_output=True, text=True,
                                   timeout=20)
            self.assertEqual(run.returncode, 0,
                             f"页面顶层脚本启动失败：{run.stderr[-400:]}")


if __name__ == "__main__":
    unittest.main()
