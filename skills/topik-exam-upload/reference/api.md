# Route API dùng khi tải đề

Gốc là địa chỉ API của môi trường đang dùng (`topik use`, xem SKILL.md bước 0): `dev` lấy `api_url` trong `https://topik-web.artteiv.workers.dev/api-config.json`, `local` là `http://localhost:3847`. Mọi route gửi `Authorization: Bearer <token của môi trường đó>`. Thành công trả `{"status": true, "data": …}`, lỗi trả `{"message", "statusCode"}`; `message` là mã (`media_not_in_group`) hoặc mảng câu lỗi. Trường lạ bị từ chối với `400 property X should not exist`. Danh sách đủ route: `GET /docs-json` (OpenAPI).

`topik push` gọi mọi route của việc tải lên, theo thứ tự ở bảng thứ nhất. Các lệnh khác gọi route ở bảng thứ hai. Route không có lệnh riêng thì gọi bằng `topik call <METHOD> <path> [--body file.json]`.

**`topik push` gọi lần lượt:**

| Việc | Route |
|---|---|
| Câu của đúng file PDF này đã có trong kho chưa | `GET /v1/admin/source-documents/{sha256}/patterns` |
| Gửi ảnh trang để server đọc chữ (OCR). Tối đa 15 trang một lần, một file TIFF nhiều trang. Server lưu chữ, không lưu ảnh | `PUT /v1/admin/source-documents/{sha256}/pages` multipart `file`, `name` (tên PDF), `pages` (tổng số trang của PDF), `numbers` (`2,3,4`) |
| Tải ảnh đã cắt, file nghe | `POST /v1/media/uploads` `{fileName, size}` → `PUT` file lên `url` (không gửi token) → `POST /v1/media/uploads/{uploadId}/complete` `{fileName}` |
| Tạo đề nháp; `scope` là `full` (cả đề) hoặc `partial` (bộ câu luyện) | `POST /v1/admin/exams` `{title, type, scope}` |
| Gửi nội dung (tối đa 10 file một lần) | `POST /v1/admin/exams/{id}/imports` `{files: [{role, result, formatVersion, document?}]}`. File `booklet` kèm `document` `{sha256, name, pages}`; mỗi khung ảnh trong `boxes` có `media_id` thay cho `box_2d` |
| Gắn file nghe, gửi kết quả nghe, đặt mốc | `PUT …/sections/{sectionId}/audio` `{audioMediaId}`, `PUT /v1/admin/audio-transcriptions/{mediaId}` `{provider, model, words, segments}`, `POST …/audio-marks/auto` `{mediaId}` |

**Lệnh lẻ:**

| Việc | Route | Lệnh |
|---|---|---|
| Kiểm token | `GET /v1/auth/me` | `whoami` |
| Tìm đề | `GET /v1/admin/exams?q=` | `find-exam` |
| Xoá đề nháp do token này tạo | `DELETE /v1/admin/exams/:id` | `delete-exam` |
| Tải một file lẻ, ví dụ ảnh cắt lại (mp3 ≤ 200 MB, ảnh ≤ 5 MB) | như bảng trên | `upload` |
| Định dạng JSON (prompt, schema, version) | `GET /v1/admin/imports/formats` | `formats` |
| Trạng thái lần nhập | `GET /v1/admin/exams/{id}/imports/latest` | `job` |
| Mốc audio | `GET /v1/admin/exams/{id}/sections/{sectionId}/audio-marks` | `audio-marks` |
| Đặt lại mốc audio tự động (ví dụ sau khi bổ sung `transcript`) | `POST /v1/admin/exams/{id}/sections/{sectionId}/audio-marks/auto` `{mediaId}` | `auto-audio-marks` |
| Xuất đoạn STT đã nghe theo từng đơn vị Nghe thiếu `transcript` | `GET /v1/admin/audio-transcriptions/{mediaId}/segments` + `GET …/audio-marks` | `listening-stt` |
| Bật, tắt cắt đuôi theo mốc cuối (ghi lại mốc của cả phần) | `PUT /v1/admin/exams/{id}/sections/{sectionId}/audio-trim-end` `{audioTrimEnd}` | `audio-trim-end on\|off` |
| Nghe bằng máy này file nghe của đề đã có trên web, gửi kết quả, đặt lại mốc | `PUT /v1/admin/audio-transcriptions/{mediaId}` rồi `POST …/audio-marks/auto` | `transcribe-audio` |
| Cả đề (kèm rà câu trắc nghiệm + Viết 51–54 còn thiếu nội dung) | `GET /v1/admin/exams/{id}` | `exam`, `text`, `answers`, `gaps` |
| Cờ đang mở | `GET /v1/admin/exams/{id}/flags` | `flags` |
| Đóng cờ | `POST /v1/admin/exams/{id}/flags/{flagId}/resolve` `{resolution}` | `resolve` |
| Sửa nhóm và câu | `PUT /v1/admin/exams/{id}/groups/{groupId}` | `save-group` |
| Chữ trong ảnh | `PATCH /v1/admin/exams/{id}/groups/{groupId}/images/{mediaId}` `{text}` | `image-text` |
| Thay ảnh cắt sai | cùng route, `{mediaId: "<id ảnh mới>"}` | `call` (xem [Thay ảnh](#thay-ảnh)) |
| Duyệt nhóm | `POST /v1/admin/exams/{id}/groups/{groupId}/confirm` | `confirm` |
| Còn gì chặn xuất bản | `GET /v1/admin/exams/{id}/checklist` | `checklist` |
| Phiếu chấm câu Viết 53, 54 | `GET/PUT /v1/admin/questions/{id}/writing-guide` | `writing-guide` |

## Vai trò file khi nhập (`role`)

- `booklet`: nội dung đề. Mỗi PDF gốc một file; đề trộn có nhiều file `booklet`, mỗi file một `document`.
- `solution`: cuốn giải (bảng đáp án, lời thoại, lời giải, bản dịch, bảng từ, bài mẫu Viết), theo từng cụm trang. Các cụm gửi cùng một lần thì được gộp (câu ở hai cụm giữ bản dài hơn).
- `answer_key`, `script`: khi đáp án hoặc lời thoại là file riêng.
- Nội dung đã vào đề thì gửi lại không ghi đè, chỉ sinh cờ `field_conflict` ở chỗ khác: sửa bằng `save-group`.

Đề tải kiểu cũ (PDF nằm trên web) vẫn sửa được bằng `import`, `job`, và `pages`, `crop` nhận media id của PDF. Đề mới không dùng tới.

## Thay ảnh

Ảnh đã gửi bị cắt lẹm hay cắt nhầm: sửa `box_2d` trong `.upload/booklet-<phần>.json`, `topik cut` lại, xem ảnh, rồi:

```bash
topik upload .upload/cut/<file>.png      # → media id mới
topik call PATCH /v1/admin/exams/<exam>/groups/<group>/images/<id ảnh cũ> --body .upload/image.json
```

với `.upload/image.json` là `{"mediaId": "<id ảnh mới>"}`. Chữ của ảnh cũ được giữ.

## Sửa nhóm

`PUT /v1/admin/exams/{id}/groups/{groupId}`. Trường bỏ qua giữ nguyên giá trị cũ. Chỉ gửi câu có thay đổi.

```json
{
  "group": {
    "instruction": "다음을 읽고 물음에 답하십시오.",
    "passageText": "… 나는 비로소 <u>집에 쌀이 떨어진 줄 알았고</u> …"
  },
  "questions": [
    {
      "id": "<question id>",
      "options": [
        {"position": 1, "text": "섭섭하다", "mediaId": null},
        {"position": 2, "text": "원만하다", "mediaId": null},
        {"position": 3, "text": "초조하다", "mediaId": null},
        {"position": 4, "text": "든든하다", "mediaId": null}
      ],
      "correctOption": 1
    }
  ]
}
```

- Trường của nhóm: `instruction`, `example` (〈보기〉), `passageText`, `transcript`, `translation`, `sentenceTranslations`, `glossary`, `imageMediaId`, `patternKey`.
- Trường của câu: `prompt`, `passageText`, `givenSentence`, `labeledItems` (4 mục), `options` (đủ 4, phương án ảnh giữ `mediaId` cũ, **chỉ dùng cho câu trắc nghiệm**), `correctOption` (1–4, **chỉ câu trắc nghiệm**), `acceptedAnswers`, `modelAnswer`, `charMin`, `charMax`, `explanation`, `translation`, `sentenceTranslations`, `glossary`, `transcript`, `type` (chỉ đổi giữa `mcq`, `order`, `insert` — **cấm gửi `type`, `options`, `correctOption` cho câu Viết 51–54**, server chặn `400 question_type_invalid`), `points`. Bản dịch phương án ở `options[].translation`.
- Không gửi trường bản dịch hay bảng từ thì giữ nguyên. Gửi rỗng hoặc `null` là xoá: đừng làm (xem `SKILL.md`, mục Không làm).
- `options` thay cả 4 phương án: phương án đã có `translation`, `translationSource` thì gửi lại nguyên, bỏ đi là xoá bản dịch. `sentenceTranslations` cũng thay cả object.
- Gạch chân viết `<u>…</u>`. Chỗ trống viết `(   )`.
- `409 question_has_answers`: đề đã có người làm. Chỉ gặp ở đề đã xuất bản: dừng, báo người dùng.
- Kết quả trả `questions[].errors`: lý do câu chưa duyệt được.

`GET /v1/admin/exams/{id}`: nhóm ở `sections[].items[].question.group`. Trang của nhóm ở `group.sourcePageFrom`, `sourcePageTo`. Ảnh có `imageMedia.text` (chữ trong ảnh) và `imageMedia.sourcePage`. Phương án ảnh ở `options[].media`.

## Viết lời giải, bản dịch

Cùng route `save-group`. Câu 21 thiếu lời giải, bản dịch câu hỏi và bản dịch phương án; nhóm thiếu bản dịch đoạn văn:

```json
{
  "group": {
    "sentenceTranslations": {
      "passage_text": [
        {"ko": "나는 비로소 집에 쌀이 떨어진 줄 알았다.", "vi": "Đến lúc đó tôi mới biết nhà đã hết gạo.", "source": "ai"}
      ]
    }
  },
  "questions": [
    {
      "id": "<question id>",
      "explanation": "1. Dạng câu: …\n2. Phân tích câu: …\n3. Đáp án và cụm đáng học: …",
      "sentenceTranslations": {
        "prompt": [{"ko": "밑줄 친 부분에 나타난 '나'의 심정으로 알맞은 것을 고르십시오.", "vi": "Chọn tâm trạng của 'tôi' thể hiện ở phần gạch chân.", "source": "ai"}]
      },
      "options": [
        {"position": 1, "text": "섭섭하다", "mediaId": null, "translation": "buồn tủi", "translationSource": "ai"},
        {"position": 2, "text": "원만하다", "mediaId": null, "translation": "êm thấm", "translationSource": "ai"},
        {"position": 3, "text": "초조하다", "mediaId": null, "translation": "bồn chồn", "translationSource": "ai"},
        {"position": 4, "text": "든든하다", "mediaId": null, "translation": "vững dạ", "translationSource": "ai"}
      ]
    }
  ]
}
```

- `questions` bắt buộc: nhóm chỉ sửa trường của nhóm thì gửi `"questions": []`.
- Khoá của `sentenceTranslations`: nhóm `instruction` (không tự dịch lời dẫn), `example`, `passage_text`, `transcript`; câu `prompt`, `passage_text`, `given_sentence`, `labeled_items`, `transcript`. Lời thoại thêm `"speaker"`.
- `ko` phải nằm trong chữ hiện tại của trường (bỏ mọi thẻ, giải ký tự `&amp;`, khoảng trắng gộp lại). Không có: `400 sentence_translation_text_mismatch` kèm `field`, `index`.
- `source`: `ai` cho phần bạn viết; `booklet` là sách in, `admin` là người sửa, giữ nguyên khi chép lại.

## Mã cờ hay gặp

| Mã | Nghĩa | Cách xem |
|---|---|---|
| `run_mismatch`, `read_only_once` | Chỉ có khi web đọc bằng Gemini (hai lần đọc khác nhau, nhóm chỉ một lần đọc có) | Xem trang của nhóm, sửa nếu sai, rồi đóng cờ |
| `field_conflict` | Lần nhập sau khác nội dung đang có | So với ảnh trang |
| `missing_underline` | Câu hỏi về phần gạch chân mà chưa có `<u>` | Thêm đúng đoạn sách gạch |
| `image_missing` | Câu cần ảnh mà không có (gói đã qua `topik pack` thì không gặp) | Khoanh khung, `topik cut`, `topik upload`, rồi gắn bằng `save-group` (`group.imageMediaId`, hoặc `options` đủ 4 phương án với `mediaId`). Chữ của ảnh còn nằm ở đoạn văn thì bỏ bằng `save-group`. Rồi đóng `kept` nếu cờ chưa tự đóng |
| `image_box` | Khung ảnh có thể lệch | Xem trang; lệch thật thì [thay ảnh](#thay-ảnh) |
| `script_mismatch` | Lời thoại không khớp audio hay đề | Xem trang lời thoại |
| `points_mismatch` | Điểm in khác điểm theo thể thức | Theo thể thức, ghi nhật ký |
| `incomplete_group`, `unit_rejected`, `structure_changed` | Nhóm thiếu câu, không ghi được, đổi cấu trúc | Đọc `message`; không tự sửa được thì ghi "Cần người xem" |
| `withheld_passage` | Đoạn văn trên đề bị thay bằng thông báo bản quyền | Xem trang. Đúng là bị thay: chỉ nhập đoạn gốc từ tài liệu người dùng đưa, rồi `kept`; không có thì không đóng, ghi "Cần người xem". Không tự viết, không chép theo trí nhớ. Trang vẫn in đoạn thật: sửa theo trang nếu cần, rồi `dismissed` |
| `option_order` | Thứ tự tranh ①–④ có thể sai | So từng tranh với số in trên trang. Sai: `save-group` đủ 4 `options`, mỗi `mediaId` về đúng `position`, rồi `kept`. Đúng sẵn: `dismissed`. Không đổi `correctOption` theo tranh, đáp án theo số in |
| `pattern_changed` | Loại câu khác đề trước cùng dạng | Xem trang, không lấy đề trước làm chuẩn. Loại hiện tại đúng: `kept`. Sai giữa `mcq`, `order`, `insert`: gửi `type` của câu bằng `save-group`, rồi `kept`. Sai loại khác: ghi "Cần người xem" |
| `machine_suggestion` | Máy đề xuất một bản khác ở `suggestion` | So cả hai với ảnh trang. Không dùng `applied`. Đề xuất đúng: chép vào bằng `save-group`, cờ chưa tự đóng thì `kept`. Bản hiện tại đúng: `kept` |
| `other` | Nghi ngờ không thuộc mã nào | Đọc `message`, xem trang. Đã sửa hoặc bản hiện tại đúng: `kept`. Cờ sai sự thật: `dismissed`. Không kiểm được: không đóng, ghi "Cần người xem" |
| `model_note` | Ghi chú của mô hình đọc | Đọc, làm theo nếu đúng, rồi `dismissed` hoặc `kept` |

## Mã checklist

`error` chặn xuất bản: `open_flags`, `unconfirmed_group`, `import_running`, `read_two_missing`, `empty_section`, `missing_slot`, `points_total`, `draft_question`, `writing_ungradable`, `writing_guide_unreviewed`. `warning`: `group_missing_audio`, `audio_marks_missing`, `audio_marks_unreviewed`.

`missing_slot` (đề còn câu trống): đọc lại đúng trang của chỗ trống, sửa gói và gửi lại, theo bước 3f của `SKILL.md`. Vẫn còn thì ghi "Cần người xem", không tự tạo câu. `read_two_missing` chỉ có khi web đọc bằng Gemini.

`writing_guide_unreviewed` (phiếu chấm 53, 54 chưa duyệt) luôn còn sau khi bạn xong: duyệt phiếu là việc của người, token bị từ chối.

## Giới hạn

- Bộ đọc chữ của Google nhận ít lượt mỗi phút: `503 ocr_unavailable` khi gửi ảnh trang thì script tự chờ rồi gửi lại.
- Tải file: 300 lần mỗi 15 phút. `429` kèm `Retry-After`: script tự chờ.
- `403 insufficient_role`: route cần quyền admin, đừng thử vòng.
- `403 api_token_not_allowed`: xuất bản, ẩn đề, gọi lượt Gemini bóc từ trên server, duyệt từ AI, xuất bản bộ từ. Đó là việc của người.
- `409 vocab_set_not_draft`: token sửa, thêm, xoá từ trên bộ từ đã xuất bản (`published`).
- `403 exam_not_created_by_token`, `409 exam_published`: xoá đề không do token này tạo, hoặc đề đã từng xuất bản. Đừng thử vòng, báo người dùng.
