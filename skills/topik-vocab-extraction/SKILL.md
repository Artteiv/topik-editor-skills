---
name: topik-vocab-extraction
description: Use when asked to extract, tag or label the vocabulary (bóc từ, bóc tách từ vựng, gắn nhãn từ) of a TOPIK exam already uploaded to the TOPIK practice website, usually right after topik-exam-upload, or to resume or check such a run.
---

# Bóc từ vựng của đề TOPIK qua API

Bóc từ là bước hậu kỳ của lần tải đề: làm ngay trên đề nháp, không chờ xuất bản. **Bạn gắn nhãn từng chữ** của đề (chữ người học bấm đúp được) với từ gốc và nghĩa tiếng Việt theo câu; server tra kho từ, kiểm và ghi. Sau đó server chọn từ đáng học vào bộ từ nháp của đề. **Xuất bản bộ từ do người làm**: token bị từ chối (`403 api_token_not_allowed`), đừng thử.

Cần skill `topik-exam-upload` cài cạnh skill này: script dùng môi trường, token của nó. Đứng ở thư mục đề (đã `topik use <môi trường>`). Lệnh dưới đây là `python3 <skill>/scripts/topik_vocab.py …` (gọi tắt `vocab`), `<skill>` là thư mục chứa file này. File trung gian ở `.topik-vocab/<examId>/`. File bạn viết (`pass1.txt`, `pass2.txt`) tạo bằng công cụ ghi file, đừng tạo bằng shell: trên Windows shell làm chữ Hàn thành `?`.

## Quy trình

1. `vocab start <examId>`: mở lượt. Báo `vocab_extraction_running` thì đề đang có lượt khác chạy: `vocab status <examId>`, chờ hoặc báo người dùng. Lượt agent không gửi gì 30 phút thì tự bỏ, `start` lại được.
2. Lặp tới khi `batch` báo `0 units`:
   1. `vocab batch <examId>`: in chữ của tối đa 35 câu (`## U1 …`), dòng `words:` là các chữ phải gắn nhãn.
   2. **Lượt 1**: viết `pass1.txt`, mỗi câu một khối `## U<n>`, mỗi chữ của dòng `words:` một dòng:
      ```
      ## U1
      학교에 | 학교 | noun |
      갔어요 | 가다 | verb | kw
      ```
      - Cột: chữ đúng như dòng `words:` | từ gốc dạng từ điển | loại từ | `kw` nếu là từ khoá câu hỏi xoay quanh.
      - Loại từ: `noun pronoun verb adjective adverb determiner interjection expression particle ending proper_noun number`. Tên riêng, số: vẫn ghi (`proper_noun`, `number`), không cần quyết gì thêm.
      - Từ gốc theo mục từ điển: động từ, tính từ về `-다`, viết đủ không rút gọn (`이루어지다`, không `이뤄지다`), cụm động từ viết liền (`마음먹다`). Danh từ + `하다` giữ nguyên động từ (`공부하다`). Thành ngữ: cả cụm, ghi ở chữ đầu.
   3. `vocab resolve <examId> pass1.txt`: tra kho, in việc của **lượt 2**:
      - `choose`: từ nhiều nghĩa hoặc đồng âm. Chọn nghĩa câu dùng: `r4 w2s1`. Không nghĩa nào đúng: `r4 w1: nghĩa ngắn`.
      - `suggest`: từ gốc không có trong kho, có chữ gần. Đúng là từ đó thì `r5 w1s1`; không phải thì `r5 new: nghĩa`.
      - `new`: không có trong kho: `r7 new: nghĩa ngắn`.
      - `check`: một từ một nghĩa, đã chọn sẵn. **Chỉ ghi dòng khi nghĩa trong câu khác** (`간장` kho chỉ có "nước tương", câu dùng "gan"): `r3 w1: gan`.
   4. Viết `pass2.txt` (mỗi dòng một quyết định), rồi `vocab submit <examId> pass2.txt`. Thiếu dòng nào script báo `rows still to decide`.
   5. Đọc kết quả từng câu: `written` là xong. `text_changed` (chữ vừa bị sửa): lô sau lấy lại câu đó. `rejected`: đọc lý do; `unknown_word` là lỗi mã, xem lại `pass2.txt`; câu bị từ chối vì ít chữ thì lượt 1 thiếu chữ, làm lại câu đó ở lô sau.
3. `vocab finish <examId>`: chọn từ vào bộ từ nháp. `error` liệt kê câu còn chưa bóc: chạy lại từ bước 1. (Đề TOPIK II có `model answer` ở câu 53–54 cũng nằm trong nguồn chữ phải bóc.)
4. **Rà lọc bộ từ nháp** (chỉ khi bộ từ đang `draft`; bộ đã `published` sẽ bị chặn `409 vocab_set_not_draft`):
   1. `vocab review <examId>`: tải `vocab-review`, in danh sách từ đang có trong bộ (`Picked`, mã `p1..pN`) và ứng viên ngoài bộ (`Candidates`, mã `c1..cM`) kèm nghĩa theo câu và câu xuất hiện.
   2. `vocab drop <examId> p3 p8 …`: bỏ các từ quá cơ bản, tên riêng, chữ lẻ hoặc nhiễu bị lọt khỏi bộ nháp (server ghi nhận vào `vocab_set_removed_words` để lần `finish` sau không tự nhặt lại). Không xoá trắng cả bộ để làm lại.
   3. `vocab add <examId> c1 c4 [--file extra.json]`: thêm các từ/cụm cố định/thành ngữ đáng học bị sót. Nếu mục trong `--file` trùng từ đồng âm trong kho (`conflict`), script in danh sách `candidates` (`wordId`, `senseId`) và dừng với mã lỗi 1: chọn đúng `wordId` + `senseId` rồi chạy lại. Không gọi duyệt từ AI (`403 api_token_not_allowed`).
5. Báo người dùng: số câu đã bóc, số từ trong bộ nháp (kèm các từ đã bỏ/thêm ở bước 4), câu còn lại kèm lý do. Người xem bộ từ nháp ở màn **Từ vựng của đề** rồi xuất bản.

Nghĩa tiếng Việt: ngắn, đúng nghĩa trong câu, như mục từ điển ("đi", "được thực hiện"), không dịch cả câu.
