# tiny+ Win7 兼容环境（Docker + Wine）操作脚本
# 用法：pwsh env\env.ps1 build | probe | test [-Filter 模块名前缀] | run | build-exe | shell | stop | status
param(
    [ValidateSet('build', 'probe', 'test', 'run', 'build-exe', 'shell', 'stop', 'status')]
    [string]$Action = 'probe',
    [string]$Filter = ''
)

$ErrorActionPreference = 'Stop'
$EnvDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$WorkspaceRoot = Split-Path -Parent $EnvDir
$Image = 'macro-win7-env'
$DockerDesktop = 'C:\Users\98493\AppData\Local\Programs\DockerDesktop\Docker Desktop.exe'

function Test-DockerReady {
    $version = docker info --format '{{.ServerVersion}}' 2>$null
    return ($LASTEXITCODE -eq 0 -and $version)
}

function Confirm-Docker {
    if (Test-DockerReady) { return }
    if (Test-Path $DockerDesktop) {
        Write-Host '启动 Docker Desktop ...'
        Start-Process $DockerDesktop
        $deadline = (Get-Date).AddSeconds(240)
        while ((Get-Date) -lt $deadline) {
            Start-Sleep -Seconds 3
            if (Test-DockerReady) { return }
        }
    }
    throw 'Docker 守护进程不可用，请先手动启动 Docker Desktop'
}

function Confirm-Image {
    Confirm-Docker
    docker image inspect $Image *> $null
    if ($LASTEXITCODE -ne 0) { Invoke-Build }
}

function Invoke-Build {
    docker build -t $Image -f (Join-Path $EnvDir 'Dockerfile') $EnvDir
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

switch ($Action) {
    'status' {
        if (Test-DockerReady) {
            "Docker 已就绪: $(docker info --format '{{.ServerVersion}}')"
        } else {
            'Docker 未运行'
        }
    }
    'build' {
        Confirm-Docker
        Invoke-Build
    }
    'probe' {
        Confirm-Image
        docker run --rm $Image
        exit $LASTEXITCODE
    }
    'test' {
        Confirm-Image
        $pattern = if ($Filter) { "${Filter}*.py" } else { 'test_*.py' }
        docker run --rm -e LANG=C.UTF-8 -v "${WorkspaceRoot}:/work" -w /work $Image `
            wine 'C:\Python38\python.exe' -m unittest discover -s 'Z:\work\tests' -p $pattern -v
        $code = $LASTEXITCODE
        if ($code -ne 0) { exit $code }
        # 全量测试时追加录制端到端脚本（真实 X11 事件）
        if (-not $Filter -and (Test-Path (Join-Path $WorkspaceRoot 'tests\recorder_e2e.sh'))) {
            docker run --rm -e LANG=C.UTF-8 -v "${WorkspaceRoot}:/work" -w /work $Image sh /work/tests/recorder_e2e.sh
            exit $LASTEXITCODE
        }
        exit 0
    }
    'run' {
        Confirm-Image
        docker run --rm -e LANG=C.UTF-8 -v "${WorkspaceRoot}:/work" -w /work $Image `
            wine 'C:\Python38\python.exe' 'Z:\work\src\main.py'
        exit $LASTEXITCODE
    }
    'build-exe' {
        Confirm-Image
        New-Item -ItemType Directory -Force (Join-Path $WorkspaceRoot 'dist'), (Join-Path $WorkspaceRoot 'build') | Out-Null
        # 说明书以 ASCII 文件名打进包内，避免 Wine 中文文件名/编码问题；开发时仍直接读 docs 下的说明书
        $manualSource = Join-Path $WorkspaceRoot 'docs\宏工具使用说明书-草稿.md'
        if (-not (Test-Path -LiteralPath $manualSource)) {
            $manualSource = Join-Path $WorkspaceRoot '宏工具使用说明书-草稿.md'
        }
        Copy-Item -LiteralPath $manualSource -Destination (Join-Path $WorkspaceRoot 'build\manual.md') -Force
        if (Test-Path (Join-Path $WorkspaceRoot 'dist\macro.exe')) {
            Remove-Item -LiteralPath (Join-Path $WorkspaceRoot 'dist\macro.exe') -Force
        }
        docker run --rm -e LANG=C.UTF-8 -v "${WorkspaceRoot}:/work" -w /work $Image `
            wine 'C:\Python38\python.exe' -m PyInstaller --onefile --noconsole --noupx --clean --noconfirm `
                --name 'tiny+' --add-data 'Z:\work\build\manual.md;.' `
                --distpath 'Z:\work\dist' --workpath 'Z:\work\build\work' --specpath 'Z:\work\build' `
                'Z:\work\src\main.py'
        exit $LASTEXITCODE
    }
    'shell' {
        Confirm-Docker
        docker run --rm -it -v "${WorkspaceRoot}:/work" -w /work $Image sh
    }
    'stop' {
        if (Test-DockerReady) {
            $ids = docker ps -aq --filter "ancestor=$Image" 2>$null
            if ($ids) { docker rm -f $ids | Out-Null }
        }
        '已清理宏工具环境容器'
    }
}
