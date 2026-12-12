# POD Video Tool

Ứng dụng Windows làm hàng loạt video dọc 1080×1920 (Reels, TikTok, Shorts) cho sản phẩm print-on-demand: ghép clip intro, clip sản phẩm và nhạc.

## Tính năng

- Tự cắt clip intro dài thành nhiều đoạn 8–18 giây, kết thúc khi đã nói hết câu.
- Ghép mỗi clip sản phẩm với tất cả đoạn intro, mỗi video một bộ hiệu ứng riêng.
- Chọn nhạc cho từng video; nhạc chỉ vào sau khi nhân vật nói xong.
- Tìm và xoá logo cố định, giữ trọn khuôn mặt trong khung.
- Chừa chỗ phía trên để tự chèn hook, hoặc bật để tool gắn chữ.
- Chạy trên máy, không cần mạng.

## Dùng ngay

Tải `PODVideoTool.zip` ở mục **Releases** (nếu đã đăng), giải nén rồi mở `PODVideoTool.exe`. Cần Windows 10 hoặc 11 (64-bit). Hướng dẫn chi tiết nằm trong `HUONG_DAN.html` đi kèm.

## Chạy từ mã nguồn

Cần Python 3.12.

```
pip install -r requirements.txt
python src/app.py
```

Hai thành phần nặng không nằm trong kho này:

| Thành phần | Cách lấy |
|---|---|
| FFmpeg | Tải bản Windows từ [ffmpeg.org](https://ffmpeg.org/download.html), đặt `ffmpeg.exe` và `ffprobe.exe` vào `src/ffmpeg/` |
| Whisper `base.pt` | Tự tải ở lần chạy đầu. Muốn chạy không cần mạng hoặc đóng gói thì chép `%USERPROFILE%\.cache\whisper\base.pt` vào `src/models/` |

## Cấu trúc một dự án video

```
1_intro/        clip nhân vật
2_san_pham/     clip sản phẩm
3_nhac/         nhạc (không bắt buộc)
4_video_xuat/   video làm xong
```

Chạy bằng dòng lệnh: `python src/batch_videos.py "<thư mục dự án>" --dry-run` để xem kế hoạch, bỏ `--dry-run` để làm video.

## Đóng gói

Đặt đủ FFmpeg và `base.pt` như trên, rồi chạy:

```
pyinstaller --noconfirm build_out/PODVideoTool.spec
```

## Mã nguồn

| File | Việc |
|---|---|
| `src/app.py` | Giao diện |
| `src/batch_videos.py` | Lập danh sách video, chọn hiệu ứng và nhạc |
| `src/build_video.py` | Phân tích clip và dựng một video |

## Thành phần bên thứ ba

Whisper (MIT), OpenCV và mô hình SFace (Apache 2.0), mô hình YuNet (MIT), phông Montserrat (SIL OFL 1.1, xem `src/fonts/OFL.txt`), FFmpeg (GPL/LGPL tuỳ bản dựng).

Chỉ dùng clip, nhạc và hình ảnh bạn có quyền sử dụng.
