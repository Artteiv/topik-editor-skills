#!/usr/bin/env bash
# Cài skill topik-exam-upload trên macOS (hoặc Linux) và lưu TOPIK_API_TOKEN
# vào ~/.config/topik/agent.env (quyền 600), nạp từ ~/.zshenv (mọi lần chạy zsh, kể cả agent chạy zsh -lc).
# Địa chỉ API không cần đặt: skill đọc ở /api-config.json của web.
# Chạy trong repo: bash install.sh [claude|codex|both] [--update]
# Chạy từ GitHub: bash <(curl -fsSL https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.sh)
# --update: không hỏi gì (agent chạy được), thay skill ở chỗ đã cài, giữ token.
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

if $update && [ -z "$agent" ]; then
  # Cập nhật đúng nơi đã cài
  has_claude=false; has_codex=false
  [ -d "$HOME/.claude/skills/topik-exam-upload" ] && has_claude=true
  [ -d "$HOME/.agents/skills/topik-exam-upload" ] && has_codex=true
  if $has_claude && $has_codex; then agent=both
  elif $has_claude; then agent=claude
  elif $has_codex; then agent=codex; fi
  [ -n "$agent" ] || { echo "Chưa cài skill ở ~/.claude/skills hay ~/.agents/skills. Chạy lệnh cài không có --update." >&2; exit 1; }
fi
if [ -z "$agent" ]; then
  echo "Cài cho agent nào?"
  echo "  1. Claude Code"
  echo "  2. Codex"
  echo "  3. Cả hai"
  read -r -p "Chọn 1, 2 hoặc 3: " choice
  case $choice in 1) agent=claude ;; 2) agent=codex ;; 3) agent=both ;; esac
fi
case $agent in
  claude) targets=("$HOME/.claude/skills") ;;
  codex) targets=("$HOME/.agents/skills") ;;
  both) targets=("$HOME/.claude/skills" "$HOME/.agents/skills") ;;
  *) echo "Lựa chọn không hợp lệ." >&2; exit 1 ;;
esac

for dir in "${targets[@]}"; do
  mkdir -p "$dir"
  rm -rf "$dir/topik-exam-upload"  # thay bản cũ bằng bản mới
  cp -R "$skill" "$dir/"
  echo "Đã chép skill vào $dir/topik-exam-upload"
done

env_file="$HOME/.config/topik/agent.env"
if $update; then
  [ -f "$env_file" ] && echo "Giữ token ở $env_file" || echo "Cảnh báo: chưa có $env_file. Chạy lệnh cài không có --update để nhập token." >&2
else
  old_token=""
  [ -f "$env_file" ] && old_token=$(set +u; . "$env_file"; echo "${TOPIK_API_TOKEN:-}")
  read -r -s -p "Token API (tpk_..., không hiện khi gõ; Enter để giữ token cũ): " token; echo
  token=${token:-$old_token}
  [ -n "$token" ] || { echo "Chưa có token." >&2; exit 1; }
  case "$token" in *"'"*) echo "Token không được chứa dấu nháy đơn." >&2; exit 1 ;; esac
  mkdir -p "$(dirname "$env_file")"
  umask 077
  # Không ghi TOPIK_API_URL: địa chỉ cũ còn lại sẽ thành sai khi server đổi
  printf "export TOPIK_API_TOKEN='%s'\n" "$token" >"$env_file"
  chmod 600 "$env_file"
  echo "Đã lưu TOPIK_API_TOKEN vào $env_file"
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

echo
if $update; then
  echo "Đã cập nhật. Skill mới có hiệu lực từ phiên agent mới."
else
  echo "Xong. Mở terminal mới (hoặc chạy: . $env_file) và mở lại ứng dụng Claude/Codex để nhận biến."
fi
