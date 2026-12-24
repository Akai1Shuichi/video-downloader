# TODO — VIDEO DOWNLOADER MVP 1

Tool Python CLI tải video công khai từ Facebook, Instagram, TikTok và Douyin bằng `yt-dlp` + FFmpeg.

> Làm tuần tự từ trên xuống. Chỉ chuyển phase khi toàn bộ mục **Hoàn thành khi** của phase hiện tại đã đạt.

---

## PHASE 0 — Khởi tạo project

- [x] Tạo project Python theo `src layout`.
- [x] Tạo `pyproject.toml` và yêu cầu Python 3.10+.
- [x] Cài dependencies: `yt-dlp`, `typer`, `rich`, `pytest`, `ruff`.
- [x] Cài FFmpeg và ffprobe trên máy phát triển.
- [x] Tạo `.gitignore` cho `.venv`, cache, log, `downloads/` và file media.
- [x] Tạo các thư mục `src/video_downloader`, `tests`, `downloads`, `logs`.
- [x] Tạo command `video-downloader --version`.

**Hoàn thành khi:**

- [x] Import được package `video_downloader`.
- [x] `ruff check .` chạy thành công.
- [x] `pytest` chạy thành công.

---

## PHASE 1 — Kiểm tra môi trường

- [x] Tạo command `video-downloader doctor`.
- [x] Kiểm tra phiên bản Python.
- [x] Kiểm tra có import được `yt-dlp`.
- [x] Kiểm tra `ffmpeg` có trong PATH.
- [x] Kiểm tra `ffprobe` có trong PATH.
- [x] Kiểm tra thư mục output có quyền ghi.
- [x] Hiển thị hướng dẫn sửa khi một dependency bị thiếu.

**Hoàn thành khi:**

- [x] `doctor` trả trạng thái rõ ràng cho từng thành phần.
- [x] Trả exit code khác `0` nếu môi trường chưa sẵn sàng.

---

## PHASE 2 — Tải video cơ bản

- [x] Tạo command `video-downloader download <url>`.
- [x] Tạo `DownloaderService`.
- [x] Tạo adapter gọi `yt_dlp.YoutubeDL` từ Python.
- [x] Tải format `best` trong phiên bản đầu tiên.
- [x] Lưu file mặc định vào `./downloads`.
- [x] Cho phép truyền `--output` hoặc `-o`.
- [x] Trả đường dẫn file sau khi tải thành công.
- [x] Xử lý URL sai mà không in traceback khó hiểu.

**Hoàn thành khi:**

- [x] Tải thành công ít nhất một video public.
- [x] File đầu ra tồn tại, có dung lượng lớn hơn `0` và phát được.

---

## PHASE 3 — URL và metadata

- [x] Chỉ chấp nhận URL `http` hoặc `https`.
- [x] Chuẩn hóa URL và hostname.
- [x] Nhận diện sơ bộ Facebook, Instagram, TikTok, Douyin hoặc `other`.
- [x] Tạo model `DownloadRequest`.
- [x] Tạo model `VideoMetadata`.
- [x] Tạo model `DownloadResult`.
- [x] Map dữ liệu thô của `yt-dlp` sang các model nội bộ.
- [x] Tạo command `video-downloader info <url>`.
- [x] Hiển thị title, platform, uploader, duration và video ID.
- [x] Thêm option `--json`.

**Hoàn thành khi:**

- [x] `info` đọc được metadata mà không tải video.
- [x] Có unit test cho URL hợp lệ, URL sai và short link.

---

## PHASE 4 — Tên file và output an toàn

- [x] Làm sạch ký tự không hợp lệ trong tên file.
- [x] Giới hạn độ dài tên file.
- [x] Giữ video ID trong tên để tránh trùng.
- [x] Hỗ trợ chữ tiếng Việt và emoji.
- [x] Ngăn `../`, path traversal và đường dẫn tuyệt đối trong filename.
- [x] Tự tạo output directory nếu chưa tồn tại.
- [x] Xác định chính sách khi file đã tồn tại.
- [x] Giữ file `.part` để có thể resume tải.

**Hoàn thành khi:**

- [x] Title có ký tự đặc biệt không làm tool crash.
- [x] Không thể ghi file ra ngoài output directory.
- [x] Hai video cùng title không ghi đè lên nhau.

---

## PHASE 5 — Chọn chất lượng và FFmpeg

- [x] Thêm `--quality best`.
- [x] Thêm `--quality 1080`.
- [x] Thêm `--quality 720`.
- [x] Thêm `--quality 480`.
- [x] Chọn format tốt nhất không vượt quá độ phân giải yêu cầu.
- [x] Thêm fallback nếu nguồn không có đúng độ phân giải.
- [x] Ưu tiên MP4/H.264/AAC khi nguồn cung cấp.
- [x] Ghép video và audio bằng FFmpeg khi chúng là hai stream riêng.
- [x] Dùng ffprobe kiểm tra output có video stream.
- [x] Kiểm tra output có audio stream nếu nguồn có audio.

**Hoàn thành khi:**

- [x] `--quality 720` không tải video cao hơn 720p.
- [x] File ghép phát được cả hình và tiếng.
- [x] Thiếu FFmpeg có thông báo lỗi riêng.

---

## PHASE 6 — Progress, retry và error handling

- [x] Tạo progress hook cho `yt-dlp`.
- [x] Hiển thị trạng thái đọc metadata.
- [x] Hiển thị phần trăm, dung lượng, tốc độ và ETA khi tải.
- [x] Hiển thị trạng thái ghép media.
- [x] Hiển thị kết quả hoàn thành.
- [x] Thêm `--quiet`.
- [x] Retry hữu hạn cho timeout và lỗi mạng tạm thời.
- [x] Thêm backoff giữa các lần retry.
- [x] Không retry URL sai, video private hoặc login required.
- [x] Xử lý `Ctrl+C` sạch sẽ.
- [x] Không hiển thị traceback trừ khi bật debug.

### Error code cần có

- [x] `INVALID_URL`
- [x] `UNSUPPORTED_SITE`
- [x] `VIDEO_UNAVAILABLE`
- [x] `LOGIN_REQUIRED`
- [x] `RATE_LIMITED`
- [x] `NETWORK_ERROR`
- [x] `FFMPEG_MISSING`
- [x] `POSTPROCESS_ERROR`
- [x] `WRITE_ERROR`
- [x] `UNKNOWN_ERROR`

**Hoàn thành khi:**

- [x] Mỗi nhóm lỗi có thông báo và exit code phù hợp.
- [x] Retry không tạo vòng lặp vô hạn.
- [x] CLI không treo im lặng khi đang xử lý.

---

## PHASE 7 — Kiểm thử bốn nền tảng

### Unit test offline

- [x] Test URL validator.
- [x] Test platform detector.
- [x] Test filename sanitizer.
- [x] Test format selector.
- [x] Test metadata mapper.
- [x] Test error mapper.
- [x] Mock `yt-dlp`; unit test không gọi Internet.

### Smoke test thủ công

- [x] Facebook public video: metadata + download + audio.
- [x] Instagram public Reel: metadata + download + audio.
- [x] TikTok public video: metadata + download + audio.
- [x] Douyin public video: metadata + download + audio.
- [x] Thử short link nếu nền tảng có short link.
- [ ] Thử `best`, `720` và fallback.
- [x] Thử URL sai.
- [ ] Thử video đã xóa hoặc không public.
- [x] Đánh dấu integration test dùng mạng để không chạy mặc định trong CI.

**Hoàn thành khi:**

- [x] Cả bốn nền tảng có ít nhất một URL public hoạt động tại thời điểm release.
- [x] Unit test chạy được khi không có Internet.

---

## PHASE 8 — Đóng gói MVP 1

- [ ] Tạo entry point `video-downloader`.
- [ ] Viết README hướng dẫn cài Python và FFmpeg.
- [ ] Viết ví dụ cho `doctor`, `info` và `download`.
- [ ] Ghim khoảng phiên bản dependency phù hợp.
- [ ] Tạo lock file theo package manager đã chọn.
- [ ] Thêm CI chạy Ruff và pytest.
- [ ] Test trên Linux.
- [ ] Test trên Windows.
- [ ] Cài thử trong một virtual environment sạch.
- [ ] Chạy lại toàn bộ smoke test trước release.
- [ ] Gắn version `0.1.0` cho MVP 1.

**Hoàn thành khi:**

- [ ] Người khác làm theo README và tải được một video public.
- [ ] `doctor`, `info`, `download` hoạt động trong môi trường sạch.
- [ ] Toàn bộ acceptance checklist bên dưới đã được tick.

---

## ACCEPTANCE CHECKLIST MVP 1

- [ ] Tool hoạt động bằng Python CLI.
- [ ] Hỗ trợ Facebook public video.
- [ ] Hỗ trợ Instagram public Reel.
- [ ] Hỗ trợ TikTok public video.
- [ ] Hỗ trợ Douyin public video.
- [ ] Xem metadata trước khi tải.
- [ ] Chọn được `best`, `1080`, `720`, `480`.
- [ ] Có fallback khi thiếu độ phân giải yêu cầu.
- [ ] File đầu ra phát được.
- [ ] Có audio khi nguồn có audio.
- [ ] Tên file và output path an toàn.
- [ ] Có progress, retry hữu hạn và xử lý `Ctrl+C`.
- [ ] Có thông báo riêng cho các lỗi chính.
- [ ] Không log cookie, token hoặc Authorization header.
- [ ] Unit test chạy offline.
- [ ] README đủ để cài và sử dụng.

---

## VIỆC LÀM NGAY — SPRINT ĐẦU TIÊN

Chưa làm web, API hoặc queue. Chỉ hoàn thành năm việc sau:

- [x] Khởi tạo `pyproject.toml` và cấu trúc `src/`.
- [x] Cài `yt-dlp`, Typer, Rich, pytest, Ruff và FFmpeg.
- [x] Viết command `doctor`.
- [x] Viết `download <url>` cho happy path.
- [x] Tải thử một video public và kiểm tra file bằng ffprobe.

---

## KẾ HOẠCH — VIETSUB + LỒNG TIẾNG

**Mục tiêu:** một lệnh `video-downloader dub "<link hoặc file>"` tải video, nhận diện lời nói, dịch sang tiếng Việt, tạo giọng đọc và xuất MP4 có phụ đề + lồng tiếng.

**Ngoài phạm vi:** tự đăng bài, xóa watermark/logo, né kiểm tra bản quyền. Chỉ dùng với video bạn có quyền dùng lại.

**Nguyên tắc:** mỗi khâu (nghe, dịch, đọc, ghép) là một module thay được. Kết quả trung gian nằm trong `<tên>.work/`; sửa `vi.srt` rồi chạy lại thì tool dùng bản đã sửa.

Nhãn `[Opus]`/`[Sonnet]` là model dùng để **code** bước đó.

### Mốc A — Luồng mỏng chạy từ đầu đến cuối

Nghiệm thu: chạy `dub` với một link ngắn, nhận được MP4 xem được, có phụ đề và giọng Việt khớp nhau.

- [x] **A1. Khung pipeline.** [Opus] — `src/video_downloader/dubbing/` và lệnh `dub`. Kết quả: test offline đạt (`tests/test_dubbing.py`), FFmpeg xuất được video dọc và ngang có phụ đề tiếng Việt. Nghe, dịch và đọc mới chạy bằng dịch vụ giả.
- [x] **A2. Cài thư viện và chạy thật.** [Opus] — `dub downloads/aiChina.mp4 --preview 60` chạy trọn: SenseVoice → Gemini → ViBi (CapCut "Nam Trầm") → MP4. Đo thật cho 12 câu: CapCut 15 credit, MiniMax `speech-2.8-hd` 718 credit. Edge TTS bị ngắt kết nối, Gemini TTS miễn phí chỉ 10 câu/ngày.
  - Phụ đề Việt đè lên phụ đề Trung có sẵn → B3 nên làm sớm. Chưa chạy video dài.
- [ ] **A3. Chạy từ link thật.** [Sonnet] — mỗi nền tảng một link public, ghi kết quả vào đây.

### Mốc B — Chất lượng đủ dùng

Nghiệm thu: xem hết một video 1–3 phút mà không phải sửa tay quá vài câu.

- [x] **B1. Dịch bằng AI theo ngữ cảnh.** [Opus] — `dubbing/gemini.py`, model `gemini-helium`, key trong `.env`. Đã dịch thật 12 câu của `aiChina.mp4`; vài câu nghe sai vẫn dịch sai theo.
- [x] **B5. App trên máy.** [Opus] — lệnh `ui`, PyQt6, code ở `src/video_downloader/desktop/`, test `tests/test_desktop.py`. Ba trang: Tải video, Vietsub, Cài đặt. Kiểu dáng theo Editor Video AI (`TOOL/Editor AI App`), màu nhấn vàng đậm; mọi màu nằm trong `TOKENS` của `desktop/theme.py`. Quy tắc UX: xem skill `desktop-ux` của app đó.
- [x] **B6. Lấy lời thoại bằng OCR.** [Opus] — `dubbing/screen_text.py`, PP-OCRv4 qua onnxruntime, chọn trong app hoặc `--ocr`. 60 giây đầu của `aiChina.mp4`: đúng cả 25 câu, mất khoảng 10 giây. Chỉ đọc chữ nằm giữa, ở nửa dưới hình. 
- [ ] **B2. Tách câu dài.** [Opus] — dùng word timestamps để chia đoạn quá dài; SenseVoice cũng trả `timestamps` theo token.
- [x] **B3. Che phụ đề gốc.** [Opus] — `build_covers` trong `screen_text.py` tìm vùng chữ, `_cover_filters` trong `media.py` làm mờ đúng vùng và đúng lúc; phụ đề Việt nằm đè đúng chỗ. Bật trong app hoặc `--cover`.
- [x] **B4. Tải link cho đúng.** [Opus] — chất lượng tính theo cạnh ngắn (sửa lỗi TikTok 480p), Douyin tải theo chất lượng đã chọn, có tiến độ, báo đúng khi video riêng tư, nhận link `modal_id`. Đã tải thật cả 4 nền tảng.

### Mốc C — Làm nhiều video

Nghiệm thu: đưa một file danh sách link, tool xử lý lần lượt, link lỗi không làm dừng cả lô.

- [ ] **C1. Lệnh chạy theo danh sách.** [Sonnet] — đọc file `.txt`, in bảng tổng kết.

**Thứ tự phụ thuộc:** A1 → B1 → A2 → A3 → B2–B4 (độc lập nhau) → C1.

---

## SAU MVP 1 — CHƯA LÀM

- [ ] MVP 2: FastAPI và job API local.
- [ ] MVP 3: Web UI, preview metadata và progress realtime. (Tạm bỏ: dùng app trên máy, xem B5.)
- [ ] MVP 4: Redis, worker queue, object storage và deploy.
- [ ] MVP 5: Plugin/adapters riêng và tải playlist có giới hạn.

---

## DEFINITION OF DONE CHO MỖI TASK

Một task chỉ được tick khi:

- [ ] Code đã chạy đúng happy path.
- [ ] Lỗi chính đã được xử lý.
- [ ] Có test phù hợp hoặc checklist kiểm tra thủ công.
- [ ] `ruff check .` không báo lỗi.
- [ ] `pytest` chạy thành công.
- [ ] Không commit video, log, token hoặc dữ liệu nhạy cảm.
- [ ] Thay đổi quan trọng đã được ghi vào README.
