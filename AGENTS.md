# AGENTS.md

## 推送方法

- 仓库：`origin` = `git@github.com:qefklj/tiny-.git`（网页 https://github.com/qefklj/tiny-），主分支 `main`。
- 身份：`user.name = qefklj`；提交信息用 conventional commit（如 `feat(ui): …`）。
- 认证：仅用 SSH 密钥 `C:\Users\98493\.ssh\id_ed25519`（WSL 侧 `/home/dio/.ssh/id_ed25519`）。ssh-agent 可能未运行，推送失败时显式指定密钥；用 `~` 形式，不要用 `$HOME` 拼（反斜杠会被 ssh 吃掉），也不要依赖 `~/.ssh/config` 里的 Host 条目：
  ```powershell
  $env:GIT_SSH_COMMAND = "ssh -i ~/.ssh/id_ed25519 -o IdentitiesOnly=yes"
  git push
  ```
- remote 用 SSH 地址，不要用 HTTPS（会触发凭据交互）。
- 不入库（已在 `.gitignore`）：`build/`、`dist/`、`__pycache__/`、`macro.ini`、`macro.log`、`推送方法，仅供参考.txt`、`KB2999226/`。

## 环境约束

- 目标：Win7 64 位；源码只用 Python 3.8 标准库 + `ctypes` + `tkinter/ttk`，禁止第三方库。
- 权威环境：Docker 镜像 `macro-win7-env`（Ubuntu 24.04 + Wine 9.0 win7 模式 + Xvfb + Windows Python 3.8.6 x64 + PyInstaller + xdotool）。
  - 全量测试：`pwsh env\env.ps1 test`
  - 局部测试：`pwsh env\env.ps1 test -Filter <模块前缀>`（如 `test_ui_main`）
  - 打包：`pwsh env\env.ps1 build-exe` → `dist\tiny+.exe`
  - exe 烟测：`docker run --rm -e LANG=C.UTF-8 -v "E:\work\tiny+:/work" -w /work macro-win7-env sh /work/tests/exe_smoke.sh`
  - 清理容器：`pwsh env\env.ps1 stop`
- 本地 Windows Python 3.12 可快速跑单测（`python -m unittest discover -s tests -p "test_xxx.py"`），仅作预检，结果以 Docker + Wine 为准。
- 容器内访问中文文件名依赖 `LANG=C.UTF-8`；打包时说明书以 ASCII 名 `manual.md` 进入 exe。
- 禁止后台残留：结束前停项目容器并执行 `docker desktop stop`、`wsl --shutdown`。
- 改动功能后同步更新 `README.md`、`docs/宏工具使用说明书-草稿.md`、`docs/specs/00-接口契约.md`、`docs/验收报告.md`；设计以此前已确认的 `docs/specs/08-*.md` 为准。
- 不变量：动作流 JSON 字段与枚举值（英文）、`macro.ini` 既有键名、`macro.log` 格式、`.macro.json` 扩展名保持不变，只允许新增。
