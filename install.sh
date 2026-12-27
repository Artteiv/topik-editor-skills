#!/usr/bin/env bash
# Cài bộ skill topik-exam-upload, topik-vocab-extraction và topik-exam-postprocess trên macOS (hoặc Linux)
# và lưu môi trường mặc định (TOPIK_ENV), token từng môi trường (TOPIK_API_TOKEN_LOCAL, _DEV, _PRODUCTION)
# vào ~/.config/topik/agent.env (quyền 600), nạp từ ~/.zshenv (mọi lần chạy zsh, kể cả agent chạy zsh -lc).
# Địa chỉ API không cần đặt: skill đọc ở /api-config.json của web.
# Chạy trong repo: bash install.sh [claude|codex|agy|both|all] [--update]
# Chạy từ GitHub: bash <(curl -fsSL https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.sh)
# --update: không hỏi gì (agent chạy được), thay skill ở mọi đích đã cài, giữ token và môi trường.
#   bash <(curl -fsSL https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.sh) --update
set -euo pipefail

update=false; agent=""
for arg in "$@"; do
  case $arg in --update) update=true ;; *) agent=$arg ;; esac
done

here=$(cd "$(dirname "$0")" && pwd)
skill="$here/skills/topik-exam-upload"
if [ ! -d "$skill" ]; then
  # Chạy từ GitHub: không có repo cạnh script, tải bản mới nhất của main.
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
  echo "Đang tải skill từ GitHub..."
  curl -fsSL https://codeload.github.com/Artteiv/topik-editor-skills/tar.gz/main | tar -xz -C "$tmp"
  skill="$tmp/topik-editor-skills-main/skills/topik-exam-upload"
  [ -d "$skill" ] || { echo "Tải về không thấy thư mục skill." >&2; exit 1; }
fi

targets=()
if $update && [ -z "$agent" ]; then
  # Cập nhật mọi thư mục đích đã có (Claude, Codex, và ~/.gemini/config/skills của agy khi tồn tại)
  [ -d "$HOME/.claude/skills/topik-exam-upload" ] && targets+=("$HOME/.claude/skills")
  [ -d "$HOME/.agents/skills/topik-exam-upload" ] && targets+=("$HOME/.agents/skills")
  [ -d "$HOME/.gemini/config/skills" ] && targets+=("$HOME/.gemini/config/skills")
  [ "${#targets[@]}" -gt 0 ] || {
    echo "Chưa cài skill ở ~/.claude/skills, ~/.agents/skills hay ~/.gemini/config/skills. Chạy lệnh cài không có --update." >&2
    exit 1
  }
else
  if [ -z "$agent" ]; then
    echo "Cài cho agent nào?"
    echo "  1. Claude Code (~/.claude/skills)"
    echo "  2. Codex (~/.agents/skills)"
    echo "  3. Antigravity / agy (~/.gemini/config/skills)"
    echo "  4. Claude + Codex (both)"
    echo "  5. Tất cả (all)"
    read -r -p "Chọn 1–5: " choice
    case $choice in 1) agent=claude ;; 2) agent=codex ;; 3) agent=agy ;; 4) agent=both ;; 5) agent=all ;; esac
  fi
  case $agent in
    claude) targets=("$HOME/.claude/skills") ;;
    codex) targets=("$HOME/.agents/skills") ;;
    agy) targets=("$HOME/.gemini/config/skills") ;;
    both) targets=("$HOME/.claude/skills" "$HOME/.agents/skills") ;;
    all) targets=("$HOME/.claude/skills" "$HOME/.agents/skills" "$HOME/.gemini/config/skills") ;;
    *) echo "Lựa chọn không hợp lệ." >&2; exit 1 ;;
  esac
fi

# Ba skill dùng chung môi trường và token của topik-exam-upload: cài cạnh nhau.
for dir in "${targets[@]}"; do
  mkdir -p "$dir"
  for name in topik-exam-upload topik-vocab-extraction topik-exam-postprocess; do
    rm -rf "${dir:?}/$name"  # thay bản cũ bằng bản mới
    cp -R "$(dirname "$skill")/$name" "$dir/"
    echo "Đã chép skill vào $dir/$name"
  done
done

env_file="$HOME/.config/topik/agent.env"
envs="local dev production"
# Giá trị đang lưu, đọc trong subshell để không lẫn biến của script
saved() { [ -f "$env_file" ] && (set +u; . "$env_file"; eval "echo \"\${$1:-}\"") || true; }
if $update; then
  [ -f "$env_file" ] && echo "Giữ token ở $env_file" || echo "Cảnh báo: chưa có $env_file. Chạy lệnh cài không có --update để nhập token." >&2
else
  old_env=$(saved TOPIK_ENV); old_env=${old_env:-dev}
  read -r -p "Môi trường mặc định (local, dev, production) [Enter để giữ $old_env]: " default_env
  default_env=${default_env:-$old_env}
  case " $envs " in *" $default_env "*) ;; *) echo "Môi trường phải là local, dev hoặc production." >&2; exit 1 ;; esac

  echo "Token API của từng môi trường (tpk_..., không hiện khi gõ). Enter để giữ token cũ, hoặc bỏ qua môi trường không dùng."
  lines="export TOPIK_ENV='$default_env'"
  have_token=false
  for env in $envs; do
    name="TOPIK_API_TOKEN_$(echo "$env" | tr a-z A-Z)"
    old=$(saved "$name")
    # Bản cài cũ chỉ có một TOPIK_API_TOKEN: coi là token của môi trường mặc định
    [ -z "$old" ] && [ "$env" = "$default_env" ] && old=$(saved TOPIK_API_TOKEN)
    hint="bỏ qua"; [ -n "$old" ] && hint="giữ token cũ"
    read -r -s -p "  $env [Enter để $hint]: " token; echo
    token=${token:-$old}
    [ -n "$token" ] || continue
    case "$token" in *"'"*) echo "Token không được chứa dấu nháy đơn." >&2; exit 1 ;; esac
    lines="$lines
export $name='$token'"
    have_token=true
  done
  $have_token || { echo "Chưa có token nào." >&2; exit 1; }

  # Giữ cấu hình tự thêm (TOPIK_WEB_URL_PRODUCTION...), bỏ biến script quản lý và
  # TOPIK_API_URL, TOPIK_API_TOKEN của bản cài cũ (địa chỉ cũ sẽ thành sai khi server đổi)
  kept=""
  [ -f "$env_file" ] && kept=$(grep -E '^(export )?TOPIK_' "$env_file" |
    grep -vE '^(export )?TOPIK_(ENV|API_URL|API_TOKEN|API_TOKEN_(LOCAL|DEV|PRODUCTION))=' || true)
  mkdir -p "$(dirname "$env_file")"
  umask 077
  printf '%s\n' "$lines" ${kept:+"$kept"} >"$env_file"
  chmod 600 "$env_file"
  echo "Đã lưu môi trường mặc định $default_env và token vào $env_file"
fi

line='[ -f "$HOME/.config/topik/agent.env" ] && . "$HOME/.config/topik/agent.env"'
for rc in "$HOME/.zshenv" "$HOME/.bashrc"; do
  # .zshenv luôn được thêm (zsh là shell mặc định của macOS; .zshrc không được đọc khi agent chạy lệnh); .bashrc chỉ khi đã có sẵn.
  [ "$rc" = "$HOME/.bashrc" ] && [ ! -f "$rc" ] && continue
  grep -qF "$line" "$rc" 2>/dev/null || { printf '\n# topik-exam-upload\n%s\n' "$line" >>"$rc"; echo "Đã thêm dòng nạp biến vào $rc"; }
done

py_ok() { python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; }
if ! py_ok; then
  # python3 có sẵn của macOS là 3.9, skill cần 3.10 trở lên.
  echo "Chưa có python3 bản 3.10 trở lên (skill cần lệnh này)."
  if ! $update && command -v brew >/dev/null; then
    read -r -p "Cài Python bằng Homebrew? (Y/n): " ans
    case $ans in [nN]*) ;; *) brew install python && hash -r ;; esac
  fi
  py_ok && echo "Đã có Python $(python3 -V)." ||
    echo "Cảnh báo: chưa gọi được python3 bản 3.10+. Cài từ https://www.python.org/downloads/ rồi mở terminal mới, chạy: python3 --version" >&2
fi

# Cắt ảnh và nghe file nghe chạy trong môi trường riêng, dựng bằng uv.
if ! command -v uv >/dev/null; then
  echo "Chưa có uv (skill cần để cắt ảnh và nghe file nghe)."
  if ! $update && command -v brew >/dev/null; then
    read -r -p "Cài uv bằng Homebrew? (Y/n): " ans
    case $ans in [nN]*) ;; *) brew install uv && hash -r ;; esac
  fi
  command -v uv >/dev/null ||
    echo "Cảnh báo: chưa có uv. Cài theo https://docs.astral.sh/uv/getting-started/installation/" >&2
fi

echo
if $update; then
  echo "Đã cập nhật. Skill mới có hiệu lực từ phiên agent mới."
else
  echo "Xong. Mở terminal mới (hoặc chạy: . $env_file) và mở lại ứng dụng Claude/Codex để nhận biến."
fi
