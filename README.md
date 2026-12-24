# Video Downloader

Python CLI tải video công khai bằng `yt-dlp` và FFmpeg. Dự án yêu cầu Python 3.10 trở lên.

> Chỉ tải nội dung công khai mà bạn sở hữu hoặc có quyền tải. Tool không vượt đăng nhập,
> DRM hay cơ chế bảo vệ của nền tảng.

## Cài đặt cho môi trường phát triển

FFmpeg và ffprobe phải có trong `PATH`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
```

Kiểm tra cài đặt:

```bash
video-downloader --version
video-downloader doctor
video-downloader info "URL"
video-downloader download "URL"
ruff check .
pytest
```

Mặc định, `doctor` kiểm tra quyền ghi của thư mục `./downloads`. Có thể kiểm tra một thư
mục khác bằng `video-downloader doctor --output <thư-mục>`.

Tải một video public ở chất lượng kết hợp tốt nhất mà nguồn cung cấp:

```bash
video-downloader download "URL"
video-downloader download "URL" --output ./my-downloads
video-downloader download "URL" --filename "Tên tùy chỉnh 🎬"
video-downloader download "URL" --quality 720
video-downloader download "URL" --quiet
```

### Hỗ trợ Douyin (TikTok Trung Quốc) tự động

Douyin áp dụng cơ chế xác thực phức tạp (`a_bogus`, `ttwid`). Tool đã tích hợp sẵn cơ chế **tự động phân giải qua trình duyệt (Browser Fallback)**:

- Bạn chỉ cần chạy lệnh tải bình thường: `video-downloader download "DOUYIN_URL"`. Nếu yt-dlp gặp hạn chế, tool sẽ tự động khởi động một tiến trình trình duyệt ngắn hạn để bắt luồng video gốc không đóng dấu và lưu lại cookie cho các lần sau.
- Bạn cũng có thể tự động lấy và làm mới cookie bất kỳ lúc nào bằng lệnh:
  ```bash
  video-downloader fetch-cookie
  ```
  Lệnh này sẽ tự mở trình duyệt 4 giây để lấy cookie phiên Douyin hợp lệ và ghi vào file `cookies.txt`.
- Hoặc nếu bạn muốn dán cookie thủ công từ DevTools:
  ```bash
  video-downloader set-cookie "cookie_string_here"
  ```
- Hoặc truyền trực tiếp file cookie hoặc lấy từ profile trình duyệt:
  ```bash
  video-downloader download "DOUYIN_URL" --cookies cookies.txt
  video-downloader download "DOUYIN_URL" --cookies-from-browser chrome --browser-profile Default
  ```

Sau khi thành công, command in ra đường dẫn tuyệt đối của file đã tải.

Tên file được làm sạch để chạy trên Windows, macOS và Linux, nhưng vẫn giữ Unicode và
emoji. Video ID luôn được thêm vào tên để hai video trùng tiêu đề không ghi đè nhau.
`--filename` chỉ đặt phần tên cơ sở; path tuyệt đối, `../` và ký tự phân cách thư mục sẽ
bị vô hiệu hóa. Nếu file hoàn chỉnh đã tồn tại, tool dùng lại file đó và không ghi đè.
File `.part` được giữ lại để yt-dlp tiếp tục tải ở lần chạy sau.

`--quality` nhận `best`, `1080`, `720` hoặc `480`; mặc định là `best`. Với một mức số,
tool chọn bản tốt nhất không vượt quá mức đó, tính theo cạnh ngắn nên video dọc 1080x1920 là
1080p. Nếu nguồn chỉ có bản lớn hơn, tool lấy bản nhỏ nhất trong số đó. Khi nguồn
cung cấp các stream riêng, yt-dlp gọi FFmpeg để ghép video và audio, ưu tiên MP4/H.264/AAC.
Sau tải, ffprobe bắt buộc xác nhận có video stream và có audio stream nếu nguồn có audio.

Trong chế độ thường, CLI hiển thị trạng thái đọc metadata, phần trăm, dung lượng, tốc độ,
ETA, bước ghép FFmpeg và bước xác minh. `--quiet` ẩn các trạng thái trung gian nhưng vẫn
in đường dẫn kết quả. Lỗi mạng tạm thời và rate limit được thử tối đa 3 lần với backoff
1 rồi 2 giây; URL sai, video không tồn tại và nội dung cần đăng nhập không được retry.
`Ctrl+C` kết thúc sạch với exit code 130. Dùng `--debug` khi cần traceback để điều tra lỗi.

### Vietsub và lồng tiếng

Cách dễ nhất là dùng app trên máy (PyQt6):

```bash
python -m pip install -e '.[dub,ui]'
video-downloader ui
```

- **Tải video:** dán một hoặc nhiều link (cả đoạn chia sẻ cũng được), chọn chất lượng và thư mục.
  App tải hai video cùng lúc, có tiến độ, dừng và thử lại.
- **Vietsub:** chọn video, sửa lời dịch, rồi xuất với giọng đọc, phụ đề Việt và phần che phụ đề gốc.
- **Cài đặt:** thư mục video, key Gemini và key ViBi.

Các mục dưới đây dành cho dòng lệnh.

Lệnh `dub` nhận link hoặc file có sẵn, rồi nhận diện lời nói, dịch sang tiếng Việt, tạo giọng
đọc và xuất `<tên>.vi.mp4`:

```bash
python -m pip install -e '.[dub]'
video-downloader dub "URL"
video-downloader dub ./downloads/video.mp4 --preview 60
video-downloader dub "URL" --voice male --original-volume 0
```

- Nhận diện lời nói chạy trên máy. Mặc định dùng SenseVoice (Trung, Quảng Đông, Anh, Nhật,
  Hàn); lần đầu tool tải model 239 MB vào `~/.cache/video-downloader/models`.
- Video có sẵn phụ đề in trên hình thì thêm `--ocr` (trong app: **Đọc chữ trên hình**). Tool đọc
  chữ Trung hoặc Anh ở nửa dưới màn hình bằng PP-OCRv4, chạy trên máy; lần đầu tải 16 MB. Kết quả
  để riêng với cách nghe tiếng: `<tên>.ocr.work/` và `<tên>.ocr.vi.mp4`.
- `--cover` làm mờ phụ đề có sẵn trên hình và đặt phụ đề Việt vào đúng chỗ đó.
- Video tiếng khác thì thêm `--engine whisper`. Lần đầu, faster-whisper tải model từ Hugging
  Face (`small` khoảng 486 MB); đổi cỡ bằng `--model medium`.
- Mặc định dịch bằng Gemini. Tạo key tại <https://aistudio.google.com/apikey>, chép `.env.example`
  thành `.env` rồi dán key vào dòng `GEMINI_API_KEY=`. `.env` không được đưa vào git.
- `--translator google` dùng Google Dịch miễn phí, không cần key nhưng có thể bị chặn.
- Giọng đọc mặc định dùng ViBi (tính credit theo tài khoản): đặt `VIBI_API_KEY` trong `.env`.
  Đổi giọng bằng các dòng `DEFAULT_VIBI_*`, cùng tên với project remotion.
- `--tts gemini` dùng giọng Gemini; gói miễn phí chỉ cho 3 câu mỗi phút và 10 câu mỗi ngày.
  `--tts edge` dùng giọng Microsoft, không cần key nhưng hay ngắt kết nối.
- Lời thoại dạng chữ được gửi tới các dịch vụ này. Ở gói miễn phí, Google có thể dùng nội dung
  gửi tới Gemini để cải thiện sản phẩm.
- Khi dịch hoặc tạo giọng bị lỗi, chạy lại đúng lệnh cũ: lời thoại đã nghe và câu đã thu được
  dùng lại.
- Muốn sửa câu dịch, mở `<tên>.work/vi.srt`, sửa rồi chạy lại đúng lệnh cũ. Chỉ câu đã sửa được
  thu lại. `--redo` làm lại từ đầu và xóa cả phần đã sửa tay.
- `--no-voice-over` chỉ làm phụ đề; `--no-subtitles` chỉ lồng tiếng.

### Error code và exit code

| Error code          | Exit code | Ý nghĩa                                                        |
| ------------------- | --------: | -------------------------------------------------------------- |
| `UNKNOWN_ERROR`     |         1 | Lỗi chưa phân loại                                             |
| `INVALID_URL`       |         2 | URL không hợp lệ                                               |
| `UNSUPPORTED_SITE`  |         3 | yt-dlp không hỗ trợ URL                                        |
| `VIDEO_UNAVAILABLE` |         4 | Video đã xóa hoặc không tồn tại                                |
| `LOGIN_REQUIRED`    |         5 | Nội dung private hoặc cần đăng nhập                            |
| `RATE_LIMITED`      |         6 | Nền tảng giới hạn tần suất                                     |
| `NETWORK_ERROR`     |         7 | Timeout hoặc lỗi mạng tạm thời                                 |
| `FFMPEG_MISSING`    |         8 | Thiếu FFmpeg hoặc ffprobe                                      |
| `POSTPROCESS_ERROR` |         9 | Ghép hoặc xác minh media thất bại                              |
| `WRITE_ERROR`       |        10 | Không thể ghi output                                           |
| `DUBBING_ERROR`     |        11 | Nhận diện, dịch, tạo giọng hoặc xuất video lồng tiếng thất bại |

Đọc metadata mà không tải video:

```bash
video-downloader info "URL"
video-downloader info "URL" --json
```

Kết quả gồm video ID, tiêu đề, nền tảng, người đăng, thời lượng, thumbnail và các độ phân
giải mà nguồn cung cấp. Tool nhận diện sơ bộ Facebook, Instagram, TikTok, Douyin và dùng
`other` cho các website khác.

## Kiểm thử

`pytest` chỉ chạy bộ test offline và chủ động chặn kết nối mạng ngoài ý muốn. Smoke test
Facebook, Instagram, TikTok và Douyin là opt-in, nhận URL public qua biến môi trường để
không lưu các URL dễ hết hạn trong repo:

```bash
pytest
pytest --run-network -m network -v
```

Xem [checklist smoke test Phase 7](docs/phase-7-smoke-tests.md) để cấu hình URL, kiểm tra
`best`, `720`, fallback, short link, video đã xóa/private và ghi biên bản trước release.

Chạy nhanh bốn URL smoke test hiện tại (metadata, download, video và audio):

```bash
./scripts/test_platform_links.sh
./scripts/test_platform_links.sh tiktok
./scripts/test_platform_links.sh douyin
```

Tham số đầu tiên nhận `all`, `facebook`, `instagram`, `tiktok` hoặc `douyin`. Có thể
override URL/profile bằng các biến `VD_SMOKE_*` được mô tả trong checklist Phase 7.

.venv/bin/python -m video_downloader ui
