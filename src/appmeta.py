# -*- coding: utf-8 -*-
"""程序显示名与版本号（界面标题等共用）。"""
APP_NAME = "tiny+"
APP_VERSION = "0.5.1"


def window_title() -> str:
    """主窗口标题。"""
    return APP_NAME


def help_title() -> str:
    """帮助窗口标题。"""
    return "%s 使用说明（v%s）" % (APP_NAME, APP_VERSION)
