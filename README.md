# topik-exam-upload

Bộ 3 skill để agent (Claude Code, Codex, Antigravity / `agy`) đọc một đề luyện thi TOPIK từ thư mục PDF và MP3, cắt ảnh và kiểm file nghe ngay trên máy, rồi tải lên web luyện thi TOPIK qua API (PDF không được tải lên) và hoàn thiện trọn bước hậu kỳ (dựng lời thoại Nghe từ STT, bổ sung lời giải/bản dịch cho cả câu Viết 51–54, bóc từ và rà lọc bộ từ nháp). **Người xuất bản đề và bộ từ.**

## Cài

**Windows:** mở PowerShell, chạy một lệnh:

```powershell
iex ((irm https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.ps1) -replace '^\uFEFF')
```

Trong repo thì bấm đúp `install.cmd`. Script hỏi cài cho Claude Code (`claude`), Codex (`codex`), Antigravity (`agy`), Claude + Codex (`both`) hay tất cả (`all`), chép đủ 3 skill, rồi hỏi môi trường mặc định và token của từng môi trường, lưu thành biến môi trường của tài khoản (còn sau khi khởi động lại). Chạy lại script để thêm hay đổi token: Enter để giữ token cũ. Xong thì mở lại terminal và ứng dụng agent.

**macOS, Linux:** chạy một lệnh, không cần tải repo:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.sh)
```

Trong repo thì chạy `bash install.sh [claude|codex|agy|both|all]`. Script làm như bản Windows; biến lưu ở `~/.config/topik/agent.env` (quyền 600), nạp từ `~/.zshenv` (và `~/.bashrc` nếu có). Xong thì mở terminal mới.

**Cài tay:** chép 3 thư mục skill vào nơi agent đọc skill:

```bash
# Claude Code
cp -R skills/topik-exam-upload skills/topik-vocab-extraction skills/topik-exam-postprocess ~/.claude/skills/
# Codex (và agent khác đọc ~/.agents/skills)
cp -R skills/topik-exam-upload skills/topik-vocab-extraction skills/topik-exam-postprocess ~/.agents/skills/
# Antigravity / agy CLI
cp -R skills/topik-exam-upload skills/topik-vocab-extraction skills/topik-exam-postprocess ~/.gemini/config/skills/
```

Cần Python 3.10 trở lên để gọi API. Cắt ảnh và xử lý file nghe cần thêm một môi trường riêng, dựng một lần cho mỗi máy:

1. Cài [uv](https://docs.astral.sh/uv/getting-started/installation/) (macOS: `brew install uv`; Windows: `winget install --id=astral-sh.uv -e`).
2. Chạy `python3 <thư mục skill>/topik-exam-upload/scripts/topik.py setup`, hoặc để agent tự chạy. Tải khoảng 2 GB (thư viện và mô hình nghe Whisper) vào `~/.local/share/topik/`. Chạy lại không tải lại. Kiểm bằng `topik.py doctor`.

Máy Mac chip Apple nghe một phần Nghe chừng 5 phút. Máy khác dùng CPU nên chậm hơn.

**Codex:** sandbox mặc định của Codex chặn mạng, nên lệnh gọi API bị chặn hoặc phải bấm duyệt từng lần. Để agent tự chạy tới khi xong, thêm vào `~/.codex/config.toml` (Windows: `%USERPROFILE%\.codex\config.toml`) rồi mở lại Codex:

```toml
[sandbox_workspace_write]
network_access = true
```

Sandbox của Codex chỉ cho ghi file trong thư mục đang làm việc, nên **mở Codex ở thư mục đề** (ảnh trang, `upload-log.md` nằm ở đó). Codex đọc skill ở `~/.agents/skills`. Lệnh của skill tự đọc `~/.config/topik/agent.env` nếu Codex không nạp biến môi trường. Kiểm đã nhận skill và biến: hỏi Codex "chạy `python3 ~/.agents/skills/topik-exam-upload/scripts/topik.py whoami`", phải ra `"role": "editor"` và đúng `"env"`.

## Cấu hình

Skill tải đề lên một trong ba môi trường, mỗi môi trường một token (token của DB nào chỉ dùng được ở DB đó):

| Môi trường | Địa chỉ API | Token |
|---|---|---|
| `local` | `http://localhost:3847` (đổi bằng `TOPIK_API_URL_LOCAL`) | `TOPIK_API_TOKEN_LOCAL` |
| `dev` | đọc ở `https://topik-web.artteiv.workers.dev/api-config.json` | `TOPIK_API_TOKEN_DEV` |
| `production` | chưa có tên miền: đặt `TOPIK_WEB_URL_PRODUCTION` (web có `/api-config.json`) hoặc `TOPIK_API_URL_PRODUCTION` | `TOPIK_API_TOKEN_PRODUCTION` |

Admin tạo token cho tài khoản editor ở trang Token API của web admin **trên đúng môi trường đó**, rồi người tải đề chạy lại lệnh cài và dán token vào môi trường tương ứng. Token không xuất bản, ẩn hay xoá được đề.

`TOPIK_ENV` là môi trường mặc định (lệnh cài hỏi; không đặt thì `dev`). Muốn tải lên môi trường khác thì nói với agent, ví dụ "tải lên local". Agent gắn thư mục đề với một môi trường (`.upload/env`), nên một đề không bị tải lẫn hai nơi. Biến thêm tay (`TOPIK_WEB_URL_PRODUCTION`...) đặt trong `~/.config/topik/agent.env` (macOS, Linux) hoặc biến môi trường của tài khoản (Windows); lệnh cài giữ nguyên chúng.

Bản cài cũ chỉ có `TOPIK_API_TOKEN`: script vẫn dùng nó khi môi trường chưa có token riêng. Chạy lại lệnh cài thì nó thành token của môi trường mặc định.

## Cập nhật

Nói với agent "cập nhật skill tải đề". Skill có sẵn lệnh cập nhật: tải bản mới từ GitHub, thay skill ở chỗ đã cài, giữ token và môi trường mặc định. Tự chạy thì thêm `--update` (macOS, Linux) hoặc `-Update` (Windows) vào lệnh cài:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.sh) --update
```

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.ps1) -replace '^\uFEFF')) -Update
```

Bản cài trước ngày 03/12/2026 chưa có lệnh này trong skill: chạy tay một lần như trên.

## Dùng

Nói với agent, ví dụ: "Tải đề trong thư mục `~/Đề/hot-topik-2020/test-02` lên web, đây là HOT TOPIK đỏ 2020 Đề 02. Thiếu lời giải hay bản dịch thì tự viết. Tôi không trả lời được trong lúc bạn làm". Agent ghi mọi việc đã làm vào `upload-log.md` trong thư mục đề, rồi báo còn thiếu gì và đã tự quyết gì.

Tải riêng vài dạng câu vào kho (bộ câu luyện): "Tải câu Nghe 1–3 của đề trong thư mục này". Trộn đề: "Trộn ba đề 2020-01, 2020-02, 2020-03 thành ba đề mới".

## Thư mục

- `skills/topik-exam-upload/SKILL.md`: quy trình tải đề từ PDF và MP3.
- `skills/topik-vocab-extraction/SKILL.md`: bóc từ vựng của đề sau khi tải và lọc bộ từ nháp (`scripts/topik_vocab.py`).
- `skills/topik-exam-postprocess/SKILL.md`: quy trình hậu kỳ trọn gói cho đề đã có trên server (dựng `transcript` Nghe từ STT, điền `gaps` 51–54, bóc từ, rà lọc bộ từ nháp).
- `skills/topik-exam-upload/reference/`: route API, mẫu nhật ký.
- `skills/topik-exam-upload/scripts/topik.py`: mọi lệnh. Phần làm trên máy nằm ở các file cạnh nó: `pages.py` (ảnh trang, cắt ảnh), `audio_check.py` và `audio_place.py` (file nghe, mốc từng câu), `pack.py` (gói đề), `mix.py` (trộn đề), `push.py` (gửi gói).
- Test: `cd skills/topik-exam-upload/scripts && ~/.local/share/topik/venv/bin/python -m unittest`.
- `tests/`: kịch bản thử skill với agent.
