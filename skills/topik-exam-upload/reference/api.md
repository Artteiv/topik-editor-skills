# Route API dùng khi tải đề

Gốc là địa chỉ API của môi trường đang dùng (`topik use`, xem SKILL.md bước 0): `dev` lấy `api_url` trong `https://topik-web.artteiv.workers.dev/api-config.json`, `local` là `http://localhost:3847`. Mọi route gửi `Authorization: Bearer <token của môi trường đó>`. Thành công trả `{"status": true, "data": …}`, lỗi trả `{"message", "statusCode"}`; `message` là mã (`media_not_in_group`) hoặc mảng câu lỗi. Trường lạ bị từ chối với `400 property X should not exist`. Danh sách đủ route: `GET /docs-json` (OpenAPI).

`scripts/topik.py` gọi sẵn các route dưới đây. Route không có lệnh riêng thì gọi bằng `topik call <METHOD> <path> [--body file.json]`.

| Việc | Route | Lệnh |
|---|---|---|
| Kiểm token | `GET /v1/auth/me` | `whoami` |
| Tìm đề | `GET /v1/admin/exams?q=` | `find-exam` |
| Tạo đề | `POST /v1/admin/exams` `{title, type}` | `create-exam` |
| Xoá đề nháp do token này tạo | `DELETE /v1/admin/exams/:id` | `delete-exam` |
| Tải file (pdf ≤ 50 MB, mp3 ≤ 200 MB, ảnh ≤ 5 MB) | `POST /v1/media/uploads` `{fileName, size}` → `PUT` file lên `url` (không gửi token) → `POST /v1/media/uploads/{uploadId}/complete` `{fileName}` | `upload` |
| Định dạng JSON (prompt, schema, version) | `GET /v1/admin/imports/formats` | `formats` |
| Gắn PDF đề, gửi JSON (tối đa 10 file) | `POST /v1/admin/exams/{id}/imports` `{files: [{role, mediaId, read: false}]}` hoặc `{files: [{role, result, formatVersion, mediaId?}]}` | `import` |
| Trạng thái lần nhập | `GET /v1/admin/exams/{id}/imports/latest` | `job` |
| Nối thư mục track lẻ thành 1 MP3 CBR + xuất file mốc track (chạy local, dùng `ffmpeg`) | *(local)* | `merge-audio` |
| Gắn audio Nghe | `PUT /v1/admin/exams/{id}/sections/{sectionId}/audio` `{audioMediaId}` | `set-audio` |
| Mốc audio | `GET /v1/admin/exams/{id}/sections/{sectionId}/audio-marks` | `audio-marks` |
| Đặt lại mốc audio tự động (ví dụ sau khi bổ sung `transcript`) | `POST /v1/admin/exams/{id}/sections/{sectionId}/audio-marks/auto` `{mediaId}` | `auto-audio-marks` |
| Xuất đoạn STT đã nghe theo từng đơn vị Nghe thiếu `transcript` | `GET /v1/admin/audio-transcriptions/{mediaId}/segments` + `GET …/audio-marks` | `listening-stt` |
| Bật, tắt cắt đuôi theo mốc cuối (ghi lại mốc của cả phần) | `PUT /v1/admin/exams/{id}/sections/{sectionId}/audio-trim-end` `{audioTrimEnd}` | `audio-trim-end on\|off` |
| Đẩy mốc audio từ file của `merge-audio` | `PUT /v1/admin/exams/{id}/sections/{sectionId}/audio-marks` `{mediaId, kind, id, startMs, endMs?, status: "manual"}` | `set-audio-marks` |
| Nghe audio bằng Whisper trên máy (mlx-whisper), gửi kết quả, đặt lại mốc | `PUT /v1/admin/audio-transcriptions/{mediaId}` `{provider, model, words, segments}` rồi `POST …/audio-marks/auto` `{mediaId}` | `transcribe-audio` |
| Số trang, ảnh trang PDF | `GET /v1/media/{id}/pages`, `GET /v1/media/{id}/pages/{n}` | `pages` |
| Cả đề (kèm rà câu trắc nghiệm + Viết 51–54 còn thiếu nội dung) | `GET /v1/admin/exams/{id}` | `exam`, `text`, `answers`, `gaps` |
| Cờ đang mở | `GET /v1/admin/exams/{id}/flags` | `flags` |
| Đóng cờ | `POST /v1/admin/exams/{id}/flags/{flagId}/resolve` `{resolution}` | `resolve` |
| Sửa nhóm và câu | `PUT /v1/admin/exams/{id}/groups/{groupId}` | `save-group` |
| Chữ trong ảnh | `PATCH /v1/admin/exams/{id}/groups/{groupId}/images/{mediaId}` `{text}` | `image-text` |
| Duyệt nhóm | `POST /v1/admin/exams/{id}/groups/{groupId}/confirm` | `confirm` |
| Còn gì chặn xuất bản | `GET /v1/admin/exams/{id}/checklist` | `checklist` |
| Phiếu chấm câu Viết 53, 54 | `GET/PUT /v1/admin/questions/{id}/writing-guide` | `writing-guide` |

## Vai trò file khi nhập (`role`)

- `booklet`: đề PDF. Gắn trước, một mình, bằng `read: false` (`--attach`). JSON đề sau đó gửi kèm `mediaId` của PDF đã gắn (`--booklet <id>`): server cắt ảnh từ PDF này và so chữ với OCR của nó.
- `solution`: cuốn giải (bảng đáp án, lời thoại, lời giải, bản dịch, bảng từ, bài mẫu Viết). JSON theo kind `solution`, gửi nhiều cụm trang trong một lần được. Chỉ gửi được sau khi PDF đề đã gắn (`bookletReady`).
- `answer_key`, `script`: khi đáp án hoặc lời thoại là file riêng.
- Gửi PDF không kèm JSON (không `--attach`) là để web đọc bằng Gemini: script từ chối, trừ khi có `--model-read` (chỉ khi người dùng cho phép). `--attach` đi một mình; mỗi lệnh một JSON đề.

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
| `image_missing` | JSON đề không có khung cho ảnh này (server không tự tìm) | Khoanh khung, kiểm bằng `topik crop`, gửi lại JSON chỉ của nhóm đó kèm `boxes` (ảnh trống thì được điền). Chữ của ảnh còn nằm ở đoạn văn thì bỏ bằng `save-group`. Rồi đóng `kept` nếu cờ chưa tự đóng |
| `image_box` | Khung ảnh có thể lệch | Xem trang; sửa bằng `PATCH …/images/{mediaId}` `{box}` |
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

`missing_slot` (đề còn câu trống): đọc lại đúng trang của chỗ trống, gửi JSON của nhóm đó, theo bước 3d của `SKILL.md`. Vẫn còn thì ghi "Cần người xem", không tự tạo câu. `read_two_missing` chỉ có khi web đọc bằng Gemini.

`writing_guide_unreviewed` (phiếu chấm 53, 54 chưa duyệt) luôn còn sau khi bạn xong: duyệt phiếu là việc của người, token bị từ chối.

## Giới hạn

- Tải file: 300 lần mỗi 15 phút. `429` kèm `Retry-After`: script tự chờ.
- `403 insufficient_role`: route cần quyền admin, đừng thử vòng.
- `403 api_token_not_allowed`: xuất bản, ẩn đề, gọi lượt Gemini bóc từ trên server, duyệt từ AI, xuất bản bộ từ. Đó là việc của người.
- `409 vocab_set_not_draft`: token sửa, thêm, xoá từ trên bộ từ đã xuất bản (`published`).
- `403 exam_not_created_by_token`, `409 exam_published`: xoá đề không do token này tạo, hoặc đề đã từng xuất bản. Đừng thử vòng, báo người dùng.
