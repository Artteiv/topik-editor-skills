---
name: topik-exam-upload
description: Use when asked to upload, import or put a TOPIK practice exam (đề luyện thi, đề TOPIK, HOT TOPIK, 실전모의고사) or only some of its question types (bộ câu luyện) from a folder of PDF and MP3 files onto the TOPIK practice website through its API with a tpk_ token, to mix several exams into new ones (trộn đề, xáo đề), or to resume or check such an upload.
---

# Tải đề TOPIK lên web qua API

**Bạn đọc đề và cuốn giải**, ghi thành JSON theo định dạng server đưa. Máy này cắt ảnh, xử lý file nghe, kiểm mọi thứ, gom vào một thư mục (gọi là **gói đề**), rồi gửi gói lên. **PDF không được tải lên**: web chỉ giữ ảnh đã cắt và file nghe. Server so chữ bạn đọc với OCR (Google Document AI) của ảnh trang do script gửi kèm rồi bỏ, gắn cờ ở chỗ lệch. Sau đó bạn kiểm những chỗ máy không tự kiểm được (chữ trong ảnh, gạch chân), xử lý cờ, duyệt nhóm cho tới khi chỉ còn bước xuất bản.

```text
đọc đề → topik cut ─┐
đọc cuốn giải ──────┼→ topik pack → topik push → cờ, lời giải, phiếu chấm → duyệt nhóm
file nghe → topik audio ─┘       (mục 3)              (mục 4–9)
```

**Mỗi trang đọc một lần.** Gửi xong thì chỉ mở trang mà một cờ hay một lệnh kiểm chỉ tới, không đọc lại cả đề để soát: việc đó tốn token mà không bắt thêm lỗi, vì đọc lại thường lặp đúng lỗi cũ. Máy (OCR, checklist) chỉ ra chỗ sai, bạn sửa đúng chỗ đó.

**Xuất bản do người làm**: token API bị từ chối xuất bản, ẩn đề (`403 api_token_not_allowed`), đừng thử. Xoá đề: chỉ đề nháp do chính token này tạo (mục 2).

**Xong khi** và chỉ khi (hoặc khi bước 3 bảo dừng hẳn): `topik flags` không còn cờ mở, mọi nhóm đã duyệt, `topik checklist` hết `error`, trừ những thứ được để lại dưới đây.

Được để lại, mỗi thứ một dòng lý do trong mục "Cần người xem":
- Cờ bạn không tự xử lý được (cần nghe audio, cần sửa trang nguồn, đáp án sách có vẻ sai, `ocr_unavailable`, `structure_changed` nhóm in khác khung). Nhóm có cờ đó thì chưa duyệt được, nên checklist kéo theo `open_flags`, `unconfirmed_group`, `draft_question` **của đúng nhóm đó**: các mục này cũng được để lại.
- Nhóm không có cờ mà `confirm` trả `errors` bạn không tự sửa được (cần nội dung sách không có, cần nghe audio): `unconfirmed_group`, `draft_question` của nhóm đó. Ghi lỗi `confirm` trả về.
- `missing_slot`, chỉ sau khi đã đọc lại đúng trang của chỗ trống một lần theo bước 3f. `points_total` (tổng điểm lệch) của phần thi có câu trống cũng được để lại, nếu số điểm thiếu đúng bằng điểm thể thức của các câu trống; lệch khác thì sửa điểm.
- `writing_guide_unreviewed`: luôn còn, người duyệt phiếu chấm.

Mục `error` nào không ứng với một dòng "Cần người xem" như trên thì chưa xong. Chưa đạt thì làm tiếp, đừng viết báo cáo. Đề 30 cờ là bình thường: mỗi cờ chỉ cần một ảnh cắt và một quyết định.

Mọi lệnh dưới đây là `python3 <skill>/scripts/topik.py …` (gọi tắt `topik`), với `<skill>` là thư mục chứa file này. `topik setup`, `audio`, `mix`, `push` chạy vài phút tới vài chục phút: chạy nền, hoặc đặt thời hạn lệnh ít nhất 30 phút. File JSON (body, phiếu chấm, chữ trong ảnh) tạo bằng công cụ ghi file của bạn, đừng tạo bằng shell (`echo`, `Set-Content`): trên Windows shell làm chữ Hàn thành `?`. Chi tiết route và body: [reference/api.md](reference/api.md).

## 0. Chuẩn bị

1. **Chọn môi trường**: `local` (máy đang chạy API), `dev` (server thử) hoặc `production` (web thật). Người dùng nói môi trường nào thì dùng môi trường đó; không nói thì dùng mặc định (`TOPIK_ENV`, cài lúc chạy lệnh cài; không có thì `dev`). Đứng ở thư mục đề, chạy `topik use <môi trường>`: thư mục bị gắn với môi trường đó (file `.upload/env`), mọi lệnh sau trong thư mục tự dùng nó, nên một đề không bao giờ bị tải nửa nơi này nửa nơi kia. Thư mục đã gắn môi trường khác thì lệnh báo lỗi: đừng xoá `.upload/env`, báo người dùng.
   - Mỗi lệnh in `[môi trường] địa chỉ API` ra stderr. Ghi môi trường vào `upload-log.md`.
   - Token: mỗi môi trường một token, `TOPIK_API_TOKEN_LOCAL`, `_DEV`, `_PRODUCTION` (script tự đọc `~/.config/topik/agent.env`). Không in, không ghi token ra file. Báo `no token for <môi trường>` thì dừng, bảo người dùng chạy lại lệnh cài (mục cuối) và nhập token cho môi trường đó.
   - Địa chỉ API không phải đặt: `dev` đọc ở `https://topik-web.artteiv.workers.dev/api-config.json` (web công bố API nó đang dùng), `local` là `http://localhost:3847`, `production` cần `TOPIK_WEB_URL_PRODUCTION` hoặc `TOPIK_API_URL_PRODUCTION` (báo `no API address` thì dừng, báo người dùng).
   - Script báo `API moved: X -> Y`: web đổi API giữa chừng, script đã tự chuyển sang Y và làm tiếp.
   - Lỗi kết nối (`Connection refused`, hết thời gian) kèm `The web publishes Y`: Y giống địa chỉ vừa lỗi thì API đang không chạy: dừng, báo người dùng địa chỉ đó. Đừng tự đoán địa chỉ khác. Y khác thì chạy lại lệnh vừa lỗi (lệnh ghi không tự chuyển vì có thể đã ghi rồi; kiểm lại trước khi gửi lại). `local` không trả lời thì API trên máy chưa chạy: dừng, báo người dùng.
2. `topik use` in kết quả `whoami`: phải có `"role": "editor"`. Lỗi `401` thì dừng, báo người dùng token của môi trường đó sai hoặc hết hạn.
3. `topik doctor` kiểm bộ công cụ trên máy (cắt ảnh, nghe file). Báo thiếu thì chạy `topik setup` một lần cho mỗi máy: cần `uv`, tải khoảng 2 GB. Báo `uv not found` thì dừng, đưa người dùng lệnh cài `uv` mà script in ra.
4. Mọi file bạn tạo để trong thư mục đề, ở thư mục con `.upload/` (ảnh trang, JSON). Không để ở `/tmp`. **Để nguyên PDF và file nghe gốc** ở thư mục đề tới khi xong: các bước sau (cắt ảnh cờ, trộn đề) còn mở lại chúng.
5. Chạy mọi lệnh `topik` khi đang đứng ở thư mục đề (chuyển vào thư mục đó trước khi chạy). Khi đó script tự ghi mỗi lệnh ghi dữ liệu và lý do đóng cờ vào `upload-log.md` của thư mục đó (file tạo ở bước 2).

## 1. Kiểm tài nguyên trước khi tải

Mở từng file, đừng đoán theo tên. Cần đủ:

| Thứ | TOPIK II | TOPIK I |
|---|---|---|
| Đề PDF | Nghe 1–50, Viết 51–54, Đọc 1–50 (104 câu) | Nghe 1–30, Đọc 31–70 (70 câu) |
| Audio Nghe | một file cho cả phần Nghe, hoặc thư mục track lẻ theo từng câu | như trên |
| Đáp án trắc nghiệm | đủ mọi câu trắc nghiệm | như trên |

Lời thoại, lời giải, bài mẫu Viết thường nằm chung file đáp án ("answers", "정답 및 해설"). Thiếu đề, audio hoặc đáp án thì **dừng**, báo người dùng thiếu gì, chưa tải gì. Chỉ tải vài dạng câu: xem mục "Bộ câu luyện", cần đủ cho các dạng đó thôi.

**Đề đã có trên web chưa**: `topik find-exam "<tên hoặc số kỳ>"`. Lúc gửi, `topik push` tự từ chối câu của đúng file PDF đã có, nhưng nó **không nhận ra đề tải kiểu cũ** (tải kèm PDF, trước 12/2026). Tìm thấy đề trùng thì dừng, hỏi người dùng.

## 2. Mở nhật ký `upload-log.md`

Tạo file ở thư mục đề, theo mẫu [reference/upload-log.md](reference/upload-log.md). Ghi ngay id đề khi có. Mỗi quyết định (sửa chữ, đóng cờ, sửa lỗi in, tự viết nội dung) ghi một dòng: câu nào, đổi gì, căn cứ (trang mấy). Người dùng đọc file này để biết bạn đã làm gì.

Chạy lại sau khi bị ngắt: đọc `upload-log.md` trước, xem trong `.upload/` đã có gì, làm tiếp từ đó. `topik push` chạy lại được: nó nhớ đã gửi tới đâu (`.upload/push.json`, `.upload/media.json`, đừng xoá hay sửa), không tạo đề thứ hai.

**Xoá đề nháp do mình tạo** (`topik delete-exam <id>`): chỉ khi lượt này tạo trùng đề, tạo sai loại (`topik_1`/`topik_2`), hoặc nhập hỏng tới mức sửa lâu hơn làm lại. Id phải nằm trong `upload-log.md` của lượt này; đề khác thì hỏi người dùng, đừng thử. Ghi lý do vào nhật ký. Xoá xong thì sửa gói và chạy lại `topik push`: nó tạo đề mới, file nghe đã lên không phải gửi lại. Lỗi: `403 exam_not_created_by_token` (đề người hay token khác tạo), `409 exam_published` (đề đã xuất bản, không ai xoá được), `409 import_running` (chờ job xong).

## 3. Đọc đề, đóng gói, gửi

`topik formats` lưu prompt và schema vào `.upload/formats/`. Đọc `booklet.prompt.md`, `boxes.prompt.md`, `solution.prompt.md` (và `answer_key`, `script` nếu đáp án, lời thoại là file riêng). Làm đúng theo đó, kể cả chép chữ đúng như in, `<u>…</u>` cho gạch chân, không tự suy đáp án. JSON phải khớp `*.schema.json` cùng thư mục.

### 3a. Đọc đề theo từng phần, cắt ảnh

Mỗi phần một file, để mỗi lần chỉ giữ vài chục trang trong đầu: TOPIK II là Nghe 1–50, Viết 51–54, Đọc 1–50; TOPIK I là Nghe 1–30, Đọc 31–70. Phần dài thì chia nhỏ hơn (ví dụ Đọc 1–25, 26–50), miễn không cắt ngang một nhóm.

1. `topik pages exam.pdf --first N --last M --out .upload/pages` cho trang của phần. Xem từng trang một lần.
2. Ghi `.upload/booklet-<phần>.json`: chỉ `groups` của phần (nhóm, câu, phương án, ngữ liệu), kèm `boxes` cho **mọi** ảnh của phần (ngữ liệu là ảnh, phương án là tranh) theo `boxes.prompt.md`: trang, `box_2d` `[y0, x0, y1, x1]` thang 0–1000 của trang, đích của khung. Ảnh có chữ (biểu đồ, áp phích, email) thì chép chữ theo prompt.
3. `topik cut exam.pdf .upload/booklet-<phần>.json --out .upload/cut`: cắt mọi ảnh đúng như sẽ gửi, tự chỉnh khung sát hình. Xem từng ảnh đã cắt: đủ hình, không lẹm sang câu khác, không dính số ①–④. `problems` khác rỗng (`blank`: khung rơi vào chỗ trắng; `too_small`: khung quá nhỏ; `ink_at_edge`: nét vẽ chạm mép, có thể bị cụt) thì sửa `box_2d`, cắt lại.

### 3b. Đọc cuốn giải

Cuốn giải (đáp án, lời thoại, lời giải, bản dịch, bảng từ, bài mẫu Viết) đọc theo `solution.prompt.md`, từng cụm khoảng 4–6 trang: `topik pages answers.pdf --first N --last M --out .upload/pages`, ghi `.upload/solution-<trang đầu>-<trang cuối>.json`. Câu kéo sang trang sau thì đọc thêm trang đó cho đủ câu, câu bắt đầu ở trang sau thì để cụm sau: mỗi câu nằm trọn trong một cụm.

Đáp án hay lời thoại là file riêng (không phải cuốn giải) thì ghi theo `answer_key.prompt.md`, `script.prompt.md`.

### 3c. File nghe

```bash
topik audio listening.mp3 --type topik_2 --booklet .upload/booklet-listening.json \
  --solution .upload/solution-01-06.json          # hoặc --script; thư mục track lẻ thì đưa thư mục đó
```

Lệnh nối track (nếu là thư mục), chỉnh âm lượng, nén về 64 kbps một kênh, **nghe từ đầu tới cuối** bằng máy này, rồi tìm từng câu: số câu đọc trong băng và lời thoại phải khớp. Mất chừng 5 phút cho một phần Nghe. Kết quả ở `.upload/audio/` (`listening.mp3`, `heard.json`, `report.json`). Xem `verdict`:

| `verdict` | Nghĩa | Làm gì |
|---|---|---|
| `pass` | Đủ mọi câu, chỗ nào cũng khớp | Đi tiếp |
| `listen` | Đủ mọi câu, có mốc máy chưa chắc | Đi tiếp. Ghi các câu có `checked: false` vào "Cần người xem" kèm `reasons` |
| `stop` | Thiếu câu, hoặc dài ngắn bất thường | **Chưa tải.** Đọc `problems`. Sai file, thiếu track: tìm đúng file rồi chạy lại. Không tìm thấy: dừng, báo người dùng file nào thiếu câu mấy |

`--allow-length "<lý do>"` chỉ dùng khi độ dài lạ mà `problems` không báo thiếu câu nào. Bạn không nghe được audio, đừng tự kết luận "chắc vẫn đủ".

### 3d. Đóng gói

```bash
topik pack --title "HOT TOPIK ĐỎ 2020 – Đề 01" --type topik_2 \
  --booklet exam.pdf=.upload/booklet-listening.json \
  --booklet exam.pdf=.upload/booklet-writing.json \
  --booklet exam.pdf=.upload/booklet-reading.json \
  --solution .upload/solution-01-06.json --solution .upload/solution-07-12.json \
  --audio .upload/audio
```

Gói nằm ở `.upload/pack/`. `error` là chưa gửi được: thiếu câu, thiếu đáp án, thiếu ảnh hay ảnh hỏng, tổng điểm khác 100, file nghe chưa đạt. Sửa JSON nguồn rồi chạy lại `topik pack`. `warning` thì xem từng dòng: sửa được thì sửa, còn lại ghi nhật ký. Câu sách thật sự không in thì không tự tạo: dừng, báo người dùng đề thiếu câu nào.

### 3e. Gửi

`topik push`. Lệnh gửi ảnh trang để so chữ, ảnh đã cắt, tạo đề nháp, gửi nội dung, gửi file nghe và kết quả nghe, đặt mốc. In ra `exam` (id đề: ghi ngay vào nhật ký), `openFlags`, `import`, `marks`.

- Đứt mạng, server lỗi, lệnh bị ngắt: chạy lại đúng lệnh đó, nó làm tiếp.
- `already on the web`: câu của file này đã có trên web. Dừng, hỏi người dùng. Chỉ thêm `--allow-duplicate "<lý do>"` khi họ muốn có hai bản.
- `400 invalid_json`: `errors` chỉ đường dẫn từng chỗ sai. Sửa JSON nguồn, đóng gói lại, gửi lại. Chưa ghi gì nên gửi lại an toàn.
- `the pack changed after its content went into exam`: nội dung đã vào đề, server không ghi đè. Sửa thẳng trên đề bằng `save-group`.
- `marks.to_listen`: câu có mốc cần người nghe lại. `marks.unlike_ours`: server đặt mốc khác máy này. Cả hai ghi vào "Cần người xem".

**Cắt đuôi.** Phần Nghe mặc định không cắt đuôi: mỗi câu phát tới mốc đầu của câu kế, nên câu đọc hai lần (TOPIK I) không mất lần sau. Chỉ bật khi người dùng yêu cầu: `topik audio-trim-end <exam> on`.

### 3f. Sau khi gửi

1. `topik solution-check <exam>`: câu của đề không cụm giải nào có, kể cả câu rơi giữa hai cụm. Đọc lại đúng trang, bổ sung bằng `save-group`; sách thật sự không in thì ghi nhật ký.
2. `topik checklist <exam>`. Có `missing_slot` (đề còn câu trống) hoặc cờ `unit_rejected` (nhóm không ghi được, `message` nói lý do): xem lại đúng trang của nhóm đó, sửa gói, `topik delete-exam` rồi `topik push` lại. Lần thứ hai vẫn không được thì **không thử lần ba**: ghi vào "Cần người xem" câu nào, trang nào, lỗi gì.

### Bộ câu luyện (chỉ vài dạng câu của đề)

Người dùng chỉ muốn đưa một phần đề vào kho thì tải **bộ câu luyện**: người học không thấy nó như một đề thi, câu của nó nằm trong phần luyện theo dạng. Đơn vị nhỏ nhất là **đủ mọi câu của một dạng**, ví dụ Nghe II 1–3, Đọc II 19–20.

Làm như trên, khác ba chỗ: chỉ đọc các trang của dạng đó; `topik pack` thêm `--partial` (thiếu câu của một dạng thì báo `missing`); file nghe được là cả phần Nghe hay chỉ đoạn của mấy câu đó, `--booklet` cho `topik audio` biết cần tìm câu nào. Có sẵn file nghe cả phần thì đưa cả file: lệnh nghe hết rồi tự cắt lấy đoạn của các câu đó (`spans` trong kết quả), chỉ đoạn cắt được gửi lên.

### Trộn đề

Có N đề cùng loại (đều `topik_1` hoặc đều `topik_2`) thì tráo cả dạng câu giữa chúng để ra N đề mới, ví dụ Nghe 1–3 của đề 1, Nghe 4–8 của đề 2. Câu giữ nguyên số vì file nghe đọc số câu thành tiếng. File nghe được cắt ở quãng nghỉ giữa hai dạng, nối lại, rồi kiểm lại từ đầu tới cuối.

1. Mỗi đề gốc một thư mục, làm bước 3a–3d (đóng gói) nhưng **chưa gửi**. File nghe gốc phải còn nguyên chỗ cũ. Đề đã tải kiểu cũ không trộn được nếu không còn PDF và JSON trên máy.
2. `topik mix <gói 1> <gói 2> <gói 3> --title "Đề trộn 2020" --out <thư mục mới>`. Ra `mix-1/`, `mix-2/`, `mix-3/` và `mix.json` (đề nào lấy dạng nào từ đâu). `same_questions` khác rỗng: hai đề gốc có câu giống nhau, báo người dùng trước khi gửi. `errors` khác rỗng hay `audio` là `stop`: không gửi đề đó.
3. Mỗi `mix-k/` là một thư mục đề như bình thường: đứng ở đó, `topik use <môi trường>`, mở `upload-log.md`, `topik push`, rồi làm tiếp mục 4–9 (PDF vẫn đọc ở thư mục đề gốc). Đề gốc đã có trên web thì `push` báo trùng: hỏi người dùng, họ đồng ý thì `--allow-duplicate "đề trộn"`.
4. Đọc `usual_points`: phần thi có tổng điểm lệch 100 sau khi trộn thì điểm được đặt lại theo thể thức. Ghi vào nhật ký.

## 4. Kiểm chữ trong ảnh, gạch chân và cờ OCR

`topik checks <exam>` liệt kê ba thứ, kèm số trang và tên PDF. Chỉ xem đúng các trang đó: `topik pages exam.pdf --first N --last N --out .upload/pages`.

- **`pictures`**: từng ảnh của đề. Ảnh có chữ in (biểu đồ, áp phích, câu Viết 53) mà `has_text` là `false` thì chép chữ vào bằng `topik image-text`. Ảnh chỉ là tranh thì bỏ qua. Chữ và số có in thì chép đúng như in. Biểu đồ không in số trên thanh nhưng có thang chia thì được đọc giá trị theo thang: ghi `약` trước mỗi số và thêm một dòng "(không in số trên biểu đồ, giá trị đọc theo thang)". Không có thang thì không ghi số. `text` đã có số không khớp ảnh (máy đọc tự bịa) thì thay theo luật này. Mỗi ảnh có số ước ghi vào "Cần người xem". Câu Viết có ảnh mà ảnh không có chữ thì máy không chấm được và đề không xuất bản được (`writing_ungradable`).
- **`underlines`**: câu hỏi nhắc "밑줄" hoặc đã có `<u>`. So `underlined` với đoạn sách gạch: thiếu, thừa hay lệch thì sửa bằng `topik save-group`, ghi nhật ký. Câu nói "밑줄" mà danh sách rỗng thì server đã có cờ `missing_underline`: sửa ở đây rồi đóng cờ ở bước 6.

- **`ocr`**: cờ của bước so chữ với OCR. Server đã so chữ đề với chữ in trên trang (Google Document AI, một bộ đọc chữ trên ảnh, không hiểu nghĩa nên không tự sửa chữ).
  - **`ocr_mismatch`**: chữ đề (`exam`) khác chữ OCR (`ocr`) ở một chỗ. `topik crop-flags <exam> --out .upload/crops` cắt dòng của mọi cờ trong một lệnh (từ PDF trong thư mục đề) và in mỗi cờ kèm `image`. Xem lần lượt từng ảnh cắt, so với `exam` và `ocr`, quyết định, rồi sang cờ kế. Không mở cả trang khi đã có ảnh cắt. Cờ có `image` rỗng (không có khung) thì mới lưu và xem cả trang `page`.
    - Đề đọc sai: sửa trường `field` bằng `topik save-group` cho đúng chữ in. Lưu xong, nếu chữ mới khớp OCR thì cờ tự đóng (`topik flags` không còn cờ đó). Cờ vẫn mở vì OCR cũng đọc sai một chữ khác trên dòng đó thì đóng `kept`.
    - OCR đọc sai, ảnh cho thấy đề đúng: đóng `kept`.
    - Lỗi in của sách: sửa cho đúng theo quy tắc, rồi đóng `kept` (chữ đã sửa không bao giờ khớp OCR nên cờ không tự đóng). Ghi nhật ký là lỗi in.
  - **`ocr_page_range`**: chữ của nhóm khớp trang khác (`message` ghi khoảng trang) hơn trang nguồn đang ghi. API không sửa được trang nguồn. Xem trang đang ghi và trang trong `message`:
    - Chữ và ảnh của nhóm vẫn đúng với trang in: đóng `kept`, ghi vào "Cần người xem": nhóm câu mấy, trang nguồn ghi sai, trang đúng là bao nhiêu.
    - Chỉ là nhiễu (nhóm đúng là ở trang đang ghi): đóng `dismissed`.
  - **`ocr_unavailable`**: server chưa so được chữ, ví dụ Google lỗi. Không tự đóng: chưa ai so chữ của đề. Ghi vào "Cần người xem".

Chỗ sai chữ khác chỉ sửa khi gặp lúc đang xem trang vì một lý do trên, hoặc khi có cờ. Không đọc lại trang để soát lỗi của chính mình.

## 5. Đáp án

`topik answers <exam>` so với bảng đáp án in trong file đáp án, đủ mọi câu trắc nghiệm. Lệch thì theo bảng đáp án in, sửa bằng `save-group`, ghi nhật ký. Bảng đáp án có vẻ sai (lời giải cùng sách nói khác) thì **không tự đổi**: giữ bảng đáp án, ghi vào mục "Cần người xem" của báo cáo.

## 6. Cờ

`topik flags <exam>`. Cờ OCR đã xử lý ở bước 4. Các cờ còn lại xử lý **từng cờ một**, mỗi cờ có căn cứ từ ảnh trang hoặc trang đáp án. Không đóng cờ hàng loạt.

| Kết quả | Khi nào |
|---|---|
| `applied` | Dùng bản đề xuất của cờ (`suggestion`), đã đối chiếu là đúng |
| `kept` | Giữ nội dung hiện tại, đã đối chiếu là đúng (hoặc đã tự sửa đúng bằng `save-group`) |
| `dismissed` | Cờ không đúng sự thật (ví dụ báo thiếu gạch chân mà sách không gạch) |

**`structure_changed`**: file chia nhóm khác khung đề (`message` ghi khoảng câu đọc được và khung). Xem trang in của các câu đó:
- Sách chỉ in khác cách trình bày, câu và nội dung vẫn đúng nhóm của khung (ví dụ in lại lời dẫn trên từng câu): đóng `kept`, `--why` ghi trang và cách sách in.
- Nhóm in thật sự khác khung (lời dẫn khác, câu thuộc nhóm khác): không đóng, ghi vào "Cần người xem": câu mấy, sách chia nhóm thế nào.

Đóng cờ bằng `topik resolve <exam> <flag> <kết quả> --why "<căn cứ>"`, ví dụ `--why "ảnh cắt trang 9: OCR đọc sai"`. Script tự ghi mỗi cờ một dòng vào nhật ký. Căn cứ không chép chữ đề. Cờ tự đóng sau `save-group` thì ghi dòng sửa ở mục "Sửa sau khi gửi".

## 7. Nội dung còn thiếu: lời giải, bản dịch

`topik gaps <exam>` liệt kê cả câu trắc nghiệm (`mcq`, `order`, `insert`) lẫn câu Viết 51–54 (`short_answer`, `essay`) còn thiếu (`missing`): `explanation` (lời giải / phân tích), bản dịch theo câu của một trường (`prompt`, `passage_text`…; trường của nhóm ghi `group.<trường>`, chỉ ở câu đầu nhóm; trường có câu dịch đã cũ cũng tính là thiếu), `options` (phương án chữ chưa dịch của `mcq`), `accepted_answers` (câu 51–52 chưa có đáp án chấp nhận), `model_answer` (câu 53–54 chưa có bài mẫu). Mỗi dòng kèm `"type"` và ngữ cảnh cần để viết: `question`, `group` (ở dòng đầu nhóm), `instruction` và `picture_text` (để hiểu câu, không dịch), `keep` và `group_keep` (bản dịch còn đúng phải gửi lại); riêng câu trắc nghiệm có `correct_option` và `options` (phương án của `order`, `insert` là ký hiệu, không dịch), câu `short_answer` có `blank_labels` và `accepted_answers`, câu `essay` có `char_range` và `model_answer` (không có khoá `options`). Lệnh in danh sách ngắn, chi tiết ghi ở `.upload/gaps.json`: đọc file đó theo từng nhóm. Đề thiếu kịch bản Nghe mà đã có kết quả STT (`status = done`) và được người dùng cho phép dựng từ STT thì dùng `topik listening-stt <exam>` rồi `topik auto-audio-marks <exam>` (xem skill `topik-exam-postprocess`), và phải chốt xong `transcript` + `model_answer` trước khi viết `gaps` và bóc từ.

**Được tự viết không.** Yêu cầu của người dùng nói rõ bạn được tự viết lời giải, bản dịch thì viết theo dưới đây. Câu chung như "tự quyết", "làm tới khi xong" không tính là cho phép. Yêu cầu không nói gì thì **đừng hỏi giữa chừng** (hỏi là dừng việc): không tự viết, ghi số câu và trường còn thiếu vào "Cần người xem", làm tiếp, rồi hỏi trong báo cáo: bạn tự viết hay họ chuẩn bị tài liệu.

**Cách viết**, mỗi nhóm một lần `save-group`, chỉ gửi câu có trong `gaps`:

1. Nguồn là dòng của câu đó trong `gaps`, không cần lệnh nào khác. Chỉ mở ảnh trang (`topik pages`) khi đáp án nằm ở tranh, ảnh mà chữ không đủ để giải thích, ví dụ câu chọn tranh phần Nghe. Không bịa ngoài đề, đáp án, lời thoại. Đáp án có vẻ sai (hoặc câu 51–54 còn thiếu `accepted_answers` / `model_answer` mà không được phép tự soạn) thì không viết câu đó, ghi "Cần người xem".
2. `explanation`: tiếng Việt, chữ thường (không markdown):
   - **Câu trắc nghiệm**: đúng ba dòng tiêu đề của khung admin, mỗi bước 1–3 câu:
     ```text
     1. Dạng câu: …
     2. Phân tích câu: … (ý chính, câu hay từ quyết định đáp án)
     3. Đáp án và cụm đáng học: ② vì …; các phương án khác sai vì …. Cụm đáng học: 쌀이 떨어지다 (hết gạo), …
     ```
     **Câu ngữ pháp hoặc từ gần nghĩa bắt buộc phân biệt nghĩa, điều kiện kết hợp (ngôi chủ ngữ, thì, thức câu trần thuật/mệnh lệnh/thỉnh dụ, câu âm/dương) hoặc sắc thái của đáp án đúng so với từng phương án bẫy**, không chỉ dịch nghĩa phương án.
   - **Câu 51–52 (`short_answer`)**: phân tích ngữ cảnh câu trước – câu sau của mỗi chỗ trống (`㉠`, `㉡`), cấu trúc ngữ pháp / liên từ cần điền và mức kính ngữ khớp `accepted_answers`.
   - **Câu 53–54 (`essay`)**: phân tích bố cục Mở – Thân – Kết, dàn ý triển khai từng câu hỏi phụ của đề / số liệu biểu đồ (câu 53) và các khung câu học thuật đáng học trong `model_answer`.
3. `sentenceTranslations`: object theo trường, mỗi trường một mảng câu `{"ko", "vi", "source": "ai"}` (gồm cả `passage_text` của câu 51–52 và `prompt`/`passage_text`/`given_sentence`/`labeled_items` của câu 53–54; không có khoá `model_answer`). `ko` chép đúng một câu của trường đó trong `question` hay `group`, bỏ mọi thẻ (`<u>`, `<b>`): server từ chối câu không có trong trường (`400 sentence_translation_text_mismatch` kèm `field`, `index`; sửa `ko` cho khớp rồi gửi lại). Lời thoại (`transcript`) thêm `"speaker"` như in (`남자`, `여자`), `ko` không gồm nhãn người nói. Server **thay cả object**: bắt đầu từ `keep` của câu (`group_keep` của nhóm). Trường còn thiếu thì thêm; trường đã có một phần thì giữ các câu trong `keep`, chỉ thêm câu chưa có, xếp theo thứ tự câu trong trường. `keep` đã bỏ câu dịch cũ: chép lại câu cũ là bị `400`.
4. `options` (**chỉ cho câu trắc nghiệm `mcq`, `order`, `insert`**): gửi lại đủ 4 phương án từ `options` của `gaps` (đừng lấy `text` từ chỗ khác: `gaps` đã giải ký tự `&amp;`, server tự mã hoá lại). Phương án thiếu của `mcq` thì điền `translation` và `"translationSource": "ai"`; phương án đã có bản dịch thì giữ nguyên. Phương án ảnh không dịch. **Cấm gửi `"type"`, `"options"` hay `"correctOption"` cho câu 51–54 trong `save-group`** (server chặn `400 question_type_invalid`).
5. Nhóm chỉ thiếu bản dịch của trường nhóm vẫn gửi `"questions": []` (bắt buộc).
6. Không viết `glossary` (bảng từ chỉ lấy từ sách) và `translation` (bản dịch cả đoạn). Không gắn nhãn gì thêm ngoài `source`.

Ví dụ body ở [reference/api.md](reference/api.md#viết-lời-giải-bản-dịch). Viết xong chạy lại `topik gaps`: chỉ còn câu đã ghi "Cần người xem". Nhật ký mục "Tự quyết" ghi số câu và trường đã viết, không chép nội dung.

## 8. Phiếu chấm câu Viết 53, 54

AI của web chấm bài Viết dựa vào phiếu chấm, nên phiếu phải sát đề. Mỗi câu một phiếu, gồm:
- `subQuestions`: câu hỏi phụ đề bắt trả lời (`s1`, `s2`…);
- `dataPoints`: dữ kiện phải nêu, ví dụ số liệu biểu đồ câu 53 (`d1`, `d2`…).

Tối đa 10 mục mỗi danh sách, mỗi mục tối đa 500 ký tự.

1. Chỉ xem trang của câu 53, 54 và trang lời giải, bài mẫu của hai câu đó. `topik text <exam> --area 쓰기` cho số trang và `question_id`.
2. Câu hỏi phụ lấy từ đề bài in (gạch đầu dòng, câu hỏi con). Dữ kiện câu 53 lấy từ chữ trong biểu đồ: chép từ cùng nguồn với chữ trong ảnh ở bước 4, nhập cả hai. Đối chiếu bài mẫu trong sách giải để không sót ý. **Không thêm ý ngoài đề.**
3. Người dùng báo không có sách giải thì bạn tự soạn phiếu từ đề bài.
4. Ghi file `.upload/guide-53.json`, `.upload/guide-54.json` dạng `{"subQuestions": [{"id": "s1", "text": "…"}], "dataPoints": [{"id": "d1", "text": "…"}]}`, rồi `topik writing-guide <question_id> --body <file>`.
5. Phiếu cần admin duyệt trước khi xuất bản. **Luôn** ghi vào mục "Cần người xem" của báo cáo: phiếu chấm câu 53, 54, lấy từ đâu (đề và sách giải, hay tự soạn).

## 9. Duyệt nhóm và kiểm cuối

1. Nhóm nào không còn cờ mở: `topik confirm <exam> <group>`. Lỗi trả về (`errors`) thì sửa rồi duyệt lại.
2. Có phần Nghe: `topik audio-marks <exam>`: trong `units`, đơn vị nào `startMs` là `null`, hoặc `status` là `auto` mà `reasons` không rỗng, thì ghi vào báo cáo. Bạn không nghe được audio, đừng tự sửa mốc.
3. `topik checklist <exam>`: mọi `error` phải hết, trừ những thứ "Được để lại" ở đầu file, mỗi thứ có dòng "Cần người xem". `warning` còn lại thì ghi vào báo cáo.

## 10. Báo cáo cho người dùng

Chỉ viết khi đã đạt điều kiện **Xong khi** ở đầu file. Chạy lại `topik flags` và `topik checklist` ngay trước khi viết để chắc.

Viết tiếng Việt, ngắn, theo thứ tự:

1. Id và tên đề, trạng thái: bản nháp, chờ người xuất bản. Còn `error` nào khác `writing_guide_unreviewed` thì ghi "còn chặn xuất bản" và liệt kê mọi mã, kèm câu hay nhóm.
2. **Còn thiếu hoặc cần người xem**: việc gì, câu nào, vì sao. Luôn có dòng phiếu chấm câu 53, 54.
3. **Tự quyết**: liệt kê số câu theo từng loại (sửa chữ sau khi gửi, lỗi in đã sửa, cờ đã đóng, nội dung tự viết). Không kể lại nội dung.
4. Đường dẫn `upload-log.md`.

## Không làm

- Không xuất bản, ẩn đề. Không gọi route `DELETE` nào khác ngoài `topik delete-exam` cho đề nháp mình tạo (mục 2).
- Không dùng trình duyệt hay giao diện web. Chỉ dùng API.
- Không sửa nội dung khi chưa xem ảnh trang tương ứng.
- Không đổi đáp án mà bảng đáp án in không nói vậy.
- Không chép nội dung đề vào log hay báo cáo (có bản quyền). Ghi số câu, id. JSON đề chỉ để trong `.upload/` của thư mục đề.
- Không tải PDF lên web, không để web đọc PDF bằng Gemini (`topik import --model-read`, tốn tiền) khi yêu cầu của người dùng chưa cho phép rõ.
- Không gửi (`topik push`) khi `topik pack` còn `error` hay file nghe có `verdict` `stop`. Không sửa tay `pack/`, `report.json`, `push.json` để vượt qua.
- Không xoá bảng từ (`glossary`), bản dịch theo câu (`sentenceTranslations`), bản dịch phương án (`options[].translation`), bản dịch (`translation`): không gửi các trường này rỗng hay `null` trong `save-group`. Gửi `options` là thay cả 4 phương án: giữ nguyên `translation`, `translationSource` đang có. Sửa chữ (đoạn văn, câu hỏi, lời thoại) thì **không gửi** `sentenceTranslations`: server tự đánh dấu câu dịch cũ, `topik gaps` báo lại để viết ở bước 7; chép lại bản dịch cũ từ `topik exam` là bị `400`. Nghi là máy tự sinh, sách không in thì để nguyên, ghi "Cần người xem".

## Dấu hiệu đang làm sai

| Ý nghĩ | Thực tế |
|---|---|
| "Để chắc ăn, đọc lại cả đề so với trang" | Tốn token, đọc lại lặp đúng lỗi cũ. Chỉ xem trang mà `checks` hay cờ chỉ tới. |
| "Đọc cả đề một lượt rồi ghi một file" | Ghi theo phần (bước 3a), cắt và xem ảnh của phần đó xong mới sang phần sau. |
| "Ảnh khó khoanh, bỏ `boxes` cho server tự tìm" | Server không tìm, `topik pack` báo `no picture`. Khoanh và kiểm bằng `topik cut`. |
| "File nghe báo `stop` nhưng tên file đúng, cứ tải" | File thiếu câu là chuyện có thật (file bị cụt cuối, lẫn track). Nói cho người dùng, chưa tải. |
| "Tải cả PDF lên cho chắc" | Không cần, tốn chỗ lưu. Script đã gửi ảnh trang để so chữ. |
| "Cờ này chắc ổn, đóng hết cho xong" | Mỗi cờ một căn cứ, ghi nhật ký. |
| "Đáp án sách có vẻ sai, sửa luôn" | Ghi vào "Cần người xem", không tự sửa. |
| "Sách in sai, chép y như sách cho trung thành" | Sửa cho đúng (chính tả, ký hiệu lặp, lời dẫn lệch), ghi mục "Lỗi in đã sửa". Đáp án thì không tự sửa. |
| "Còn nhiều cờ quá, ghi 'cần kiểm tra' rồi báo cáo" | Chưa xong. Mỗi cờ: một ảnh cắt hay một trang, một quyết định. Chỉ để lại cờ có lý do bạn không tự xử lý được. |
| "Bản dịch này sách không in, máy tự sinh, xoá đi" | Không xoá. Ghi "Cần người xem", người quyết. |
| "Lưu cả đề ra JSON rồi đọc hết" | Dùng `topik text --numbers` cho đúng câu cần xem. |

## Cập nhật skill

Người dùng bảo cập nhật skill này thì chạy lệnh cài lại với cờ cập nhật. Lệnh tải bản mới nhất từ GitHub (`Artteiv/topik-editor-skills`), thay skill ở chỗ đã cài, giữ token và môi trường mặc định, không hỏi gì:

- macOS, Linux: `bash <(curl -fsSL https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.sh) --update`
- Windows (PowerShell): `& ([scriptblock]::Create((irm https://raw.githubusercontent.com/Artteiv/topik-editor-skills/main/install.ps1) -replace '^\uFEFF')) -Update`

Xong thì báo người dùng mở phiên agent mới để dùng bản mới. Lệnh báo chưa có token hay chưa có Python thì báo người dùng tự chạy lệnh cài không có cờ cập nhật (lệnh đó hỏi môi trường mặc định và token từng môi trường; bạn không chạy được vì nó hỏi trên terminal). Người dùng muốn thêm hay đổi token một môi trường cũng chạy lệnh đó: Enter để giữ token cũ của môi trường khác.
