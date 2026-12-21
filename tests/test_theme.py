# -*- coding: utf-8 -*-
"""theme.py 的单元测试（需要 Tk root，Wine + Xvfb 下运行）。"""
import os
import sys
import unittest

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import tkinter as tk  # noqa: E402
from tkinter import ttk  # noqa: E402

import theme  # noqa: E402


class TestPalette(unittest.TestCase):
    def test_palettes_share_the_same_keys(self):
        self.assertEqual(set(theme.PALETTES["light"]), set(theme.PALETTES["dark"]))
        self.assertEqual(set(theme.PALETTES), {"light", "dark"})

    def test_palette_falls_back_to_light(self):
        self.assertEqual(theme.palette("dark"), theme.PALETTES["dark"])
        self.assertEqual(theme.palette("未知主题"), theme.PALETTES["light"])
        self.assertEqual(theme.palette(None), theme.PALETTES["light"])

    def test_palette_returns_a_copy(self):
        colors = theme.palette("light")
        colors["window"] = "#000000"
        self.assertNotEqual(theme.PALETTES["light"]["window"], "#000000")

    def test_banner_styles(self):
        busy = theme.banner_styles("busy")
        self.assertEqual(busy["frame"], "BannerBusy.TFrame")
        self.assertEqual(busy["title"], "BannerBusy.Title.TLabel")
        self.assertEqual(busy["text"], "BannerBusy.Text.TLabel")
        self.assertEqual(busy["small"], "BannerBusy.Small.TLabel")
        self.assertEqual(theme.banner_styles("未知"), theme.banner_styles("idle"))

    def test_scaled_size_and_row_height(self):
        self.assertEqual(theme.scaled_size(1.0), theme.BASE_SIZE_PT)
        self.assertEqual(theme.scaled_size(1.25), round(theme.BASE_SIZE_PT * 1.25))
        self.assertEqual(theme.scaled_size(1.5), round(theme.BASE_SIZE_PT * 1.5))
        self.assertEqual(theme.scaled_size(0.1), theme.MIN_SIZE_PT)
        self.assertEqual(theme.scaled_size("abc"), theme.BASE_SIZE_PT)
        self.assertEqual(theme.row_height(1.0), theme.TREEVIEW_ROW_HEIGHT)
        self.assertEqual(theme.row_height(1.5), round(theme.TREEVIEW_ROW_HEIGHT * 1.5))


class TestApplyTheme(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.update()

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def font_size(self, name):
        return int(self.root.tk.call("font", "actual", name, "-size"))

    def test_apply_theme_does_not_raise(self):
        theme.apply_theme(self.root, "dark", 1.0)
        self.assertIsNone(theme.last_error, theme.last_error)
        self.assertIn(theme.current_ttk_theme(), ("clam", "alt", "default"))
        self.assertEqual(
            self.root.cget("background").lower(),
            theme.PALETTES["dark"]["window"].lower(),
        )

    def test_apply_theme_unknown_name_uses_light(self):
        theme.apply_theme(self.root, "未知主题", 1.0)
        self.assertIsNone(theme.last_error, theme.last_error)
        self.assertEqual(
            self.root.cget("background").lower(),
            theme.PALETTES["light"]["window"].lower(),
        )

    def test_named_fonts_follow_font_scale(self):
        theme.apply_theme(self.root, "light", 1.0)
        self.assertEqual(self.font_size("TinyBody"), theme.scaled_size(1.0))
        self.assertEqual(self.font_size("TinySmall"), theme.scaled_size(1.0) - 1)
        self.assertEqual(self.font_size("TinyTitle"), theme.scaled_size(1.0) + 2)
        style = ttk.Style(self.root)
        self.assertEqual(
            int(style.lookup("Treeview", "rowheight")), theme.row_height(1.0)
        )

        theme.set_font_scale(self.root, 1.25)
        self.assertIsNone(theme.last_error, theme.last_error)
        self.assertEqual(self.font_size("TinyBody"), theme.scaled_size(1.25))
        self.assertEqual(
            int(style.lookup("Treeview", "rowheight")), theme.row_height(1.25)
        )

        theme.set_font_scale(self.root, 1.5)
        self.assertEqual(self.font_size("TinyBody"), theme.scaled_size(1.5))
        self.assertEqual(self.font_size("TkDefaultFont"), theme.scaled_size(1.5))
        self.assertEqual(
            int(style.lookup("Treeview", "rowheight")), theme.row_height(1.5)
        )

    def test_tracked_classic_widgets_follow_palette(self):
        listbox = tk.Listbox(self.root)
        text = tk.Text(self.root)
        canvas = tk.Canvas(self.root)
        menu = tk.Menu(self.root)
        for widget, role in (
            (listbox, "list"),
            (text, "text"),
            (canvas, "canvas"),
            (menu, "body"),
        ):
            theme.track(widget, role)

        theme.apply_theme(self.root, "dark", 1.0)
        dark = theme.palette("dark")
        self.assertEqual(listbox.cget("background").lower(), dark["row_even"].lower())
        self.assertEqual(listbox.cget("foreground").lower(), dark["text"].lower())
        self.assertEqual(
            listbox.cget("selectbackground").lower(), dark["select_bg"].lower()
        )
        self.assertEqual(text.cget("background").lower(), dark["row_even"].lower())
        self.assertEqual(text.cget("insertbackground").lower(), dark["text"].lower())
        self.assertEqual(canvas.cget("background").lower(), dark["canvas_bg"].lower())
        self.assertEqual(str(menu.cget("background")).lower(), dark["panel"].lower())

        # 取消登记后不再跟随主题
        theme.untrack(listbox)
        theme.apply_theme(self.root, "light", 1.0)
        light = theme.palette("light")
        self.assertEqual(listbox.cget("background").lower(), dark["row_even"].lower())
        self.assertEqual(text.cget("background").lower(), light["row_even"].lower())
        self.assertEqual(canvas.cget("background").lower(), light["canvas_bg"].lower())

    def test_destroyed_widget_does_not_break_apply_theme(self):
        listbox = tk.Listbox(self.root)
        theme.track(listbox, "list")
        listbox.destroy()
        theme.apply_theme(self.root, "light", 1.0)
        self.assertIsNone(theme.last_error, theme.last_error)

    def test_styles_are_configured(self):
        theme.apply_theme(self.root, "dark", 1.0)
        dark = theme.palette("dark")
        style = ttk.Style(self.root)
        self.assertEqual(style.lookup("TButton", "background").lower(), dark["panel"].lower())
        self.assertEqual(
            style.lookup("Primary.TButton", "background").lower(), dark["primary"].lower()
        )
        self.assertEqual(
            style.lookup("Danger.TButton", "background").lower(), dark["danger"].lower()
        )
        self.assertEqual(
            style.lookup("Treeview", "background").lower(), dark["row_even"].lower()
        )
        self.assertEqual(
            style.lookup("BannerBusy.TFrame", "background").lower(),
            dark["banner_busy"].lower(),
        )


if __name__ == "__main__":
    unittest.main()
