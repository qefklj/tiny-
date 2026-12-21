# Win7 x64 + Python 3.8.6 兼容验证环境（Wine win7 模式 + Xvfb）
# 说明：不是真正的 Win7 内核，用于在无 Win7 机器时验证 API、打包与流程逻辑。
# 构建：docker build -t macro-win7-env -f env/Dockerfile env
FROM docker.m.daocloud.io/library/ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    WINEPREFIX=/opt/wineprefix \
    WINEARCH=win64 \
    WINEDEBUG=-all \
    WINEDLLOVERRIDES=mscoree,mshtml= \
    DISPLAY=:99

# Wine 9.0（Ubuntu 24.04 自带）、Xvfb 虚拟显示器、openbox 窗口管理器（让焦点/热键更接近真实桌面）
# Python 的 amd64 安装器外壳是 32 位，必须装 wine32（i386）才能在 win64 前缀里运行
RUN dpkg --add-architecture i386 \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        wine wine64 wine32:i386 xvfb openbox fonts-wine fonts-dejavu-core \
        ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

# 初始化 64 位 Wine 前缀，并把 Windows 版本设为 7（6.1.7601）
RUN xvfb-run -a sh -c 'wineboot --init; wineserver -w' \
    && xvfb-run -a sh -c 'wine reg add "HKCU\Software\Wine" /v Version /t REG_SZ /d win7 /f; wineserver -w' \
    && xvfb-run -a wine cmd /c ver

# 安装 Windows 版 Python 3.8.6（64 位，默认包含 tkinter/pip）
# python.org 在本机网络超时，改用阿里云镜像（内容与官网一致）
ARG PYTHON_INSTALLER_URL=https://mirrors.aliyun.com/python-release/windows/python-3.8.6-amd64.exe
RUN curl -fsSL --connect-timeout 20 --retry 3 -o /tmp/python-setup.exe "${PYTHON_INSTALLER_URL}" \
    && xvfb-run -a sh -c 'wine /tmp/python-setup.exe /quiet InstallAllUsers=1 TargetDir=C:\Python38 Include_launcher=0 Include_test=0 Include_doc=0 AssociateFiles=0 Shortcuts=0; wineserver -w' \
    && rm /tmp/python-setup.exe \
    && xvfb-run -a wine 'C:\Python38\python.exe' -c "import sys, tkinter; print(sys.version); print('Tk', tkinter.TkVersion)"

# 安装与方案一致的 PyInstaller 版本
RUN xvfb-run -a sh -c 'wine "C:\Python38\python.exe" -m pip install --no-cache-dir --disable-pip-version-check -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com "pip==24.0" "pyinstaller==5.13.2"; wineserver -w' \
    && xvfb-run -a wine 'C:\Python38\python.exe' -c "import PyInstaller; print('PyInstaller', PyInstaller.__version__)"

# 录制端到端测试用：通过 X11 发送非注入输入事件
RUN apt-get update \
    && apt-get install -y --no-install-recommends xdotool \
    && rm -rf /var/lib/apt/lists/*

COPY probe/ /opt/probe/
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["wine", "C:\\Python38\\python.exe", "Z:\\opt\\probe\\m0_probe.py"]
