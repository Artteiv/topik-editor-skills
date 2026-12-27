# Cài bộ skill topik-exam-upload, topik-vocab-extraction và topik-exam-postprocess trên Windows và lưu môi trường mặc định (TOPIK_ENV), token từng
# môi trường (TOPIK_API_TOKEN_LOCAL, _DEV, _PRODUCTION) vào biến môi trường của tài khoản người dùng (còn nguyên sau khi khởi động lại).
# Địa chỉ API không cần đặt: skill đọc ở /api-config.json của web.
# Chạy từ GitHub (trong PowerShell): iex ((irm https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.ps1) -replace '^\uFEFF')
# Chạy trong repo: bấm đúp install.cmd, hoặc: powershell -ExecutionPolicy Bypass -File install.ps1 [-Agent claude|codex|agy|both|all] [-Update]
# -Update: không hỏi gì (agent chạy được), thay skill ở mọi đích đã cài, giữ token và môi trường. Từ GitHub:
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.ps1) -replace '^\uFEFF')) -Update
param([ValidateSet('claude', 'codex', 'agy', 'both', 'all')][string]$Agent, [switch]$Update)
$ErrorActionPreference = 'Stop'

$skill = if ($PSScriptRoot) { Join-Path $PSScriptRoot 'skills\topik-exam-upload' } else { '' }
if (-not $skill -or -not (Test-Path $skill)) {
    # Chạy từ GitHub (lệnh iex ở trên): không có repo cạnh script, tải bản mới nhất của main.
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("topik-skill-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $tmp | Out-Null
    Write-Host 'Đang tải skill từ GitHub...'
    Invoke-WebRequest -UseBasicParsing 'https://codeload.github.com/Artteiv/topik-editor-skills/zip/main' -OutFile "$tmp\repo.zip"
    Expand-Archive "$tmp\repo.zip" $tmp
    $skill = "$tmp\topik-editor-skills-main\skills\topik-exam-upload"
    if (-not (Test-Path $skill)) { throw 'Tải về không thấy thư mục skill.' }
}

$targets = @()
if ($Update -and -not $Agent) {
    # Cập nhật mọi thư mục đích đã có (Claude, Codex, và ~\.gemini\config\skills của agy khi tồn tại)
    if (Test-Path (Join-Path $HOME '.claude\skills\topik-exam-upload')) { $targets += Join-Path $HOME '.claude\skills' }
    if (Test-Path (Join-Path $HOME '.agents\skills\topik-exam-upload')) { $targets += Join-Path $HOME '.agents\skills' }
    if (Test-Path (Join-Path $HOME '.gemini\config\skills')) { $targets += Join-Path $HOME '.gemini\config\skills' }
    if ($targets.Count -eq 0) {
        throw 'Chưa cài skill ở ~\.claude\skills, ~\.agents\skills hay ~\.gemini\config\skills. Chạy lệnh cài không có -Update.'
    }
} else {
    if (-not $Agent) {
        Write-Host 'Cài cho agent nào?'
        Write-Host '  1. Claude Code (~/.claude/skills)'
        Write-Host '  2. Codex (~/.agents/skills)'
        Write-Host '  3. Antigravity / agy (~/.gemini/config/skills)'
        Write-Host '  4. Claude + Codex (both)'
        Write-Host '  5. Tất cả (all)'
        $Agent = @{ '1' = 'claude'; '2' = 'codex'; '3' = 'agy'; '4' = 'both'; '5' = 'all' }[(Read-Host 'Chọn 1–5')]
        if (-not $Agent) { throw 'Lựa chọn không hợp lệ.' }
    }
    if ($Agent -in 'claude', 'both', 'all') { $targets += Join-Path $HOME '.claude\skills' }
    if ($Agent -in 'codex', 'both', 'all') { $targets += Join-Path $HOME '.agents\skills' }
    if ($Agent -in 'agy', 'all') { $targets += Join-Path $HOME '.gemini\config\skills' }
}

# Ba skill dùng chung môi trường và token của topik-exam-upload: cài cạnh nhau.
foreach ($dir in $targets) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    foreach ($name in 'topik-exam-upload', 'topik-vocab-extraction', 'topik-exam-postprocess') {
        $dest = Join-Path $dir $name
        if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }  # thay bản cũ bằng bản mới
        Copy-Item -Recurse (Join-Path (Split-Path $skill) $name) $dest
        Write-Host "Đã chép skill vào $dest"
    }
}

$envs = 'local', 'dev', 'production'
function Get-Saved($name) { [Environment]::GetEnvironmentVariable($name, 'User') }
if ($Update) {
    if ((Get-Saved 'TOPIK_ENV') -or (Get-Saved 'TOPIK_API_TOKEN')) { Write-Host 'Giữ token và môi trường đã lưu.' }
    else { Write-Warning 'Chưa có token. Chạy lệnh cài không có -Update để nhập token.' }
} else {
    $oldEnv = Get-Saved 'TOPIK_ENV'; if (-not $oldEnv) { $oldEnv = 'dev' }
    $defaultEnv = (Read-Host "Môi trường mặc định (local, dev, production) [Enter để giữ $oldEnv]").Trim()
    if (-not $defaultEnv) { $defaultEnv = $oldEnv }
    if ($defaultEnv -notin $envs) { throw 'Môi trường phải là local, dev hoặc production.' }

    Write-Host 'Token API của từng môi trường (tpk_..., không hiện khi gõ). Enter để giữ token cũ, hoặc bỏ qua môi trường không dùng.'
    $tokens = @{}
    foreach ($e in $envs) {
        $name = 'TOPIK_API_TOKEN_' + $e.ToUpper()
        $old = Get-Saved $name
        # Bản cài cũ chỉ có một TOPIK_API_TOKEN: coi là token của môi trường mặc định
        if (-not $old -and $e -eq $defaultEnv) { $old = Get-Saved 'TOPIK_API_TOKEN' }
        $hint = if ($old) { 'giữ token cũ' } else { 'bỏ qua' }
        $secure = Read-Host "  $e [Enter để $hint]" -AsSecureString
        $token = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)).Trim()
        if (-not $token) { $token = $old }
        if ($token) { $tokens[$name] = $token }
    }
    if ($tokens.Count -eq 0) { throw 'Chưa có token nào.' }

    # Phạm vi User: lưu trong registry của tài khoản, không cần quyền admin.
    [Environment]::SetEnvironmentVariable('TOPIK_ENV', $defaultEnv, 'User')
    foreach ($name in $tokens.Keys) { [Environment]::SetEnvironmentVariable($name, $tokens[$name], 'User') }
    # Biến của bản cài cũ: địa chỉ cũ sẽ thành sai khi server đổi
    [Environment]::SetEnvironmentVariable('TOPIK_API_URL', $null, 'User')
    [Environment]::SetEnvironmentVariable('TOPIK_API_TOKEN', $null, 'User')
    Write-Host "Đã lưu môi trường mặc định $defaultEnv và token cho tài khoản này."
}

# Chạy thử thay vì Get-Command: Windows có sẵn python3.exe giả (mở Store) khi chưa cài Python.
function Test-Python {
    try { & python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>$null; return $LASTEXITCODE -eq 0 } catch { return $false }
}
if (-not (Test-Python)) {
    Write-Host 'Chưa có python3 bản 3.10 trở lên (skill cần lệnh này).'
    if ($Update) {
        Write-Warning 'Chưa gọi được python3 bản 3.10+. Chạy lệnh cài không có -Update để cài Python.'
    } elseif (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Warning 'Không có winget. Cài Python 3.12 từ Microsoft Store (bản Store có lệnh python3), rồi chạy: python3 --version'
    } elseif ((Read-Host 'Cài Python 3.12 từ Microsoft Store bằng winget? (Y/n)') -notmatch '^[nN]') {
        # Bản Store có lệnh python3; bản python.org chỉ có python và py.
        winget install --id 9NCVDN91XZQP -e --source msstore --accept-package-agreements --accept-source-agreements
        if (Test-Python) { Write-Host 'Đã cài Python.' } else { Write-Warning 'Cài xong nhưng chưa gọi được python3. Mở terminal mới rồi chạy: python3 --version' }
    }
}

# Cắt ảnh và nghe file nghe chạy trong môi trường riêng, dựng bằng uv.
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host 'Chưa có uv (skill cần để cắt ảnh và nghe file nghe).'
    if ($Update -or -not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Warning 'Cài uv theo https://docs.astral.sh/uv/getting-started/installation/'
    } elseif ((Read-Host 'Cài uv bằng winget? (Y/n)') -notmatch '^[nN]') {
        winget install --id=astral-sh.uv -e --accept-package-agreements --accept-source-agreements
    }
}

Write-Host ''
if ($Update) { Write-Host 'Đã cập nhật. Skill mới có hiệu lực từ phiên agent mới.' }
else { Write-Host 'Xong. Đóng hẳn rồi mở lại terminal và ứng dụng Claude/Codex để chúng nhận biến mới.' }
