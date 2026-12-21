# -*- coding: utf-8 -*-
"""录制端到端 helper（在 Wine 的 Python 3.8 下运行）。

用法：
  wine python recorder_e2e.py <steps.json> <ready 文件> [最长录制秒数]
  wine python recorder_e2e.py --check <steps.json>

录制模式：创建聚焦的 Tk 窗口（Wine 的 X11 驱动只有在自己进程窗口获得焦点/命中时
才会把 X 输入送进低级钩子，实测没有 Wine 窗口时钩子收不到 xdotool 的 XTEST 事件），
启动 Recorder，写 ready 文件后等到 stop 文件出现或超时，再把步骤写到 JSON。
校验模式：检查步骤中是否包含端到端脚本发送的各类输入；0=通过，1=不符，2=没录到任何步骤。
"""
import json
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import model  # noqa: E402
import recorder  # noqa: E402
import winapi  # noqa: E402


def _write_ready(path):
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("ready\n")


def record(output_path, ready_path, duration):
    winapi.set_dpi_aware()
    config = model.load_config()
    changes = []

    def on_change():
        changes.append(time.time())

    rec = recorder.Recorder(config, on_change=on_change)
    root = None
    try:
        import tkinter as tk

        # 全屏聚焦窗口：让 xdotool 的 XTEST 事件经过 Wine 的 X11 驱动进入低级钩子；
        # 窗口会收到输入，但 Recorder 钩子先记录，不影响步骤内容。
        root = tk.Tk()
        root.title("recorder_e2e")
        root.geometry("1920x1080+0+0")
        root.configure(bg="#808080")
        root.attributes("-topmost", True)
        root.update()
        root.focus_force()
        root.update()
        time.sleep(0.2)
        root.update()

        rec.start()
        _write_ready(ready_path)
        print("recorder_e2e: 录制已开始", flush=True)

        stop_path = os.path.join(os.path.dirname(os.path.abspath(ready_path)), "stop")
        deadline = time.time() + float(duration)
        while time.time() < deadline:
            root.update()
            if os.path.exists(stop_path):
                break
            time.sleep(0.05)
        steps = rec.stop()
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass
    payload = {
        "steps": steps,
        "last_error": rec.last_error,
        "on_change_count": len(changes),
    }
    output_dir = os.path.dirname(os.path.abspath(output_path))
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    print(
        "recorder_e2e: 录制结束，步骤数=%d，last_error=%r" % (len(steps), rec.last_error),
        flush=True,
    )
    return 0


def check(output_path):
    try:
        with open(output_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception as exc:
        print("FAIL: 无法读取步骤文件 %s: %s" % (output_path, exc), flush=True)
        return 1
    steps = data.get("steps") if isinstance(data, dict) else data
    if not isinstance(steps, list):
        print("FAIL: 步骤文件结构不正确", flush=True)
        return 1
    print(json.dumps(data, ensure_ascii=False, indent=2), flush=True)
    if not steps:
        print(
            "SKIP: 未录到任何步骤（X11/XTEST 事件可能未被 Wine 低级钩子接收，或全部被标记为注入而过滤）",
            flush=True,
        )
        return 2

    problems = []
    clicks = [
        step for step in steps
        if step.get("type") == "click" and step.get("button", "left") == "left"
    ]
    if not clicks:
        problems.append("缺少左键 click 步骤")
    drags = [step for step in steps if step.get("type") == "drag"]
    if not drags:
        problems.append("缺少 drag 步骤")
    else:
        drag_ok = any(
            int(drag.get("to_x", 0)) > int(drag.get("x", 0))
            and int(drag.get("to_y", 0)) > int(drag.get("y", 0))
            and abs(int(drag.get("to_x", 0)) - 600) <= 10
            and abs(int(drag.get("to_y", 0)) - 440) <= 10
            for drag in drags
        )
        if not drag_ok:
            problems.append(
                "drag 的 to_x/to_y 不合理：%r"
                % [(d.get("x"), d.get("y"), d.get("to_x"), d.get("to_y")) for d in drags]
            )
    keys = [step.get("keys") for step in steps if step.get("type") == "key"]
    for required in ("ctrl+c", "down", "a"):
        if required not in keys:
            problems.append("缺少 key %r（已录到 %r）" % (required, keys))
    scrolls = [step for step in steps if step.get("type") == "scroll"]
    if not any(int(scroll.get("dy", 0)) == 1 for scroll in scrolls):
        problems.append("缺少 scroll dy=1（已录到 %r）" % [s.get("dy") for s in scrolls])

    if problems:
        print("FAIL: " + "；".join(problems), flush=True)
        return 1
    print("PASS: 步骤包含 click/drag/key ctrl+c/key down/scroll dy=1/key a，共 %d 步" % len(steps), flush=True)
    return 0


def main():
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "--check":
        return check(args[1])
    if len(args) >= 2:
        duration = float(args[2]) if len(args) >= 3 else 10.0
        return record(args[0], args[1], duration)
    print("用法: recorder_e2e.py <steps.json> <ready 文件> [秒数] | --check <steps.json>", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
