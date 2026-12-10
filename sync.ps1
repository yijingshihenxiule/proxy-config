param(
    [string]$Message = ""
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "=== 1. 构建并校验所有规则产物 (build.py) ===" -ForegroundColor Cyan
python build.py
if ($LASTEXITCODE -ne 0) {
    throw "build.py 执行失败，已中止同步。"
}

Write-Host "`n=== 2. 检查 Git 变更 ===" -ForegroundColor Cyan
git status -s
$changes = git status --porcelain
if (-not $changes) {
    Write-Host "没有任何文件变更，无需提交。" -ForegroundColor Yellow
    exit 0
}

if (-not $Message) {
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm"
    $Message = "chore: update proxy rules ($ts)"
}

git add -A
git commit -m $Message

$remotes = git remote
if ($remotes) {
    Write-Host "`n=== 3. 推送到远程仓库 ===" -ForegroundColor Cyan
    git push
    Write-Host "同步完成！现在可以在各设备客户端点击更新订阅。" -ForegroundColor Green
} else {
    Write-Host "`n已本地提交版本记录，但尚未配置 Git 远程仓库 (git remote add origin ...)。" -ForegroundColor Yellow
}
