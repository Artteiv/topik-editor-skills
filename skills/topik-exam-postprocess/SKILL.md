---
name: topik-exam-postprocess
description: Use when asked to post-process a TOPIK exam already uploaded to the TOPIK practice website (hậu kỳ đề, dựng lời thoại Nghe từ STT, bổ sung lời giải và bản dịch cho cả câu Viết 51–54, bóc tách từ vựng, rà lọc bộ từ nháp vocab-review) by exam ID or exam title.
---

# Hậu kỳ đề TOPIK qua API

Skill này hoàn thiện **giai đoạn hậu kỳ** cho đề đã tải lên server (đề `draft` hoặc `published` chưa có người làm), chạy bằng `examId` hoặc tên đề (`topik find-exam`) mà không cần còn giữ file PDF/MP3 trên máy.

Cần `topik-exam-upload` và `topik-vocab-extraction` cài cạnh skill này (`<skills_root>/topik-exam-upload/scripts/topik.py` gọi tắt `topik`, `<skills_root>/topik-vocab-extraction/scripts/topik_vocab.py` gọi tắt `vocab`). Đứng ở thư mục làm việc của đề (đã ghim môi trường bằng `topik use <local|dev|production>`). Tạo mọi file JSON/text bằng công cụ ghi file UTF-8, không dùng `echo` hay pipe của shell.

## Thứ tự bắt buộc (phụ thuộc chữ Hàn)

Chạy **đúng 4 bước theo thứ tự dưới đây**, không đảo:

1. **Mốc audio & chốt `transcript` Nghe** (+ kiểm `model_answer` câu 53–54)
2. **Lời giải & bản dịch (`gaps = 0`)** cho cả trắc nghiệm lẫn Viết 51–54
3. **Bóc tách từ vựng (`vocabExtraction = done`, `unitsLeft = 0`)**
4. **Rà lọc bộ từ nháp (`vocab-review`: `review` → `drop` / `add`)**

> **Vì sao không được đảo:** sửa `transcript` hoặc `model_answer` sau bước 2–3 sẽ làm server tự đánh `stale` các câu dịch (`sentenceTranslations`) và xoá kết quả bóc từ (`vocab_lookup_forms`, `vocab_extracted_units`) của đơn vị đó, buộc chạy lại bước 2 và bước 3.

---

## Bước 1. Mốc audio & lời thoại Nghe (`transcript`) + kiểm bài mẫu 53–54

1. Kiểm tra mốc và khoảng trống hiện tại:
   ```bash
   topik audio-marks <examId>
   topik gaps <examId> --out .upload/gaps.json
   ```
2. **Nếu phần Nghe còn câu/nhóm thiếu `transcript`:**
   - Xuất đoạn Whisper STT đã cắt sẵn theo mốc từng đơn vị:
     ```bash
     topik listening-stt <examId> --out .upload/listening-stt.json
     ```
   - Nếu lệnh báo STT chưa `done` / chưa có `segments`: gọi `topik call POST /v1/admin/audio-transcriptions/<mediaId>/rerun` chờ server nghe xong (hoặc chạy `topik transcribe-audio <examId> <listening.mp3>` nếu có sẵn đúng file MP3 đó trên máy, cần `topik setup`), rồi chạy lại `listening-stt`. Đơn vị nằm trong `unmarked_units` (chưa có `startMs`) thì không đoán mò chữ: ghi vào phần "Cần người xem".
   - Đọc `.upload/listening-stt.json` theo từng nhóm. Đối chiếu `stt_text` với `instruction`, `prompt`, `picture_text`, `options` và `correct_option` để:
     * bỏ câu đọc số thứ tự/hướng dẫn đầu câu (`1번.`, `다음을 듣고…`) nếu không thuộc thoại;
     * sửa chữ Whisper nghe nhầm tên gọi, trợ từ, đuôi câu cho khớp ngữ cảnh và đáp án đúng;
     * tách lượt nói và gắn vai `남자:` / `여자:` (mỗi lượt một dòng; độc thoại một người thì ghi vai người nói hoặc để đoạn văn chuẩn như cuốn giải).
   - **Đích ghi `transcript` (`target` trong file):**
     * **TOPIK II:** câu `1–20` ghi vào `question.transcript`; các cặp `21–22` … `49–50` ghi vào `group.transcript`.
     * **TOPIK I:** câu `1–24` (kể cả nhóm nhiều câu `[1~4]`, `[5~6]`…) mỗi câu có thoại riêng nên `shared_group_dialogue == false`, **ghi vào `question.transcript` của từng câu**; **chỉ 3 cặp `25–26`, `27–28`, `29–30`** có `shared_group_dialogue == true` mới dùng chung một đoạn thoại ở **`group.transcript`**.
   - Ghi lên server bằng `topik save-group <examId> <groupId> <body.json>` (chỉ gửi `transcript` đã dựng, không gửi `sentenceTranslations` ở bước này).
   - Đặt lại mốc tự động để server đối chiếu lời thoại vừa ghi với STT và nâng các mốc từ `auto` (`script_not_heard`) lên `checked`:
     ```bash
     topik auto-audio-marks <examId>
     ```
   - Đơn vị vẫn còn `unmarked > 0` hoặc `toCheck > 0` sau khi đặt lại thì ghi rõ số câu và lý do vào báo cáo cho admin kiểm trên sóng âm.
3. **Kiểm câu Viết 51–54 trên đề TOPIK II:**
   - Xem các dòng `short_answer` (51–52) và `essay` (53–54) trong `.upload/gaps.json`.
   - Nếu `missing` có `accepted_answers` (51–52) hoặc `model_answer` (53–54): chỉ tự biên soạn khi yêu cầu của người dùng cho phép tự viết nội dung thiếu (bài mẫu 53–54 phải đúng thể thức học thuật `-ㄴ/는다`, nằm trong `char_range`, trả lời đủ mọi ý/số liệu biểu đồ của đề). Nếu không được phép tự viết bài mẫu thì dừng phần câu đó và ghi "Cần người xem". Phải chốt xong `model_answer` ở đây trước khi sang bước 2 và bước 3.

---

## Bước 2. Lời giải & bản dịch (`gaps = 0`)

Chạy lại `topik gaps <examId> --out .upload/gaps.json` (để lấy cả `transcript` vừa ghi ở bước 1), rồi điền đủ theo từng loại câu và gửi qua `topik save-group`:

1. **Trắc nghiệm (`mcq`, `order`, `insert`):**
   - `explanation`: tiếng Việt, chữ thường (không markdown), đúng khung 3 dòng:
     ```text
     1. Dạng câu: …
     2. Phân tích câu: …
     3. Đáp án và cụm đáng học: …
     ```
   - **Quy tắc bắt buộc cho câu ngữ pháp / từ gần nghĩa:** ở bước 2–3 phải **phân biệt rõ nghĩa, điều kiện kết hợp (ngôi chủ ngữ, thì quá khứ/hiện tại/tương lai, thức câu trần thuật/mệnh lệnh/thỉnh dụ/nghi vấn, vế âm/dương, danh từ hay động từ đi trước) hoặc sắc thái trang trọng/khẩu ngữ của đáp án đúng so với từng phương án bẫy**, tuyệt đối không chỉ dịch nghĩa tiếng Việt của 4 phương án.
   - `sentenceTranslations`: dịch từng câu Hàn của trường thiếu (`ko` chép nguyên câu trong `question`/`group` sau khi bỏ thẻ `<u>`, `<b>`; lời thoại có thêm `"speaker": "남자"` / `"여자"`), luôn gộp giữ nguyên `keep` / `group_keep`, gắn `"source": "ai"`.
   - `options` (chỉ `mcq`): gửi lại đủ 4 phương án từ `options` của `gaps`, điền `translation` và `"translationSource": "ai"` cho phương án chữ chưa dịch, giữ nguyên phương án đã có bản dịch.

2. **Câu 51–52 (`short_answer`):**
   - `sentenceTranslations`: dịch từng câu của `passage_text` (và `prompt` nếu có), giữ `keep`.
   - `explanation`: tiếng Việt, chữ thường, phân tích rõ ngữ cảnh câu trước – câu sau của từng chỗ trống (`㉠`, `㉡`), dấu hiệu liên từ / cấu trúc ngữ pháp cần dùng và **mức kính ngữ / đuôi câu** (`-ㅂ니다/-습니다` hay thể trang trọng của văn bản) khớp với `accepted_answers`, kèm giải thích các cách diễn đạt tương đương được chấp nhận.

3. **Câu 53–54 (`essay`):**
   - `sentenceTranslations`: dịch từng câu đề bài (`prompt`, `passage_text`, `given_sentence`, `labeled_items` nếu có), giữ `keep`. (Không gửi khoá `model_answer` trong `sentenceTranslations`.)
   - `explanation`: tiếng Việt, chữ thường, phân tích bố cục Mở – Thân – Kết, dàn ý triển khai từng câu hỏi phụ của đề hoặc số liệu biểu đồ (câu 53), và các khung câu / cụm học thuật đáng học trong `model_answer`.

4. **Cấm tuyệt đối khi gọi `save-group` cho câu 51–54:**
   - **KHÔNG gửi `"type"`, `"options"` hay `"correctOption"` cho câu `short_answer` và `essay`** (server chỉ nhận `type` trắc nghiệm và sẽ trả `400 question_type_invalid` nếu gửi `"type": "short_answer"` / `"essay"` hoặc gửi `"options": []`). Chỉ gửi `"id"`, `"explanation"`, `"sentenceTranslations"` (và `"acceptedAnswers"` / `"modelAnswer"` khi bổ sung ở bước 1).

5. Chạy lại `topik gaps <examId>` để xác nhận `questions: 0` (trừ câu đã ghi "Cần người xem"). Nếu nhóm mới sửa trên đề `draft` chưa duyệt và không có cờ mở, chạy `topik confirm <examId> <groupId>`.

---

## Bước 3. Bóc tách từ vựng (`vocabExtraction = done`, `unitsLeft = 0`)

Chạy quy trình của skill `topik-vocab-extraction` cho tới khi `unitsLeft == 0` (bao gồm cả `transcript` Nghe vừa dựng và `model answer` của câu 53–54):

```bash
vocab status <examId>
vocab start <examId>
# Lặp tới khi batch báo 0 units:
vocab batch <examId>
# -> viết pass1.txt -> vocab resolve <examId> pass1.txt -> viết pass2.txt -> vocab submit <examId> pass2.txt
vocab finish <examId>
vocab status <examId>   # xác nhận run.status == "done" và unitsLeft == 0
```

- **Không gọi** `POST /v1/admin/exams/:examId/vocab-extraction` (lượt Gemini của server, bị chặn `403 api_token_not_allowed`) và **không gọi** `POST /v1/admin/vocab-words/:wordId/review` (`403 api_token_not_allowed` — chỉ admin duyệt từ AI).

---

## Bước 4. Rà lọc bộ từ nháp (`vocab-review`)

Chỉ thực hiện khi bộ từ của đề đang ở trạng thái `draft` (nếu `setStatus == "published"`, script và server đều từ chối sửa với `409 vocab_set_not_draft` — dừng bước ghi và báo người dùng).

1. Xuất bảng từ đã chọn (`p1..pN`) và ứng viên ngoài bộ (`c1..cM`):
   ```bash
   vocab review <examId>
   ```
2. **Loại từ nhiễu (`drop`):** rà danh sách `Picked (p1..pN)`, bỏ các từ quá cơ bản bị lọt, tên riêng, từ hư/chữ lẻ tách sai, hoặc từ trùng ý không đáng đưa vào bộ học của cấp đề:
   ```bash
   vocab drop <examId> p3 p11 p19
   ```
   (Server lưu vào `vocab_set_removed_words`, nên nếu chạy lại `finish` sau này cũng không tự nhặt lại.)
3. **Bổ sung từ/cụm đáng học bị sót (`add`):** rà danh sách `Candidates (c1..cM)` và đọc lướt các câu hỏi / `model answer` để nhặt thêm từ vựng trọng tâm, cụm cố định (collocation), quán dụng ngữ / thành ngữ mà thuật toán chấm điểm chưa chọn:
   ```bash
   vocab add <examId> c1 c4 --file .topik-vocab/<examId>/extra-words.json
   ```
   - Với từ có sẵn trong `Candidates`, chỉ cần truyền mã `cN` (script tự gắn `wordId` + `senseId`).
   - Với cụm cố định / thành ngữ ngoài `Candidates`, ghi vào file JSON mảng `[{"term": "…", "partOfSpeech": "expression", "meaning": "…"}]`. Nếu lệnh báo `conflict` (từ đồng âm đã có trong kho) kèm danh sách `candidates`, chọn đúng `wordId` và `senseId` từ thông báo rồi gửi lại qua `--file`.
   - **Không xoá trắng cả bộ từ để làm lại từ đầu**, và **không thử xuất bản bộ từ** (`PATCH /v1/admin/vocab-sets/:id {status: "published"}` bị chặn `403 api_token_not_allowed`).

---

## Báo cáo tổng kết

Viết ngắn gọn bằng tiếng Việt:
1. Tên đề, `examId`, môi trường, trạng thái đề và trạng thái bộ từ (`draft`).
2. ** Đã tự sinh / bổ sung:** số đơn vị Nghe đã dựng `transcript` từ STT (và kết quả `auto-audio-marks`), số câu đã viết `explanation` / `sentenceTranslations` (tách rõ trắc nghiệm và Viết 51–54, xác nhận `gaps = 0`).
3. **Từ vựng:** số đơn vị đã bóc (`unitsLeft = 0`), tổng số từ trong bộ nháp, danh sách từ đã `drop` và từ/cụm đã `add`.
4. **Cần người xem:** các mốc audio còn `unmarked`/`toCheck`, câu thiếu dữ liệu gốc không tự suy được, duyệt phiếu chấm 53–54, duyệt từ AI mới và xuất bản đề / bộ từ. Không chép nguyên văn đoạn đề bản quyền vào báo cáo.
