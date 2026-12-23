# tiny+ 打包脚本：把 src\main.py 用 PyInstaller 5.13.2 打成单文件 dist\tiny+.exe
# 打包前会把《宏工具使用说明书-草稿.md》复制为 build\manual.md，并通过 --add-data 打进 exe；
# 同时清理旧的 dist\macro.exe，避免遗留旧名产物。
#
# 用法一（本机 Docker + Wine 兼容环境，开发机推荐）：
#   前置条件：Docker Desktop 已启动，已构建镜像 macro-win7-env（见 env\Dockerfile / pwsh env\env.ps1 build）。
#   pwsh build.ps1 -UseDocker
#   等价于调用 env\env.ps1 build-exe：在容器内用 Wine Python 3.8.6 x64 执行 PyInstaller，
#   同样会复制说明书到 build\manual.md、使用 --add-data 并清理旧 dist\macro.exe。
#
# 用法二（联网的 Windows 构建机，目标：Win7 64 位内网机使用的正式产物）：
#   前置条件：
#     1. 已安装 64 位 Python 3.8.6，且能访问阿里云 PyPI 镜像（https://mirrors.aliyun.com/pypi/simple/）；
#     2. 可用 py 启动器（py -3.8）或通过 -Python 指定 python.exe 路径；
#     3. 脚本会在项目根目录创建/复用 venv 虚拟环境，并安装 "pip==24.0" "pyinstaller==5.13.2"。
#   pwsh build.ps1            （Windows PowerShell 5.1 也可运行）
#   pwsh build.ps1 -Python 'C:\Python38\python.exe'
#   pwsh build.ps1 -UacAdmin  （目标程序需要以管理员身份运行时才加 --uac-admin）
#
# 产物路径：dist\tiny+.exe（约 8–15 MB，已内置使用说明书 manual.md）；中间文件在 build\ 下（spec 与 work 目录）。
# 注意：PyInstaller 打包物常被杀软误报，内网分发前请按方案 v0.3.1 §9 处理白名单或改 --onedir / .pyz 备选。

#Requires -Version 5.1
param(
    [switch]$UseDocker,
    [string]$Python = '',
    [string]$VenvDir = 'venv',
    [switch]$UacAdmin
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

if ($UseDocker) {
    $envScript = Join-Path $Root 'env\env.ps1'
    if (-not (Test-Path $envScript)) {
        throw "找不到 $envScript"
    }
    Write-Host '使用 Docker 兼容环境打包（env\env.ps1 build-exe）...'
    & $envScript build-exe
    $code = $LASTEXITCODE
    if ($code -ne 0) { exit $code }
    $artifact = Join-Path $Root 'dist\tiny+.exe'
    if (Test-Path $artifact) {
        $size = (Get-Item $artifact).Length
        Write-Host ("打包完成：{0}（{1} 字节）" -f $artifact, $size)
    }
    exit 0
}

# ---------- 联网 Windows 构建机：venv + 阿里云源 PyInstaller ----------
function Find-BuildPython {
    if ($Python) {
        if (-not (Test-Path $Python)) { throw "指定的 Python 不存在：$Python" }
        return @{ Exe = $Python; Args = @() }
    }
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) {
        return @{ Exe = $launcher.Source; Args = @('-3.8') }
    }
    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCmd) {
        return @{ Exe = $pythonCmd.Source; Args = @() }
    }
    throw '找不到 Python 3.8。请安装 64 位 Python 3.8.6，或用 -Python 指定 python.exe 路径。'
}

function Assert-BuildPython($exe, $argsList, $label) {
    $probe = & $exe @argsList -c "import sys, struct; print('%d.%d' % sys.version_info[:2]); print(struct.calcsize('P') * 8)" 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $probe) {
        throw "$label 无法运行，请检查 Python 安装。"
    }
    $lines = @($probe | ForEach-Object { "$_".Trim() })
    $version = $lines[0]
    $bits = $lines[1]
    if ($version -ne '3.8' -or $bits -ne '64') {
        throw "$label 必须是 Python 3.8 64 位，当前为 $version / ${bits} 位。"
    }
}

$interpreter = Find-BuildPython
Assert-BuildPython $interpreter.Exe $interpreter.Args '系统 Python'

$venvPython = Join-Path $Root (Join-Path $VenvDir 'Scripts\python.exe')
if (-not (Test-Path $venvPython)) {
    Write-Host ("创建虚拟环境：{0}" -f $VenvDir)
    $venvArgs = @()
    $venvArgs += $interpreter.Args
    $venvArgs += @('-m', 'venv', $VenvDir)
    & $interpreter.Exe @venvArgs
    if ($LASTEXITCODE -ne 0) { throw '创建虚拟环境失败。' }
}
Assert-BuildPython $venvPython @() '虚拟环境 Python'

Write-Host '安装 PyInstaller 5.13.2（阿里云 PyPI 镜像）...'
& $venvPython -m pip install --disable-pip-version-check `
    -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com `
    'pip==24.0' 'pyinstaller==5.13.2'
if ($LASTEXITCODE -ne 0) { throw '安装 PyInstaller 失败，请检查网络或镜像配置。' }

$buildDir = Join-Path $Root 'build'
$distDir = Join-Path $Root 'dist'
New-Item -ItemType Directory -Force $buildDir, $distDir | Out-Null
# 说明书以 ASCII 文件名打进包内，避免命令行编码问题；开发时仍直接读 docs 下的说明书
$manualSource = Join-Path $Root 'docs\宏工具使用说明书-草稿.md'
if (-not (Test-Path -LiteralPath $manualSource)) {
    $manualSource = Join-Path $Root '宏工具使用说明书-草稿.md'
}
$manualFile = Join-Path $buildDir 'manual.md'
Copy-Item -LiteralPath $manualSource -Destination $manualFile -Force
$oldArtifact = Join-Path $distDir 'macro.exe'
if (Test-Path $oldArtifact) {
    Remove-Item -LiteralPath $oldArtifact -Force
}

# --specpath 指向 build\ 时，--add-data 源路径用绝对路径，避免相对于 spec 目录被再次拼接
$manualData = "${manualFile};."
$pyinstallerArgs = @(
    '-m', 'PyInstaller',
    '--onefile', '--noconsole', '--noupx',
    '--clean', '--noconfirm',
    '--name', 'tiny+',
    '--add-data', $manualData,
    '--distpath', 'dist',
    '--workpath', 'build\work',
    '--specpath', 'build'
)
if ($UacAdmin) {
    $pyinstallerArgs += '--uac-admin'
}
$pyinstallerArgs += 'src\main.py'

Write-Host '开始打包 src\main.py ...'
& $venvPython @pyinstallerArgs
$code = $LASTEXITCODE
if ($code -ne 0) { exit $code }

$artifact = Join-Path $Root 'dist\tiny+.exe'
if (-not (Test-Path $artifact)) {
    throw "打包命令已结束，但未找到产物 $artifact"
}
$size = (Get-Item $artifact).Length
Write-Host ("打包完成：{0}（{1} 字节）" -f $artifact, $size)
exit 0
