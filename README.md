# POD Video Tool

Ứng dụng Windows làm hàng loạt video dọc 1080×1920 (Reels, TikTok, Shorts) cho sản phẩm print-on-demand: ghép clip intro, clip sản phẩm và nhạc.

## Tính năng

- Tự cắt clip intro dài thành nhiều đoạn 8–18 giây, kết thúc khi đã nói hết câu.
- Ưu tiên đoạn hình đẹp, tránh đoạn đứng hình và tránh dính cảnh khác ở hai đầu.
- 40 kiểu chuyển cảnh, trong đó 26 kiểu chạy trên card đồ họa (OpenCL); máy không hỗ trợ thì tự dùng kiểu thay thế.
- Ghép mỗi clip sản phẩm với tất cả đoạn intro, mỗi video một bộ hiệu ứng riêng.
- Chọn nhạc cho từng video; nhạc chỉ vào sau khi nhân vật nói xong.
- Tự tìm đoạn nhạc nổi bật trong cả bài, cắt đúng nhịp, cho cao trào rơi vào lúc sản phẩm hiện ra; nhạc ngắn được nối vòng mềm.
- Clip intro quay dọc lấp đầy màn hình; clip ngang hoặc vuông đặt trên nền mờ.
- Giọng nói và nhạc được đưa về cùng độ to, mọi video khoảng -14 LUFS.
- Phân biệt lời nói với lời bài hát trong clip intro; chỗ không chắc được đánh dấu "Nên nghe lại", đổi được ở ô "Tiếng intro".
- Tìm và xoá logo cố định, giữ trọn khuôn mặt trong khung.
- Nhắc khi hook quá dài, sáo hoặc chung chung.
- Xếp hook, khuôn mặt và phụ đề theo vùng an toàn của TikTok, Reels, Shorts và khung 4:5 trên bảng tin; nút "Xem vùng an toàn" vẽ các vùng lên video đã làm để kiểm tra.
- Bật để tool gắn chữ hook, hoặc chọn "Giữ nguyên khung" để chừa chỗ phía trên và tự chèn.
- Chạy trên máy, không cần mạng.

## Dùng ngay

Tải `PODVideoTool.zip` ở mục **Releases** (nếu đã đăng), giải nén rồi mở `PODVideoTool.exe`. Cần Windows 10 hoặc 11 (64-bit). Hướng dẫn chi tiết nằm trong `HUONG_DAN.html` đi kèm.

## Chạy từ mã nguồn

Cần Python 3.12.

```
pip install -r requirements.txt
python src/app.py
```

Ba thành phần nặng không nằm trong kho này:

| Thành phần | Cách lấy |
|---|---|
| FFmpeg | Tải bản Windows từ [ffmpeg.org](https://ffmpeg.org/download.html), đặt `ffmpeg.exe` và `ffprobe.exe` vào `src/ffmpeg/` |
| Whisper `base.pt` | Tự tải ở lần chạy đầu. Muốn chạy không cần mạng hoặc đóng gói thì chép `%USERPROFILE%\.cache\whisper\base.pt` vào `src/models/` |
| Bộ chấm điểm hình | Chạy `python src/get_look_model.py` một lần (tải khoảng 340 MB). Thiếu thì tool vẫn chạy, chỉ không chấm điểm hình đẹp |

## Cấu trúc một dự án video

```
1_intro/        clip nhân vật
2_san_pham/     clip sản phẩm
3_nhac/         nhạc (không bắt buộc)
4_video_xuat/   video làm xong
```

Chạy bằng dòng lệnh: `python src/batch_videos.py "<thư mục dự án>" --dry-run` để xem kế hoạch, bỏ `--dry-run` để làm video.

## Đóng gói

Đặt đủ ba thành phần như trên, rồi chạy:

```
pyinstaller --noconfirm build_out/PODVideoTool.spec
```

## Mã nguồn

| File | Việc |
|---|---|
| `src/app.py` | Giao diện |
| `src/batch_videos.py` | Lập danh sách video, chọn hiệu ứng và nhạc |
| `src/music_pick.py` | Tìm đoạn nhạc nổi bật, cắt đúng nhịp, nối vòng |
| `src/build_video.py` | Phân tích clip và dựng một video |
| `src/effects/transitions.cl` | 26 chuyển cảnh chạy trên card đồ họa |
| `src/get_look_model.py` | Tạo file mô hình chấm điểm hình |

## Thành phần bên thứ ba

Whisper (MIT), CLIP ViT-B/32 (MIT), LAION aesthetic predictor (MIT), chuyển cảnh tham khảo [GL Transitions](https://gl-transitions.com) (MIT), OpenCV và mô hình SFace (Apache 2.0), mô hình YuNet (MIT), phông Montserrat (SIL OFL 1.1, xem `src/fonts/OFL.txt`), FFmpeg (GPL/LGPL tuỳ bản dựng).

Chỉ dùng clip, nhạc và hình ảnh bạn có quyền sử dụng.
