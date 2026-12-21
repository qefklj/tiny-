# -*- coding: utf-8 -*-
"""PyInstaller 打包烟测用的小程序：建一个 tkinter 窗口，取色自检并把结果写入 argv[1]。"""
import ctypes
import sys
import time
import tkinter as tk

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
user32.GetDC.argtypes = [ctypes.c_void_p]
user32.GetDC.restype = ctypes.c_void_p
user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.GetPixel.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.GetPixel.restype = ctypes.c_uint


def main():
    out_path = sys.argv[1]
    root = tk.Tk()
    root.title("hello_probe")
    root.geometry("260x120+300+300")
    frame = tk.Frame(root, bg="#2F6FEB")
    frame.pack(fill="both", expand=True)
    root.update()
    time.sleep(0.4)
    root.update()
    hdc = user32.GetDC(None)
    try:
        x = root.winfo_rootx() + 20
        y = root.winfo_rooty() + 20
        color = gdi32.GetPixel(hdc, x, y)
    finally:
        user32.ReleaseDC(None, hdc)
    rgb = "#%02X%02X%02X" % (color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF)
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(
            "ok %d.%d tk=%s color=%s size=%dx%d"
            % (
                sys.version_info[0],
                sys.version_info[1],
                root.tk.call("info", "patchlevel"),
                rgb,
                root.winfo_width(),
                root.winfo_height(),
            )
        )
    root.destroy()


if __name__ == "__main__":
    main()
