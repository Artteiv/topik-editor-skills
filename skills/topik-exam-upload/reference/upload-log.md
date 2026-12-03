# Mẫu `upload-log.md`

Đặt ở thư mục đề. Bạn viết các mục dưới đây. Script nối thêm dòng `` - <giờ> `METHOD path` → status `` mỗi lần ghi dữ liệu (khi lệnh chạy ở thư mục đề, hoặc đã đặt `TOPIK_UPLOAD_LOG`). Không chép nội dung đề vào đây.

~~~markdown
# Tải đề: HOT TOPIK ĐỎ 2020 – Đề 01

- Môi trường: dev (`https://topikcohieu.duckdns.org`)
- Đề: `<exam id>`, TOPIK II, bản nháp
- File: exam.pdf → `<media id>`; listening.mp3 → `<media id>`; answers-transcripts.pdf → `<media id>`
- Gắn PDF đề: job `<id>`
- Gửi JSON đề: Nghe 1–50 job `<id>`, Viết 51–54 job `<id>`, Đọc 1–50 job `<id>` (tóm tắt `summary` của từng job)
- Gửi JSON cuốn giải: job `<id>`, 5 cụm trang, đáp án 100, lời thoại 50, lời giải 104, thiếu: không
- Gemini: không dùng (hoặc: dùng cho …, người dùng cho phép)

## Sửa sau khi gửi
- Đọc 19–20, đoạn văn: thêm một từ bị bỏ (trang 24)
- Đọc 42, phương án ②: sửa một từ (trang 35)

## Lỗi in đã sửa
- Đọc 14, phương án ③: ký hiệu lặp (trang 22)

## Cờ đã đóng
- ocr_mismatch, Nghe 30: kept, OCR đọc sai, ảnh cắt trang 9
- missing_underline, Đọc 42: kept, đã thêm gạch chân theo trang 35

## Tự quyết
- Lời giải tự viết: Đọc 3, 7, 12
- Bản dịch tự viết: Đọc 3 (`prompt`, `options`), Đọc 7–8 (`group.passage_text`)
- Chữ trong ảnh tự chép: Nghe 1–3, Viết 53

## Cần người xem
- Phiếu chấm Viết 53, 54: lấy từ đề in và sách giải (hoặc: tự soạn, không có sách giải), admin duyệt trước khi xuất bản
- Đọc 42: bảng đáp án ghi ②, lời giải cùng sách chọn ①
- Nhóm Đọc 44–45 bị từ chối hai lần (`unit_rejected`, lý do `<message>`): cần người nhập
- Đọc 37 vẫn trống sau khi gửi lại nhóm (trang 30): cần người nhập câu
- Chưa so được chữ với OCR (cờ `ocr_unavailable`): chạy lại nhập đề hoặc người xem

## Lệnh đã ghi dữ liệu
~~~
