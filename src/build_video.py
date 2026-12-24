"""Dung 1 video: caption hook + intro (co effect) + chuyen canh + canh san pham (co effect).

Am thanh:
  - Whisper tim cho nhan vat NOI HET CAU -> giu tron giong + 0.6s ngan (fade out nhe).
  - Khong bao gio dung hinh: neu hinh intro het truoc khi noi xong, chuyen canh som va
    de giong noi tiep de len canh san pham (J-cut); nhac phan sau fade in sau khi het cau.
Intro dai: tu cat doan highlight hay nhat (tron cau), xem --highlight / --list-highlights.
Look: moi video ngau nhien 1 to hop mau / chuyen dong / lop phu / caption, deu o muc nhe.

Vi du:
  python build_video.py --intro intro.mp4 --product san_pham.mp4 \
      --caption "Don't let my Mom\\nsee this" --out out.mp4
  python build_video.py --list-highlights --intro intro_dai.mp4
  python build_video.py --transition list
"""
import argparse, hashlib, subprocess, tempfile, os, sys, random, json, re

import music_pick

# thu muc chua font/model: canh file .py, hoac trong goi .exe (PyInstaller)
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))

W, H, FPS = 1080, 1920, 30
FONT = os.path.join(HERE, "fonts", "Montserrat.ttf")
FONT_WEIGHT = b"Medium"
EMOJI_FONT = "C:/Windows/Fonts/seguiemj.ttf"
CAPTION_COLOR = (242, 198, 15)    # vang cam nhu video mau
CAPTION_SHADOW = (180, 24, 28)    # bong do lech xuong-phai
# ---- Bo cuc 1080x1920 (theo video mau + vung an toan Reels/TikTok/Shorts) ----
#  0-220    : thanh "Dang theo doi / Danh cho ban" cua app -> khong dat chu
#  285-1635 : khung 4:5 ma bang tin (feed) cat ra -> moi thu quan trong nam trong day
#  300-570  : hook (bat dau tu 300 de nam tron trong khung 4:5, tu thu nho chu neu dai)
#  ngay duoi hook (+50px) -> khung intro, dat sat len tren: mat nhan vat roi vao vung
#            "diem nhin dau tien" (~700-900), phu de goc cua clip roi vao vung phu de (~1040-1200)
#  1560+    : ten trang + mo ta; cot nut tim/binh luan ben phai (x >= 930, y 860-1560)
BOX_Y = 608           # khong gan caption: van chua trong cho de tu chen hook 3 dong sau
BOX_H = 1130          # chieu cao toi da khung intro o che do cat
SAFE_TOP = 300
FEED_TOP, FEED_BOTTOM = 285, 1635   # khung 4:5 tren bang tin (1080x1350 o giua)
UI_BOTTOM = 1560      # tu day xuong: ten trang + mo ta bai dang de len hinh
SUB_ZONE = (1040, 1200)   # vung phu de an toan (tren mo ta, trong khung 4:5)
CAP_MAX_H = 270       # khoi caption cao toi da (300..570)
CAP_GAP = 50          # khoang cach day caption -> khung intro
CAP_LOW_W = 620       # caption dat thap (tren hinh lap day): chua 230px ben phai cho cot nut tim / binh luan
CAP_MAX_W = 920       # be rong toi da 1 dong caption (chua le 80px moi ben)
CAP_SIZES = (72, 40)  # co chu lon nhat / nho nhat
FILL_CAP_LOW = 1100   # intro lap day, mat nam cao: dat caption tu day (duoi mat, tren giao dien app)
FIT_BOTTOM = FEED_BOTTOM   # day khung intro khong xuong qua day khung 4:5 (vung giao dien app)
SUB_LIMIT = 1500      # day phu de goc khong nen thap hon day (mo ta dai 2-3 dong lan len)
SHIFT_MAX = 160       # intro doc: phu de goc qua thap -> nhich hinh len toi da bay nhieu px
BREATH = 0.3      # nghi sau khi het cau truoc khi chuyen canh
VOICE_TAIL = 0.6  # giu am thanh goc sau tu cuoi (ngan giong), fade out
MUSIC_FADE = 2.0  # tieng goc clip san pham fade in
NOVOICE_LEN = 12.0  # intro khong co giong nhan vat: lay bao nhieu giay (neu khong ghi moc cat)

# ================= CHUYEN CANH =================
# ten: (xfade, do dai, effect cuoi intro, effect dau san pham)
GLITCH_OUT = "rgbashift=rh=-8:bh=8:enable='gte(t,{s})',noise=alls=25:allf=t:enable='gte(t,{s})'"
GLITCH_IN = "rgbashift=rh=6:bh=-6:enable='lt(t,{d})'"
SHAKE_IN = ("crop=w=iw-24:h=ih-24:x='12+8*sin(t*40)*max(0,1-t/{d})':"
            "y='12+8*cos(t*33)*max(0,1-t/{d})',scale={W}:{H}")
TRANSITIONS = {
    "dissolve_soft": ("fade",        1.0, "", ""),
    "glitch":        ("hlslice",     0.8, GLITCH_OUT, GLITCH_IN),
    "flash":         ("fadewhite",   0.8, "", ""),
    "fade_black":    ("fadeblack",   1.0, "", ""),
    "zoom_in":       ("zoomin",      0.9, "", ""),
    "circle_open":   ("circleopen",  0.9, "", ""),
    "radial":        ("radial",      0.9, "", ""),
    "slide_up":      ("smoothup",    0.8, "", SHAKE_IN),
    "slide_left":    ("smoothleft",  0.8, "", SHAKE_IN),
    "blur":          ("hblur",       0.9, "", ""),
    "wind":          ("hrwind",      0.9, "", ""),
    "distance":      ("distance",    0.9, "", ""),
    "fade_grays":    ("fadegrays",   1.0, "", ""),
    "wipe_soft":     ("diagtl",      0.9, "", ""),
}
# Chuyen canh chay tren card do hoa (effects/transitions.cl): ten: (do dai, kieu xfade thay the neu may khong chay duoc)
GPU_FILE = os.path.join(HERE, "effects", "transitions.cl")
GPU_TRANSITIONS = {
    "whip_left": (0.7, "smoothleft"), "whip_right": (0.7, "smoothright"),
    "whip_up": (0.7, "smoothup"), "whip_down": (0.7, "smoothdown"),
    "zoom_through": (0.8, "zoomin"), "zoom_pull": (0.8, "zoomin"), "spin_zoom": (0.8, "radial"),
    "shake_cut": (0.7, "hblur"), "flash_zoom": (0.8, "fadewhite"),
    "light_leak": (1.0, "fadewhite"), "light_sweep": (0.9, "diagbl"), "glitch_blocks": (0.7, "pixelize"),
    "page_turn": (1.0, "coverleft"), "paper_tear": (1.0, "horzopen"), "burn_edge": (1.0, "wipeup"),
    "ink_bleed": (1.0, "circleopen"), "glass_shatter": (1.0, "dissolve"), "cube": (0.9, "slideleft"),
    "doorway": (0.9, "vertopen"), "slices": (0.9, "vuslice"), "slash": (0.9, "diagbr"),
    "water_ripple": (1.0, "circleopen"), "defocus": (0.9, "hblur"), "push_layer": (0.8, "coverleft"),
    "iris_glow": (0.9, "circleopen"), "cross_warp": (0.9, "smoothleft"),
}
TRANSITIONS.update({k: ("gpu", t, "", "") for k, (t, _) in GPU_TRANSITIONS.items()})
MIN_T = 0.6     # chuyen canh ngan nhat khi phai rut lai de tranh dinh canh khac
_GPU = []


def filter_path(path):
    """Duong dan dung trong filter_complex (co the co dau cach, dau nhay, dau hai cham)."""
    v = re.sub(r"([\\':])", r"\\\1", path.replace("\\", "/"))
    return re.sub(r"([\\'\[\],;])", r"\\\1", v)


def gpu_xfade(name, T, offset):
    """Doan filter ghep [iv] va [pv] bang chuyen canh tren card do hoa. Chi dua len card dung cac khung
    trong luc chuyen canh; phan truoc va sau giu nguyen. Moi ben phai dung N khung: xfade_opencl loi
    neu 1 ben het truoc, nen canh intro duoc dem them vai khung phong khi lam tron bi thieu."""
    F, N = round(offset * FPS), max(2, round(T * FPS))
    norm = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1"
    up = "scale=in_color_matrix=bt709:in_range=tv,format=rgba,hwupload"
    return (f"[iv]{norm},split[iv1][iv2];[pv]{norm},split[pv1][pv2];"
            f"[iv1]trim=end_frame={F},setpts=N/{FPS}/TB[x1];"
            f"[iv2]tpad=stop=4:stop_mode=clone,trim=start_frame={F}:end_frame={F + N},setpts=N/{FPS}/TB,{up}[ga];"
            f"[pv1]trim=end_frame={N},setpts=N/{FPS}/TB,{up}[gb];"
            f"[pv2]trim=start_frame={N},setpts=N/{FPS}/TB[x3];"
            f"[ga][gb]xfade_opencl=transition=custom:source={filter_path(GPU_FILE)}:"
            f"kernel={name}:duration={(N + 0.5) / FPS:.4f}:offset=0,hwdownload,format=rgba,"
            f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1,setpts=N/{FPS}/TB[x2];"
            f"[x1][x2][x3]concat=n=3:v=1:a=0[v]")


def gpu_device():
    """Card do hoa chay duoc chuyen canh moi ("0.0", "1.0"...), "" neu may khong co. Thu that 1 lan roi nho."""
    if not _GPU:
        found = ""
        if os.path.exists(GPU_FILE) and not os.environ.get("POD_VIDEO_NO_GPU"):
            for dev in ("0.0", "1.0", "2.0", "0.1"):
                src = f"color=gray:s=64x64:r={FPS}:d=1"
                try:
                    r = subprocess.run(["ffmpeg", "-v", "error", "-init_hw_device", f"opencl=ocl:{dev}",
                                        "-filter_hw_device", "ocl", "-f", "lavfi", "-i", src, "-f", "lavfi", "-i", src,
                                        "-filter_complex", "[0:v]null[iv];[1:v]null[pv];" + gpu_xfade("cube", 0.5, 0.3),
                                        "-map", "[v]", "-f", "null", "-"], capture_output=True, timeout=90)
                except subprocess.TimeoutExpired:
                    continue
                if r.returncode == 0:
                    found = dev
                    break
        _GPU.append(found)
    return _GPU[0]

# ================= LOOK: moi video ngau nhien 1 to hop, deu o muc nhe =================
INTRO_GRADES = {
    "clean":       "eq=contrast=1.08:saturation=1.1",
    "warm":        "colorbalance=rs=0.05:bs=-0.05:rm=0.04:bm=-0.03,eq=contrast=1.06:saturation=1.08",
    "teal_orange": "colorbalance=rs=-0.05:bs=0.07:rh=0.07:bh=-0.07,eq=contrast=1.08:saturation=1.1",
    "vintage":     "curves=preset=vintage,eq=saturation=0.92",
    "moody":       "eq=contrast=1.14:brightness=-0.03:saturation=0.9,colorbalance=bs=0.04:bm=0.02",
    "matte":       "curves=all='0/0.06 0.5/0.5 1/0.95',eq=saturation=0.95:contrast=1.04",
}
# Mau san pham: chinh rat nhe de khach thay dung mau that cua lich
PRODUCT_GRADES = {
    "clean":  "eq=contrast=1.03:saturation=1.04",
    "warm":   "colorbalance=rs=0.012:bs=-0.012,eq=contrast=1.03:saturation=1.04",
    "bright": "eq=brightness=0.025:contrast=1.02:saturation=1.04",
    "matte":  "curves=all='0/0.03 1/0.98',eq=saturation=1.03",
    "crisp":  "eq=contrast=1.08:saturation=1.02",
}
# Chuyen dong may intro: (le cat moi ben, huong ngang, huong doc) theo tien do p = 0 -> 1. Dich theo phan le
# cua diem anh (perspective) nen khong giat tung nac; chi cat vao mep toi da 2.5% de khong mat phu de.
INTRO_MOTIONS = {
    "zoom_in":   ("0.025*{p}", "0", "0"),
    "zoom_out":  ("0.025*(1-{p})", "0", "0"),
    "pan_left":  ("0.02", "0.02*(1-2*{p})", "0"),
    "pan_right": ("0.02", "0.02*(2*{p}-1)", "0"),
    "drift_up":  ("0.02", "0", "0.02*(1-2*{p})"),
}


def intro_motion(name, length):
    """Filter chuyen dong intro, giu nguyen kich thuoc khung."""
    m, x, y = (v.format(p=f"min(1,on/{max(1.0, length * FPS):.1f})") for v in INTRO_MOTIONS[name])
    l, r, t, b = f"W*({m}+{x})", f"W*(1-({m})+{x})", f"H*({m}+{y})", f"H*(1-({m})+{y})"
    return (f"perspective=x0='{l}':y0='{t}':x1='{r}':y1='{t}':x2='{l}':y2='{b}':x3='{r}':y3='{b}'"
            f":interpolation=cubic:sense=source:eval=frame")


# ty le chon ngau nhien: day cham vao mat (cam xuc) xuat hien nhieu nhat
INTRO_MOTION_WEIGHTS = ["zoom_in"] * 4 + ["zoom_out", "pan_left", "pan_right", "drift_up"]
# Chuyen dong canh san pham ({P} = do dai)
PRODUCT_MOTIONS = {
    "settle":   "scale=w='trunc({W}*(1+0.08*pow(max(0,1-t/1.5),2))/2)*2':h=-2:eval=frame,crop={W}:{H}",
    "push_in":  "scale=w='trunc({W}*(1+0.07*t/{P})/2)*2':h=-2:eval=frame,crop={W}:{H}",
    "pull_out": "scale=w='trunc({W}*(1.08-0.07*t/{P})/2)*2':h=-2:eval=frame,crop={W}:{H}",
    "handheld": "scale=trunc({W}*1.04/2)*2:-2,crop={W}:{H}:x='(iw-ow)/2+10*sin(t*1.3)':y='(ih-oh)/2+8*sin(t*0.9+1)'",
    "drift":    "scale=trunc({W}*1.06/2)*2:-2,crop={W}:{H}:x='(iw-ow)*t/{P}':y=(ih-oh)/2",
    "sway":     "scale=trunc({W}*1.07/2)*2:-2,rotate='0.014*sin(t*0.9)':bilinear=1,crop={W}:{H}",
    "pulse":    "scale=w='trunc({W}*(1+0.03*pow(max(0,1-mod(t,2)/0.6),2))/2)*2':h=-2:eval=frame,crop={W}:{H}",
    "static":   "null",
}
# Lop phu. {w},{h},{d} = kich thuoc, do dai
OVERLAYS = {
    "none":       "",
    "grain":      "noise=alls=14:allf=t",
    "glow":       "format=gbrp,split[o1][o2];[o2]gblur=sigma=24[o3];[o1][o3]blend=all_mode=screen:all_opacity=0.16",
    # quang nang am o goc tren, loang dan ra trong suot, troi nhe (khong co ranh mau cung cat ngang mat)
    "light_leak": ("gradients=s={w}x{h}:r=30:d={d}:type=radial:nb_colors=2:speed=0.00001:"
                   "c0=0xFFA04C70:c1=0xFFA04C00:x0=0:y0=0:x1={w}:y1={cy},format=rgba[lk];"
                   "[o0][lk]overlay=x='-{w}*0.06*(1+sin(t*0.9))':y='-{h}*0.04*(1+cos(t*0.7))':shortest=1"),
    "red_edges":  ("gradients=s={w}x{h}:r=30:d={d}:type=radial:nb_colors=2:speed=0:"
                   "c0=0x00000000:c1=0xB0182A50:x0={cx}:y0={cy}:x1=0:y1=0,format=rgba[lk];"
                   "[o0][lk]overlay=shortest=1"),
}
INTRO_OVERLAYS = ["none", "grain", "glow", "light_leak", "red_edges"]
# Khong chon cho video moi nua (am da mat / lam canh toi them toi). Van giu ten vi video cu con ghi.
RETIRED = {"intro_grade": ("vintage", "moody"), "intro_overlay": ("red_edges",)}


def usable(kind, options):
    return [o for o in options if o not in RETIRED.get(kind, ())]
# Lop phu phan san pham: chi dung trang / trung tinh, khong am mau (xem product_fx)
PRODUCT_OVERLAYS = ["none", "glow", "grain", "sweep", "sparkle", "corner_light", "frame", "card"]
CAPTION_ANIMS = {
    "static": ("1", "0"),
    "fade":   ("min(1,t/0.5)", "0"),
    "rise":   ("min(1,t/0.5)", "24*pow(max(0,1-t/0.5),2)"),
}


def overlay_chain(inp, out, name, w, h, d, tag):
    """Tra ve doan filter ap lop phu `name` tu nhan [inp] ra [out]."""
    fx = OVERLAYS[name]
    if not fx:
        return f"[{inp}]null[{out}];"
    fx = fx.format(w=w, h=h, d=f"{d:.3f}", cx=w // 2, cy=h // 2)
    for k in ("o0", "o1", "o2", "o3", "lk"):
        fx = fx.replace(f"[{k}]", f"[{tag}{k}]")
    if f"[{tag}o0]" in fx:
        return f"[{inp}]null[{tag}o0];{fx}[{out}];"
    return f"[{inp}]{fx}[{out}];"


def product_fx(inp, out, name, d):
    """Lop phu phan san pham. Tra ve (doan filter, anh PNG can them lam input hoac None).
    Trong filter, [FXIN] la cho cua input anh."""
    if name in ("none", "glow"):
        return overlay_chain(inp, out, name, W, H, d, "po"), None
    if name == "grain":
        return f"[{inp}]noise=alls=8:allf=t[{out}];", None
    if name == "card":      # thu nho vao khung vien trang tren nen mo cua chinh no
        w, h = int(W * 0.88) // 2 * 2, int(H * 0.88) // 2 * 2
        return (f"[{inp}]split[pc0][pc1];[pc0]scale=270:-2,gblur=sigma=12,eq=brightness=-0.08,"
                f"scale={W}:{H}[pc2];[pc1]scale={w - 16}:{h - 16},pad={w}:{h}:8:8:white[pc3];"
                f"[pc2][pc3]overlay=(W-w)/2:(H-h)/2[{out}];"), None
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    if name == "frame":     # duong vien trang manh ben trong khung
        img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
        ImageDraw.Draw(img).rounded_rectangle((34, 34, W - 35, H - 35), 36, outline=(255, 255, 255, 235), width=7)
        pos = "0:0"
    elif name == "corner_light":    # anh sang trang tu goc tren, dung dua nhe
        yy, xx = np.mgrid[0:H, 0:W]
        al = np.clip(1 - np.hypot(xx / (W * 0.95), yy / (H * 0.5)), 0, 1) ** 1.6 * 120
        arr = np.full((H, W, 4), 255, np.uint8)
        arr[..., 3] = al.astype(np.uint8)
        img = Image.fromarray(arr, "RGBA")
        pos = "x='-70+70*sin(t*0.8)':y='-70+70*cos(t*0.6)'"
    elif name == "sweep":   # vet sang trang luot cheo qua, moi 4.5s mot lan
        bw = 900
        yy, xx = np.mgrid[0:H, 0:bw]
        dist = np.abs(xx - bw / 2 + (yy - H / 2) * 0.28)
        arr = np.full((H, bw, 4), 255, np.uint8)
        arr[..., 3] = (np.exp(-(dist / 75) ** 2) * 95).astype(np.uint8)
        img = Image.fromarray(arr, "RGBA")
        pos = f"x='-{bw}+(W+{bw})*mod(t+3.4,4.5)/1.3':y=0"
    else:                   # sparkle: hat sang trang bay len cham
        rnd = random.Random(7)
        tile = Image.new("RGBA", (W, H), (255, 255, 255, 0))
        dr = ImageDraw.Draw(tile)
        for _ in range(60):
            x, y, q = rnd.randint(10, W - 10), rnd.randint(14, H - 14), rnd.choice([3, 4, 5, 7, 10])
            dr.ellipse((x - q, y - q, x + q, y + q), fill=(255, 255, 255, rnd.randint(110, 215)))
        tile = tile.filter(ImageFilter.GaussianBlur(1.8))
        img = Image.new("RGBA", (W, H * 2))
        img.paste(tile, (0, 0))
        img.paste(tile, (0, H))
        pos = f"x=0:y='-mod(t*70,{H})'"
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        pass
    img.save(f.name)
    return f"[FXIN]format=rgba[pofx];[{inp}][pofx]overlay={pos}:eof_action=pass[{out}];", f.name


# ================= PHAN TICH AM THANH / HINH =================
CACHE_DIR = os.environ.get("POD_VIDEO_CACHE") or os.path.join(os.path.expanduser("~"), ".cache", "pod-promo-video")


def cache_path(path, kind):
    """File cache phan tich, nam trong ~/.cache/pod-promo-video (khong de rac canh clip)."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    st = os.stat(path)
    key = f"{os.path.splitext(os.path.basename(path))[0]}_{st.st_size}_{int(st.st_mtime)}"
    return os.path.join(CACHE_DIR, f"{key}.{kind}.json")


def probe_video(path):
    """(rong, cao) da tinh xoay (video dien thoai thuong luu ngang + co xoay 90 do)."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:stream_side_data=rotation", "-of", "json", path],
                         capture_output=True, text=True).stdout
    st = json.loads(out)["streams"][0]
    w, h = st["width"], st["height"]
    rot = 0
    for sd in st.get("side_data_list", []):
        rot = int(sd.get("rotation", 0) or 0)
    return (h, w) if abs(rot) % 180 == 90 else (w, h)


FACE_MODEL = os.path.join(HERE, "models",
                          "face_detection_yunet_2023mar.onnx")


def subject_box(path, start, dur, crop=""):
    """Vi tri nhan vat theo toa do khung (sau crop): cx = tam ngang mat, eye = duong mat,
    head_top = dinh dau (tinh ca toc/mu), face_h = cao mat. None neu khong thay mat.
    Dung bo nhan dien khuon mat YuNet (OpenCV); thieu OpenCV/model thi doan theo mau da."""
    try:
        import cv2
        import numpy as np
        if not os.path.exists(FACE_MODEL):
            raise ImportError
    except ImportError:
        return subject_box_skin(path, start, dur, crop)
    n, sw_ = 16, 640
    w, h = probe_video(path) if not crop else map(int, crop.split(":")[:2])
    fh = round(sw_ * h / w / 2) * 2
    vf = (f"crop={crop}," if crop else "") + f"fps={n / max(dur, 0.5):.4f},scale={sw_}:{fh},format=bgr24"
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(dur), "-i", path,
                        "-an", "-vf", vf, "-f", "rawvideo", "-"], capture_output=True)
    raw = np.frombuffer(r.stdout, np.uint8)
    t = raw.size // (sw_ * fh * 3)
    if t < 1:
        return None
    det = cv2.FaceDetectorYN.create(FACE_MODEL, "", (sw_, fh), 0.7, 0.3, 50)
    k = w / sw_
    faces = []
    for fr in raw[: t * sw_ * fh * 3].reshape(t, fh, sw_, 3):
        _, res = det.detect(np.ascontiguousarray(fr))
        if res is None or len(res) == 0:
            continue
        f = max(res, key=lambda r_: r_[2] * r_[3])        # mat lon nhat = nhan vat chinh
        x, y, fw_, fh_ = f[:4]
        if fw_ * fh_ < 0.004 * sw_ * fh:
            continue                                      # mat qua nho (nguoi phia xa)
        eye_y = (f[5] + f[7]) / 2
        faces.append((x + fw_ / 2, eye_y, y, fh_))
    if len(faces) < max(1, t * 0.2):
        return None
    arr = np.array(faces)
    cx, eye, face_h = (float(np.median(arr[:, i])) for i in (0, 1, 3))
    # dinh dau ~ 0.55 x cao mat tren mep tren khung mat (toc, mu); lay muc cao (an toan) qua cac canh
    head = float(np.percentile(arr[:, 2] - 0.55 * arr[:, 3], 15))
    return {"cx": cx * k, "eye": eye * k, "head_top": max(0.0, head * k), "face_h": face_h * k}


def subject_box_skin(path, start, dur, crop=""):
    """Uoc luong nhan vat bang vung mau da (khong can OpenCV), theo toa do khung (sau crop):
    cx = tam ngang mat, eye = duong mat, head_top = dinh dau (tinh ca toc/mu), face_h = cao mat.
    Tra ve None neu khong thay nguoi."""
    import numpy as np
    n, sw_ = 12, 160
    vf = (f"crop={crop}," if crop else "") + f"fps={n / max(dur, 0.5):.4f},scale={sw_}:-2,format=rgb24"
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(dur), "-i", path,
                        "-an", "-vf", vf, "-f", "rawvideo", "-"], capture_output=True)
    w, h = probe_video(path) if not crop else map(int, crop.split(":")[:2])
    fh = round(sw_ * h / w / 2) * 2
    raw = np.frombuffer(r.stdout, np.uint8)
    t = raw.size // (sw_ * fh * 3)
    if t < 1:
        return None
    frames = raw[: t * sw_ * fh * 3].reshape(t, fh, sw_, 3).astype(np.float32)
    k = w / sw_
    rows = []
    for fr in frames:
        R, G, B = fr[..., 0], fr[..., 1], fr[..., 2]
        cr = 0.5 * R - 0.4187 * G - 0.0813 * B + 128
        cb = -0.1687 * R - 0.3313 * G + 0.5 * B + 128
        y = 0.299 * R + 0.587 * G + 0.114 * B
        skin = (cr > 135) & (cr < 175) & (cb > 85) & (cb < 135) & (y > 50)
        skin[int(fh * 0.75):] = False                     # mat o 3/4 tren
        ys, xs = np.nonzero(skin)
        if xs.size < 0.004 * skin.size or xs.size > 0.3 * skin.size:
            continue                                      # khong thay nguoi / phong nen mau da (tuong hong...)
        cx = float(np.median(xs))
        near = np.abs(xs - cx) < 0.3 * sw_                # bo tay/nguoi khac o xa
        ys, xs = ys[near], xs[near]
        if xs.size < 20:
            continue
        top = float(np.percentile(ys, 3))                 # chan toc / tran
        band = (ys >= top) & (ys < top + 0.2 * fh)
        fw_ = float(np.percentile(xs[band], 90) - np.percentile(xs[band], 10)) if band.sum() > 10 else 0.15 * sw_
        fw_ = min(max(fw_, 0.08 * sw_), 0.6 * sw_)
        rows.append((float(np.median(xs[band])) if band.sum() > 10 else cx, top, fw_))
    if not rows:
        return None
    arr = np.array(rows)
    cx, fw_ = float(np.median(arr[:, 0])), float(np.median(arr[:, 2]))
    top = float(np.percentile(arr[:, 1], 25))              # lay dinh cao (an toan) giua cac canh
    face_h = 1.35 * fw_
    return {"cx": cx * k, "eye": (top + 0.42 * face_h) * k,
            "head_top": max(0.0, (top - 0.55 * fw_) * k), "face_h": face_h * k}


def subtitle_band(path, start, dur, crop=""):
    """Phu de dot san trong clip (chu sang co vien toi, nam giua, lap lai qua nhieu khung)
    -> (tren, duoi) theo ti le chieu cao khung (sau crop), hoac None.
    Chi tim o nua duoi khung. Doan theo hinh dang chu, co the nham (ao soc, bien hieu)."""
    try:
        import numpy as np
    except ImportError:
        return None
    n, sw_ = 20, 360
    w, h = probe_video(path) if not crop else map(int, crop.split(":")[:2])
    fh = round(sw_ * h / w / 2) * 2
    vf = (f"crop={crop}," if crop else "") + f"fps={n / max(dur, 0.5):.4f},scale={sw_}:{fh},format=rgb24"
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(dur), "-i", path,
                        "-an", "-vf", vf, "-f", "rawvideo", "-"], capture_output=True)
    raw = np.frombuffer(r.stdout, np.uint8)
    t = raw.size // (sw_ * fh * 3)
    if t < 4:
        return None
    y0 = fh // 2
    hits = np.zeros(fh - y0)
    for fr in raw[: t * sw_ * fh * 3].reshape(t, fh, sw_, 3)[:, y0:].astype(np.int16):
        lo = fr.min(axis=2)
        bright = (lo > 205) | ((fr[..., 0] > 200) & (fr[..., 1] > 170) & (fr[..., 2] < 110))  # trang / vang
        dark = fr.max(axis=2) < 70
        near = dark.copy()                                     # chu co vien / bong toi sat ben
        for d in (1, 2):
            near[d:] |= dark[:-d]; near[:-d] |= dark[d:]
            near[:, d:] |= dark[:, :-d]; near[:, :-d] |= dark[:, d:]
        stroke = bright & near
        mid = stroke[:, sw_ // 10: sw_ - sw_ // 10]
        flips = np.abs(np.diff(stroke.astype(np.int8), axis=1)).sum(axis=1)
        side = stroke[:, : sw_ // 10].sum(axis=1) + stroke[:, sw_ - sw_ // 10:].sum(axis=1)
        row = (mid.sum(axis=1) > 0.02 * sw_) & (flips >= 10) & (side < mid.sum(axis=1) * 0.25)
        hits += row
    rows = np.where(hits >= max(3, 0.3 * t))[0]
    if rows.size < 3:
        return None
    # lay cum dong lien nhau thap nhat (dong phu de duoi cung)
    groups = np.split(rows, np.where(np.diff(rows) > 4)[0] + 1)
    g = max((g for g in groups if g.size >= 3), key=lambda g: g[-1], default=None)
    if g is None or g[-1] - g[0] > 0.25 * fh:
        return None
    return (y0 + g[0]) / fh, (y0 + g[-1] + 1) / fh


def zone_preview(video, png):
    """Ve 5 vung an toan (TikTok/Reels/Shorts) len 2 khung hinh cua video (intro, san pham)
    -> anh PNG de kiem tra truoc khi dang. Tra ve duong dan anh."""
    from PIL import Image, ImageDraw, ImageFont
    dur = probe_duration(video)
    def bold(size):
        f = ImageFont.truetype(FONT, size)
        try:
            f.set_variation_by_name(b"Bold")
        except Exception:
            pass
        return f
    font, big = bold(40), bold(52)
    zones = [   # (ten, hop, mau, to nen, nhan o tren / duoi)
        ("App che", (0, 0, W, 220), (255, 70, 70), True, "bottom"),
        ("App che (tên trang, mô tả)", (0, UI_BOTTOM, W, H), (255, 70, 70), True, "top"),
        ("", (930, 860, W, UI_BOTTOM), (255, 70, 70), True, ""),
        ("1 Vùng an toàn", (60, FEED_TOP, 930, UI_BOTTOM), (60, 210, 100), False, "inbottom"),
        ("2 Điểm nhìn đầu tiên", (300, 680, 780, 900), (250, 210, 30), False, "top"),
        ("3 Hook", (60, SAFE_TOP, 1020, SAFE_TOP + CAP_MAX_H), (255, 160, 20), False, "top"),
        ("4 Phụ đề", (90, SUB_ZONE[0], 900, SUB_ZONE[1]), (255, 90, 90), False, "top"),
        ("5 Khung 4:5 trên bảng tin", (4, FEED_TOP, W - 4, FEED_BOTTOM), (70, 150, 255), False, "under"),
    ]
    shots = []
    for t in (min(1.5, dur * 0.1), dur * 0.75):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            p = f.name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", video,
                        "-frames:v", "1", "-vf", f"scale={W}:{H}", p], check=True)
        im = Image.open(p).convert("RGB")
        os.remove(p)
        d = ImageDraw.Draw(im, "RGBA")
        for name, box, col, fill, where in zones:
            if fill:
                d.rectangle(box, fill=col + (90,))
            else:
                d.rectangle(box, outline=col + (255,), width=6)
        for name, box, col, fill, where in zones:     # nhan ve sau cung de khong bi vien de len
            if not name:
                continue
            ty = {"top": box[1] + 10, "bottom": box[3] - 58, "inbottom": box[3] - 62,
                  "under": box[3] + 10}[where]
            tx = box[0] + 14
            tw = d.textlength(name, font=font)
            d.rectangle((tx - 8, ty - 4, tx + tw + 8, ty + 50), fill=(0, 0, 0, 200))
            d.text((tx, ty), name, font=font, fill=col + (255,))
        shots.append(im)
    out = Image.new("RGB", (W * 2 + 40, H + 90), (24, 24, 24))
    dd = ImageDraw.Draw(out)
    for i, (im, lab) in enumerate(zip(shots, ("Phần intro", "Phần sản phẩm"))):
        out.paste(im, (i * (W + 40), 90))
        dd.text((i * (W + 40) + 10, 22), lab, font=big, fill=(235, 235, 235))
    out = out.resize((out.width // 2, out.height // 2), Image.LANCZOS)
    out.save(png)
    return png


def _cap_font(size):
    from PIL import ImageFont
    f = ImageFont.truetype(FONT, size)
    try:
        f.set_variation_by_name(FONT_WEIGHT)
    except Exception:
        pass
    return f


def _is_emoji(ch):
    o = ord(ch)
    return o >= 0x1F000 or 0x2600 <= o <= 0x27BF or o in (0x200D, 0xFE0F) or 0x2B00 <= o <= 0x2BFF


def _runs(line):
    """Tach dong thanh cac doan (la_emoji, chuoi)."""
    out = []
    for ch in line:
        e = _is_emoji(ch)
        if out and out[-1][0] == e:
            out[-1][1] += ch
        else:
            out.append([e, ch])
    return out


def _line_width(line, f, fe):
    return sum((fe if e else f).getlength(t) for e, t in _runs(line))


def caption_layout(text, max_w=CAP_MAX_W):
    """Tu ngat dong + chon co chu lon nhat: moi dong <= max_w, khoi chu khong lan
    vung an toan tren. Giu nguyen cho xuong dong ban tu dat. Tra ve (text, co chu)."""
    from PIL import ImageFont
    best = rough = None
    for size in range(CAP_SIZES[0], CAP_SIZES[1] - 1, -2):
        f = _cap_font(size)
        fe = ImageFont.truetype(EMOJI_FONT, int(size * 0.9))
        lines = []
        for para in text.split("\n"):
            cur = ""
            for word in para.split():
                trial = (cur + " " + word).strip()
                if cur and _line_width(trial, f, fe) > max_w:
                    lines.append(cur)
                    cur = word
                else:
                    cur = trial
            lines.append(cur)
        block = len(lines) * size * 1.2
        fits = max(_line_width(l, f, fe) for l in lines) <= max_w
        if fits and block <= CAP_MAX_H:
            # khung hep: thu chu nho them mot chut con hon lam vo cach ngat dong cua nguoi dung / rot 1 tu le loi
            broken = len(lines) > len(text.split("\n")) if "\n" in text else len(lines) > 1 and " " not in lines[-1]
            if max_w >= CAP_MAX_W or not broken:
                return "\n".join(lines), size
            rough = rough or ("\n".join(lines), size)
            if size <= 46:
                break
        best = ("\n".join(lines), size)
    return rough or best


def render_caption(text, size, path):
    """Ve caption ra PNG trong suot giong video mau: chu vang, bong do lech, emoji mau,
    them quang toi mo phia sau cho de doc tren nen video. Tra ve (rong, cao)."""
    from PIL import Image, ImageDraw, ImageFont, ImageFilter
    f = _cap_font(size)
    fe = ImageFont.truetype(EMOJI_FONT, int(size * 0.9))
    lines = text.split("\n")
    lh = int(size * 1.2)
    off = max(2, round(size * 0.06))
    pad = 24
    wmax = int(max(_line_width(l, f, fe) for l in lines))
    w, h = wmax + 2 * pad + off, lh * len(lines) + 2 * pad + off
    w += w % 2
    h += h % 2
    asc = f.getmetrics()[0]

    def draw_lines(img, color, dx, dy, emoji, emoji_shadow=True):
        d = ImageDraw.Draw(img)
        for i, line in enumerate(lines):
            x = pad + (wmax - _line_width(line, f, fe)) / 2 + dx
            base = pad + i * lh + (lh - size) / 2 + asc * 0.9 + dy
            for e, t in _runs(line):
                if e:
                    if emoji:
                        d.text((x, base), t, font=fe, embedded_color=True, anchor="ls")
                    elif emoji_shadow:
                        d.text((x, base), t, font=fe, fill=color, anchor="ls")
                    x += fe.getlength(t)
                else:
                    d.text((x, base), t, font=f, fill=color, anchor="ls")
                    x += f.getlength(t)
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw_lines(glow, (0, 0, 0, 150), off, off, False)
    glow = glow.filter(ImageFilter.GaussianBlur(size * 0.18))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw_lines(img, CAPTION_SHADOW + (255,), off, off, False, emoji_shadow=False)
    draw_lines(img, CAPTION_COLOR + (255,), 0, 0, True)
    Image.alpha_composite(glow, img).save(path)
    return w, h


def shade_caption(path):
    """Them bong toi mem duoi chu de doc duoc khi caption nam thang tren hinh."""
    from PIL import Image, ImageFilter
    im = Image.open(path).convert("RGBA")
    al = im.getchannel("A").filter(ImageFilter.GaussianBlur(9)).point(lambda v: min(190, int(v * 1.5)))
    dark = Image.new("RGBA", im.size, (0, 0, 0, 0))
    dark.putalpha(al)
    Image.alpha_composite(dark, im).save(path)


def fit_window(sw, sh, tw, th, fx=0.5, fy=0.35, zoom=1.0):
    """Cua so cat (x, y, w, h) ti le tw:th trong khung nguon, canh theo diem (fx, fy).
    zoom > 1 = cat chat hon (phong to)."""
    ta = tw / th
    if sw / sh > ta:
        cw, ch = sh * ta, sh
    else:
        cw, ch = sw, sw / ta
    cw, ch = round(cw / zoom / 2) * 2, round(ch / zoom / 2) * 2
    x = min(max(round(fx * sw - cw / 2), 0), sw - cw)
    y = min(max(round(fy * sh - ch / 2), 0), sh - ch)
    return x, y, cw, ch


def fit_crop(sw, sh, tw, th, fx=0.5, fy=0.35):
    x, y, cw, ch = fit_window(sw, sh, tw, th, fx, fy)
    return f"crop={cw}:{ch}:{x}:{y}"


# ===================== VIEN DEN / LOGO =====================
def detect_bars(path, start, dur):
    """Vien den (letterbox/pillarbox) -> 'w:h:x:y' de cat, hoac '' neu khong dang ke."""
    r = subprocess.run(["ffmpeg", "-ss", str(start), "-t", str(min(dur, 20)), "-i", path, "-an",
                        "-vf", "cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    m = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", r)
    if not m:
        return ""
    w, h, x, y = map(int, m[-1])
    sw, sh = probe_video(path)
    if w * h < 0.3 * sw * sh or (w >= sw * 0.97 and h >= sh * 0.97):
        return ""
    return f"{w}:{h}:{x}:{y}"


def detect_logos(path, start, dur, pre_crop="", debug=False, confirmed=()):
    """Tim logo/watermark co dinh o dai tren/duoi khung. Tra ve [(x, y, w, h)] theo toa do
    khung (sau pre_crop).

    Cach lam: chia doan intro thanh cac phan ~2.5s. Trong moi phan, pixel "giong logo" la
    pixel co net o >= 90% so khung va it thay doi. Mot cum duoc nhan la logo neu:
      - xuat hien o >= 2 phan (logo bi an tam thoi van bat duoc), va
      - hoac xung quanh no chuyen dong trong cung phan,
      - hoac giua 2 canh khac nhau: ben trong cum giu nguyen con xung quanh doi han
        (phan biet duoc voi poster/phong nen, vi phong nen doi theo goc may),
      - hoac la cum nho sat goc khung (vi tri logo kenh quen thuoc)."""
    import numpy as np
    parts = max(1, min(6, int(dur // 2.5)))
    per, sw_ = 10, 320
    vf = (f"crop={pre_crop}," if pre_crop else "") + \
        f"fps={parts * per / max(dur, 1.0):.4f},scale={sw_}:-2,format=gray"
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(dur), "-i", path,
                        "-an", "-vf", vf, "-f", "rawvideo", "-"], capture_output=True)
    if pre_crop:
        fw, fh = map(int, pre_crop.split(":")[:2])
    else:
        fw, fh = probe_video(path)
    h = round(sw_ * fh / fw / 2) * 2
    raw = np.frombuffer(r.stdout, np.uint8)
    t = raw.size // (sw_ * h)
    if t < 6:
        return []
    F = raw[: t * sw_ * h].reshape(t, h, sw_).astype(np.float32)
    gy, gx = np.gradient(F, axis=(1, 2))
    E = np.hypot(gx, gy)
    zone = np.zeros((h, sw_), bool)
    zone[: int(h * 0.22)] = True
    zone[int(h * 0.78):] = True
    chunks = np.array_split(np.arange(t), parts)
    cand, Ss, Ms = [], [], []
    for idx in chunks:
        Pe = np.percentile(E[idx], 10, axis=0)
        S = F[idx].std(axis=0)
        cand.append((Pe > 22) & (S < max(8.0, 0.6 * float(np.median(S)))) & zone)
        Ss.append(S)
        Ms.append(np.median(F[idx], axis=0))
    need = min(2, parts)
    combined = np.sum(cand, axis=0) >= need

    c = 8
    gh, gw = h // c, sw_ // c
    cells = combined[: gh * c, : gw * c].reshape(gh, c, gw, c).sum(axis=(1, 3)) >= 3
    seen = np.zeros_like(cells)
    boxes = []
    for i in range(gh):
        for j in range(gw):
            if not cells[i, j] or seen[i, j]:
                continue
            stack, comp = [(i, j)], []
            seen[i, j] = True
            while stack:
                y0, x0 = stack.pop()
                comp.append((y0, x0))
                for dy in (-2, -1, 0, 1, 2):          # cho phep ho giua cac chu
                    for dx in (-2, -1, 0, 1, 2):
                        yy, xx = y0 + dy, x0 + dx
                        if 0 <= yy < gh and 0 <= xx < gw and cells[yy, xx] and not seen[yy, xx]:
                            seen[yy, xx] = True
                            stack.append((yy, xx))
            ys, xs = [p[0] for p in comp], [p[1] for p in comp]
            x0, x1, y0, y1 = min(xs) * c, (max(xs) + 1) * c, min(ys) * c, (max(ys) + 1) * c
            if len(comp) < 2 or (x1 - x0) * (y1 - y0) > 0.2 * sw_ * h:
                if debug: print("  bo: kich thuoc", (x0, y0, x1, y1), len(comp))
                continue
            inside = np.zeros((h, sw_), bool)
            inside[y0:y1, x0:x1] = True
            core = inside & combined
            pad = 12
            ring = np.zeros((h, sw_), bool)
            ring[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad] = True
            ring &= ~inside
            ks = [k for k in range(parts) if (cand[k] & core).sum() >= 0.3 * core.sum()]
            why = ""
            for k in ks:
                if Ss[k][ring].mean() > max(8.0, 0.3 * float(np.median(Ss[k]))):
                    why = f"xung quanh chuyen dong (phan {k})"
                    break
            if not why:
                for ii in range(len(ks)):
                    for jj in range(ii + 1, len(ks)):
                        d = np.abs(Ms[ks[ii]] - Ms[ks[jj]])
                        din, dring = float(d[core].mean()), float(d[ring].mean())
                        if dring > 12 and din < 0.5 * dring:
                            why = f"giu nguyen khi doi canh ({din:.0f} vs {dring:.0f})"
                            break
                    if why:
                        break
            if not why and len(ks) >= 2:
                corner = (y0 < 0.1 * h or y1 > 0.9 * h) and (x0 < 0.15 * sw_ or x1 > 0.85 * sw_)
                if corner and (x1 - x0) * (y1 - y0) < 0.03 * sw_ * h:
                    why = "nho, sat goc khung"
            if not why and len(ks) >= 2 and confirmed:
                # doan ngan/tinh khong du bang chung -> doi chieu voi logo da xac nhan tren ca clip
                k_ = fw / sw_
                bx0, by0, bx1, by1 = x0 * k_, y0 * k_, x1 * k_, y1 * k_
                for cb in confirmed:
                    ix = max(0, min(bx1, cb[0] + cb[2]) - max(bx0, cb[0]))
                    iy = max(0, min(by1, cb[1] + cb[3]) - max(by0, cb[1]))
                    if ix * iy > 0.5 * min((bx1 - bx0) * (by1 - by0), cb[2] * cb[3]):
                        why = "da xac nhan tren ca clip"
                        break
            if debug: print("  cum", (x0, y0, x1, y1), "phan", ks, "->", why or "bo")
            if not why:
                continue
            k_ = fw / sw_
            p2 = 4
            bx, by = max(0, x0 - p2), max(0, y0 - p2)
            boxes.append((round(bx * k_), round(by * k_),
                          round((min(sw_, x1 + p2) - bx) * k_), round((min(h, y1 + p2) - by) * k_)))
    return boxes


DELOGO_PAD = 16


def delogo_chain(filters):
    """Xoa logo ca khi logo sat mep: tam noi khung DELOGO_PAD px bang anh soi guong
    (delogo co diem anh ben ngoai de bu mau), xoa, roi cat tra lai."""
    if not filters:
        return ""
    p = DELOGO_PAD
    return (f"pad=iw+{2 * p}:ih+{2 * p}:{p}:{p},"
            f"fillborders=left={p}:right={p}:top={p}:bottom={p}:mode=mirror,"
            + ",".join(filters) + f",crop=iw-{2 * p}:ih-{2 * p}:{p}:{p},")


def place_window(sw, sh, tw, th, subj, logos, out_h=BOX_H):
    """Chon cua so cat cho khung intro:
      - giu tron dau nhan vat (chua khoang tho ~4% tren dinh dau),
      - bo cuc cam xuc: duong mat o ~38% chieu cao khung, mat gan giua, mat chiem ~1/3 khung,
      - ne logo bang cach phong to / dich khung (phong to toi da de hinh khong vo: <= 2.3x),
      - khong ne duoc ma van giu tron dau -> xoa logo (delogo).
    Tra ve (crop, delogo_filters, ghi chu)."""
    ta = tw / th
    cw0, ch0 = (sh * ta, sh) if sw / sh > ta else (sw, sw / ta)
    zmax = max(1.0, min(1.15, ch0 / (out_h / 2.3)))  # phong to <= 15% de hinh khong vo
    known = subj is not None
    if not known:   # khong nhan ra nguoi: khong rang buoc dinh dau, khong xoa logo (chi dich khung)
        subj = {"cx": sw / 2, "eye": sh * 0.35, "head_top": float(sh), "face_h": 0.0}
    cx, eye, head, fh_ = subj["cx"], subj["eye"], subj["head_top"], subj["face_h"]

    def hit(win, b):
        x, y, w, h = win
        return not (b[0] >= x + w or b[0] + b[2] <= x or b[1] >= y + h or b[1] + b[3] <= y)

    cands = []
    z = 1.0
    while z <= zmax + 1e-6:
        cw, ch = round(cw0 / z / 2) * 2, round(ch0 / z / 2) * 2
        xs = sorted({min(max(round(v), 0), sw - cw) for v in
                     [cx - cw / 2 + d * cw for d in (-0.2, -0.12, -0.06, 0, 0.06, 0.12, 0.2)] + [0, sw - cw]})
        ys = sorted({min(max(round(v), 0), sh - ch) for v in
                     [eye - r * ch for r in (0.30, 0.34, 0.38, 0.42, 0.46, 0.5)] + [0, sh - ch]})
        for x in xs:
            for y in ys:
                if y > max(0.0, head - 0.04 * ch):
                    continue                                   # cat mat dinh dau
                if known and (not (x + 0.12 * cw <= cx <= x + 0.88 * cw) or not (y <= eye <= y + 0.7 * ch)):
                    continue                                   # mat bi day ra mep
                win = (x, y, cw, ch)
                cost = (abs((eye - y) / ch - 0.38) * 3 + abs((cx - x) / cw - 0.5) * 2
                        + (z - 1) * 1.5 + (abs(fh_ / ch - 0.33) * 1.5 if fh_ else 0))
                cands.append((cost, win, z, [b for b in logos if hit(win, b)]))
        z = round(z + 0.05, 2)
    if not cands:                                              # khong dat dieu kien -> canh giua
        x, y, cw, ch = fit_window(sw, sh, tw, th, cx / sw, 0.35)
        cands = [(9, (x, y, cw, ch), 1.0, [b for b in logos if hit((x, y, cw, ch), b)])]
    clean = [c for c in cands if not c[3]]
    if clean:
        cost, win, z, _ = min(clean, key=lambda c: c[0])
        note = (f"ne {len(logos)} logo" if logos else "") + (f", phong to {round((z - 1) * 100)}%" if z > 1 else "")
        return "crop={2}:{3}:{0}:{1}".format(*win), [], note.strip(", ")
    def corner_box(b):  # cham ca 2 mep (goc bo tron cua video quay man hinh...) -> delogo khong sach
        return (b[0] <= 2 or b[0] + b[2] >= sw - 2) and (b[1] <= 2 or b[1] + b[3] >= sh - 2) \
            and b[2] * b[3] < 0.01 * sw * sh

    def penalty(c):
        p_ = 0.0
        for b in c[3]:
            p_ += 3.0 if corner_box(b) else 0.8 + 5 * b[2] * b[3] / (sw * sh)
        return c[0] + p_
    cost, win, z, bad = min(cands, key=penalty)
    fil = []
    wx, wy, ww, wh = win
    for b in bad:
        # chi xoa phan logo nam trong khung (vet nhoe nho nhat)
        x0, y0 = max(b[0], wx), max(b[1], wy)
        x1, y1 = min(b[0] + b[2], wx + ww), min(b[1] + b[3], wy + wh)
        # toa do tren khung da noi them DELOGO_PAD px (xem delogo_chain)
        fil.append(f"delogo=x={x0 + DELOGO_PAD}:y={y0 + DELOGO_PAD}:w={max(2, x1 - x0)}:h={max(2, y1 - y0)}")
    return "crop={2}:{3}:{0}:{1}".format(*win), fil, \
        f"giu tron dau -> xoa {len(bad)} logo (delogo)" + (f", phong to {round((z - 1) * 100)}%" if z > 1 else "")


def has_audio(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                          "stream=index", "-of", "csv=p=0", path], capture_output=True, text=True).stdout
    return bool(out.strip())


def has_voice(path, start, end):
    """Doan [start, end] co giong nhan vat noi khong? (Whisper nghe ra loi ro, du day).
    Khong co am thanh / chi co nhac nen / tieng dong / loi bai hat -> False."""
    if not has_audio(path):
        return False
    ws = [w for w in words_of(path) if start - 0.2 <= w["s"] < end]
    if len(ws) < 3 or is_lyrics(path, ws):
        return False
    density = len(ws) / max(1.0, end - start)
    conf = sum(w.get("p", 1.0) for w in ws) / len(ws)
    # loi bai hat: nhieu tu bi keo dai (> 0.65s); giong noi thuong < 10%
    sung = sum(1 for w in ws if w["e"] - w["s"] > 0.65) / len(ws)
    # nghe rat ro va nen khong co nhip nhac: nguoi noi cham, keo dai vai tu, khong phai hat
    slow = conf >= 0.85 and beat_of(path) < 0.5
    return density >= 0.8 and conf >= 0.55 and sung < (0.25 if slow else 0.12)


def beat_of(path):
    """Nhip nhac trong clip ro den dau (0-1)."""
    import music_pick
    return music_pick.analyze(path).get("clear", 0.0)


def is_lyrics(path, ws):
    """Loi nghe duoc la loi bai hat (nhac nen co nguoi hat), khong phai nhan vat noi. Doan theo dau hieu, co the sai:
    nguoi dung sua duoc tung doan intro o o 'Tieng intro' cua app."""
    low = [re.sub(r"\W", "", w["w"].lower()) for w in ws]
    run = best = 1
    for p, q in zip(low, low[1:]):
        run = run + 1 if p == q and q in ("la", "na", "oh", "ooh", "ah", "yeah", "hey", "da", "doo") else 1
        best = max(best, run)
    if best >= 3:       # "la la la"
        return True
    if beat_of(path) < 0.9 or any(w["w"].endswith("?") for w in ws):
        return False
    conf = sum(w.get("p", 1.0) for w in ws) / len(ws)
    db = rms_track(path)
    a_, b = int(ws[0]["s"] * 10), int(ws[-1]["e"] * 10)
    said = {k for w in ws for k in range(int(w["s"] * 10), int(w["e"] * 10) + 1)}
    gap = sorted(v for k, v in enumerate(db[a_:b], a_) if k not in said)
    both = sorted(db[a_:b])
    # nhac deu nhip, nghe khong ro loi, va giua cac tu am thanh khong he nho di
    return conf < 0.75 and len(gap) > 3 and both[len(both) // 2] - gap[len(gap) // 2] < 2.0


def probe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True).stdout
    return float(out.strip())


def words_of(path):
    """Whisper word timestamps, cache trong ~/.cache/pod-promo-video."""
    cache = cache_path(path, "words")
    if os.path.exists(cache):
        return json.load(open(cache, encoding="utf-8"))
    import whisper, warnings
    warnings.filterwarnings("ignore")
    local = os.path.join(HERE, "models")
    m = whisper.load_model("base", download_root=local if os.path.exists(os.path.join(local, "base.pt")) else None)

    def listen(seed, **kw):
        import torch
        torch.manual_seed(seed)     # Whisper co luc chon ngau nhien -> co dinh de lan nao cung nhu nhau
        r = m.transcribe(path, word_timestamps=True, fp16=False, **kw)
        return [{"w": w["word"].strip(), "s": float(w["start"]), "e": float(w["end"]),
                 "p": round(float(w.get("probability", 1.0)), 3)}
                for s in r["segments"] for w in s["words"]]

    def stops(ws):
        return sum(bool(re.search(r"[.!?…]$", w["w"])) for w in ws) / max(1, len(ws))
    ws = listen(0)
    # chep ra loi ma gan nhu khong co dau cau thi khong biet cau het o dau -> nghe lai, moi bang cau co dau
    for seed in (1, 2):
        if len(ws) < 25 or stops(ws) >= 0.05:
            break
        again = listen(seed, initial_prompt="Hello. Yes, I know. Well, let's talk about it.")
        if len(again) >= 0.7 * len(ws) and stops(again) > stops(ws):
            ws = again
    json.dump(ws, open(cache, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    return ws


def speech_end(path, start, target):
    """Diem het cau gan `target` nhat (uu tien cau ket thuc bang . ! ?)."""
    ws = [w for w in words_of(path) if w["s"] >= start]
    if not ws:
        return target
    ends = [w["e"] for w in ws if re.search(r"[.!?…]$", w["w"]) and w["e"] <= target + 2.0]
    if ends:
        return min(ends, key=lambda e: abs(e - target))
    before = [w["e"] for w in ws if w["e"] <= target + 1.0]
    return before[-1] if before else target


def rms_track(path):
    """Am luong (dB) moi 0.1s, cache trong ~/.cache/pod-promo-video."""
    cache = cache_path(path, "rms")
    if os.path.exists(cache):
        return json.load(open(cache))
    r = subprocess.run(["ffmpeg", "-i", path, "-vn", "-af",
                        "aresample=44100,asetnsamples=n=4410,astats=metadata=1:reset=1,"
                        "ametadata=print:key=lavfi.astats.Overall.RMS_level", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    vals = [float(x) if x not in ("-inf", "inf") else -90.0
            for x in re.findall(r"RMS_level=(\S+)", r)]
    json.dump(vals, open(cache, "w"))
    return vals


def thumbs(path, fps=4):
    """Anh 16x16 xam moi 0.25s (de so sanh hinh truoc/sau), cache trong ~/.cache/pod-promo-video."""
    cache = cache_path(path, "thumbs")
    if os.path.exists(cache):
        return json.load(open(cache))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-an", "-vf",
                          f"fps={fps},scale=16:16,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    th = [list(raw[i:i + 256]) for i in range(0, len(raw) - 255, 256)]
    json.dump(th, open(cache, "w"))
    return th


def scene_cuts(path):
    """Cac moc (giay) hinh nhay han sang canh khac, do tung khung hinh. Cache."""
    cache = cache_path(path, "cuts")
    if os.path.exists(cache):
        return json.load(open(cache))
    import numpy as np
    size, d, last = 48 * 48 * 3, [], None
    rd = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-an", "-vf",
                           f"fps={FPS},scale=48:48:flags=area,format=bgr24", "-f", "rawvideo", "-"],
                          stdout=subprocess.PIPE)
    while True:
        buf = rd.stdout.read(size)
        if len(buf) < size:
            break
        f = np.frombuffer(buf, np.uint8).astype(np.int16)
        d.append(0.0 if last is None else float(np.abs(f - last).mean()))
        last = f
    rd.stdout.close()
    rd.wait()
    cuts = []
    for i, v in enumerate(d):       # khac han khung truoc va vuot troi so voi cac khung xung quanh
        near = d[max(0, i - 6):i] + d[i + 1:i + 7]
        if v > 14 and v > 3.0 * (sum(near) / max(1, len(near)) + 1.0):
            cuts.append(round(i / FPS, 3))
    json.dump(cuts, open(cache, "w"))
    return cuts


LOOK_MODEL = os.path.join(HERE, "models", "aesthetic_vitb32.pt")
_LOOK = {}


def look_net(x):
    """Diem tham my cua anh (CLIP ViT-B/32 + LAION aesthetic, MIT), ~3 (xau) -> ~7 (dep)."""
    import torch
    import torch.nn.functional as F
    if not _LOOK:
        _LOOK.update({k: v.float() for k, v in torch.load(LOOK_MODEL, map_location="cpu", weights_only=True).items()})
    d = _LOOK

    def ln(t, n):
        return F.layer_norm(t, (t.shape[-1],), d[n + ".weight"], d[n + ".bias"])

    def fc(t, n):
        return F.linear(t, d[n + ".weight"], d[n + ".bias"])
    with torch.no_grad():
        x = F.conv2d(x, d["conv1.weight"], stride=32).flatten(2).transpose(1, 2)
        x = ln(torch.cat([d["class_embedding"].expand(len(x), 1, -1), x], 1) + d["positional_embedding"], "ln_pre")
        for i in range(12):
            p = f"transformer.resblocks.{i}."
            h = ln(x, p + "ln_1")
            b, n, c = h.shape
            q, k, v = (t.view(b, n, 12, 64).transpose(1, 2) for t in
                       F.linear(h, d[p + "attn.in_proj_weight"], d[p + "attn.in_proj_bias"]).chunk(3, -1))
            x = x + fc(F.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape(b, n, c), p + "attn.out_proj")
            h = fc(ln(x, p + "ln_2"), p + "mlp.c_fc")
            x = x + fc(h * torch.sigmoid(1.702 * h), p + "mlp.c_proj")
        e = F.normalize(ln(x[:, 0], "ln_post") @ d["proj"], dim=-1)
        return (e @ d["aes.w"].T + d["aes.b"])[:, 0].tolist()


def look_track(path):
    """Diem hinh moi giay: {"step": giay/anh, "v": [diem]}; gom tham my, tru diem khung qua toi / mo. Cache.
    None neu thieu model (tool van chay, chi khong xet hinh dep xau)."""
    cache = cache_path(path, "look")
    if os.path.exists(cache):
        return json.load(open(cache))
    if not os.path.exists(LOOK_MODEL):
        return None
    import cv2
    import numpy as np
    import torch
    step = max(1.0, probe_duration(path) / 1200)        # clip rat dai: lay thua hon cho nhanh
    s = 320
    # hinh doc: lay phan tren (noi co mat), hinh ngang: lay giua
    rd = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-an", "-vf",
                           f"fps={1 / step:.5f},scale={s}:{s}:force_original_aspect_ratio=increase,"
                           f"crop={s}:{s}:(iw-ow)/2:(ih-oh)*0.35,format=rgb24", "-f", "rawvideo", "-"],
                          stdout=subprocess.PIPE)
    mean = torch.tensor([.48145466, .4578275, .40821073]).view(1, 3, 1, 1)
    std = torch.tensor([.26862954, .26130258, .27577711]).view(1, 3, 1, 1)
    vals, sharp, light, batch = [], [], [], []

    def flush():
        if batch:
            x = torch.from_numpy(np.stack(batch)).permute(0, 3, 1, 2).float() / 255
            vals.extend(look_net((x - mean) / std))
            batch.clear()
    while True:
        buf = rd.stdout.read(s * s * 3)
        if len(buf) < s * s * 3:
            break
        f = np.frombuffer(buf, np.uint8).reshape(s, s, 3)
        g = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY)
        sharp.append(float(cv2.Laplacian(g, cv2.CV_64F).var()))
        light.append(float(g.mean()))
        batch.append(cv2.resize(f, (224, 224), interpolation=cv2.INTER_AREA))
        if len(batch) == 16:
            flush()
    rd.stdout.close()
    rd.wait()
    flush()
    mid = sorted(sharp)[len(sharp) // 2] if sharp else 0
    out = {"step": step, "v": [round(v - (0.8 if l < 28 else 0) - (0.5 if q < 0.25 * mid else 0), 3)
                               for v, q, l in zip(vals, sharp, light)]}
    json.dump(out, open(cache, "w"))
    return out


def frozen_at(path, start, end, least=1.0):
    """Moc dau tien trong [start, end] ma hinh dung yen hoan toan >= `least` giay
    (clip goc bi treo hinh, chi con tieng). None neu khong co."""
    th = thumbs(path)
    run = 0
    for k in range(max(0, int(start * 4 + 0.999)), min(int(end * 4), len(th) - 1)):
        run = run + 1 if sum(abs(x - y) for x, y in zip(th[k], th[k + 1])) <= 8 else 0
        if run >= least * 4:
            return (k + 1 - run) / 4
    return None


def look_bonus(path, start, end):
    """Doan nay dep hon (+) hay xau hon (-) mat bang chung cua clip, toi da 1.5 diem.
    2 giay dau duoc tinh nang hon vi quyet dinh nguoi xem co luot qua khong."""
    t = look_track(path)
    if not t or not t["v"]:
        return 0.0
    v, step = t["v"], t["step"]

    def avg(a_, b):
        part = v[int(a_ / step):max(int(a_ / step) + 1, int(b / step + 0.999))]
        return sum(part) / len(part) if part else sum(v) / len(v)
    d = 0.65 * avg(start, end) + 0.35 * avg(start, start + 2) - sum(v) / len(v)
    return max(-1.5, min(1.5, 1.5 * d))


def edge_cuts(path, start, s_end, t_end, voice=True):
    """Chinh 2 dau doan de khong loe canh khac: tra ve (moc bat dau moi, moc hinh phai dung truoc).
    start: bat dau doan; s_end: noi xong; t_end: khung cuoi can dung (het chuyen canh)."""
    cuts = scene_cuts(path)
    first = [c for c in cuts if start + 0.01 < c <= start + 0.45]
    new = first[-1] if first else start
    if new > start:
        # khong cat mat tu dau tien
        w = next((x["s"] for x in (words_of(path) if voice else []) if x["e"] > start + 0.05), None)
        if w is not None and new > w + 0.12:
            new = start
    last = [c for c in cuts if max(new + 2, s_end - 0.25) < c < t_end]
    stop = [last[0] - 1.5 / FPS] if last else []
    still = frozen_at(path, max(new + 2, s_end - 0.25), t_end + 1)
    if still and still < t_end:
        stop.append(still)
    return new, (min(stop) if stop else None)


def visual_jump(th, t0, t1, fps=4):
    """Muc doi hinh (0-255) giua 2 thoi diem."""
    i, j = min(int(t0 * fps), len(th) - 1), min(int(t1 * fps), len(th) - 1)
    if i < 0 or j < 0:
        return 0.0
    return sum(abs(x - y) for x, y in zip(th[i], th[j])) / 256


# ===================== TU CAT HIGHLIGHT TU INTRO DAI =====================
STRONG_WORDS = set("""never always love hate kill killed die died dead war god damn hell
blood fight fought battle heart woman women man men mother mom father wife husband honor
truth lie lies remember forget forever nothing everything bullets bang gun sword""".split())
WEAK_STARTS = {"and", "but", "so", "because", "or", "then", "which", "that", "um", "uh", "well"}


JOINING = set("""when what that if because while where who how as since than the a an my your his her
and or but so of to in on at for with think thinking thought know knew said say says guess mean like""".split())


def sentences_of(words):
    """Gom tu thanh cau theo dau . ! ? hoac khoang lang > 0.9s."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        if re.search(r"[.!?…]$", w["w"]) or nxt is None or nxt["s"] - w["e"] > 0.9:
            out.append(cur)
            cur = []
    return out


ID_MODEL = os.path.join(HERE, "models", "face_recognition_sface_2021dec_int8.onnx")
SAME_FACE = 0.38    # do giong (cosine) toi thieu de coi la cung 1 nguoi


def faces_of(path, fps=2):
    """Moi 0.5s: danh sach dac trung khuon mat (toi da 2 mat lon nhat) trong hinh; [] neu khong co mat.
    Cache. None neu thieu OpenCV/model."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    if not (os.path.exists(FACE_MODEL) and os.path.exists(ID_MODEL)):
        return None
    cache = cache_path(path, "faceid2")
    if os.path.exists(cache):
        return json.load(open(cache))
    w, h = probe_video(path)
    sw_ = 480
    fh = round(sw_ * h / w / 2) * 2
    pr = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-an", "-vf",
                           f"fps={fps},scale={sw_}:{fh},format=bgr24", "-f", "rawvideo", "-"],
                          stdout=subprocess.PIPE)
    det = cv2.FaceDetectorYN.create(FACE_MODEL, "", (sw_, fh), 0.85, 0.3, 20)  # 0.85: loai mat tranh ve, thu bong
    rec = cv2.FaceRecognizerSF.create(ID_MODEL, "")
    out, size = [], sw_ * fh * 3
    while True:
        buf = pr.stdout.read(size)
        if len(buf) < size:
            break
        fr = np.frombuffer(buf, np.uint8).reshape(fh, sw_, 3).copy()
        res = None
        for k in (1, 2, 4):     # mat can canh qua to -> thu nho anh moi nhan ra
            small = fr if k == 1 else cv2.resize(fr, (sw_ // k, fh // k), interpolation=cv2.INTER_AREA)
            det.setInputSize((small.shape[1], small.shape[0]))
            _, res = det.detect(small)
            if res is not None:
                res = res.copy()
                res[:, :14] *= k
                break
        big = sorted((f_ for f_ in (res if res is not None else []) if f_[2] * f_[3] >= 0.002 * sw_ * fh),
                     key=lambda f_: -f_[2] * f_[3])[:2]
        feats = []
        for f_ in big:
            v = rec.feature(rec.alignCrop(fr, f_))[0]
            feats.append([round(float(x), 4) for x in v / max(1e-6, float(np.linalg.norm(v)))])
        out.append(feats)
    pr.stdout.close()
    pr.wait()
    json.dump(out, open(cache, "w"))
    return out


_OPEN = {}


def opening_ok(path, t, ref):
    """0.7s dau cua doan bat dau tai `t`: khong chuyen sang canh khac va khong phai mat nguoi khac."""
    key = (path, round(t, 2))
    if key in _OPEN:
        return _OPEN[key]
    import cv2
    import numpy as np
    w, h = probe_video(path)
    fh = round(480 * h / w / 2) * 2
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, t):.3f}", "-t", "0.75", "-i", path, "-an", "-vf",
                          f"fps=5,scale=480:{fh},format=bgr24", "-f", "rawvideo", "-"], capture_output=True).stdout
    n = len(raw) // (480 * fh * 3)
    fr = np.frombuffer(raw, np.uint8)[: n * 480 * fh * 3].reshape(n, fh, 480, 3)
    ok = n > 0
    tiny = [cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (16, 16), interpolation=cv2.INTER_AREA).astype(int) for f in fr]
    cut = any(np.abs(a - b).mean() > 18 for a, b in zip(tiny, tiny[1:]))
    has = []
    det = cv2.FaceDetectorYN.create(FACE_MODEL, "", (480, fh), 0.7, 0.3, 20)
    rec = cv2.FaceRecognizerSF.create(ID_MODEL, "")
    sims = []
    for f in fr:
        _, res = det.detect(f.copy())
        has.append(False)
        for q in (res if res is not None else []):
            if q[2] * q[3] >= 0.002 * 480 * fh:
                v = rec.feature(rec.alignCrop(f.copy(), q))[0]
                sims.append(float(v @ np.array(ref)) / max(1e-6, float(np.linalg.norm(v))))
                has[-1] = has[-1] or sims[-1] >= SAME_FACE
    if sims and max(sims) < SAME_FACE:
        ok = False      # chi thay nguoi khac (nguoi phong van)
    if cut and not (has[0] and has[-1]):
        ok = False      # vua mo dau da nhay canh ma 1 trong 2 canh khong co nhan vat
    _OPEN[key] = ok
    return ok


def main_person(paths, known=None):
    """Nhan vat chinh = nguoi xuat hien o nhieu clip intro nhat (roi den nhieu thoi gian nhat).
    Tra ve vector dac trung, hoac None. `known`: nhan vat da xac dinh lan truoc -> giu neu van la nguoi do."""
    import numpy as np
    groups = []     # [tong vector, so mau, {clip: so mau}]
    for n, p in enumerate(paths):
        for feats in faces_of(p) or []:
            for v in feats:
                v = np.array(v)
                best = max(groups, key=lambda g: float(v @ g[0]) / np.linalg.norm(g[0]), default=None)
                if best is not None and float(v @ best[0]) / np.linalg.norm(best[0]) > 0.4:
                    best[0] = best[0] + v
                    best[1] += 1
                    best[2][n] = best[2].get(n, 0) + 1
                else:
                    groups.append([v.copy(), 1, {n: 1}])
    if not groups:
        return known
    g = max(groups, key=lambda g: (sum(c >= 4 for c in g[2].values()), g[1]))
    ref = g[0] / np.linalg.norm(g[0])
    if known is not None and float(ref @ np.array(known)) > 0.5:
        return known
    return [round(float(x), 4) for x in ref]


def face_track(path, ref=None):
    """Moi 0.5s: 1 neu co nhan vat chinh `ref` (hoac mat nguoi bat ky neu ref=None) trong hinh."""
    fs = faces_of(path)
    if fs is None:
        return None
    if ref is None:
        return [1 if f else 0 for f in fs]
    return [1 if any(sum(x * y for x, y in zip(v, ref)) >= SAME_FACE for v in f) else 0 for f in fs]


def inpaint_logos(path, start, dur, pre, boxes):
    """Xoa logo bang inpaint cua OpenCV tung khung (min hon delogo), ghi ra file tam
    (chi hinh, da cat vien den). Tra ve duong dan, hoac None neu khong lam duoc."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    w, h = map(int, pre.split(":")[:2]) if pre else probe_video(path)
    w, h = w // 2 * 2, h // 2 * 2
    vf = (f"crop={pre}," if pre else "") + f"crop={w}:{h}:0:0,fps={FPS},format=bgr24"
    out = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False).name
    rd = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", str(start), "-t", f"{dur:.3f}", "-i", path,
                           "-an", "-vf", vf, "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    wr = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                           "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-", "-c:v", "libx264",
                           "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", out],
                          stdin=subprocess.PIPE)
    # mask chi gom NET logo (diem anh co canh ro, dung yen o hau het cac khung), khong to
    # ca hop -> phan nen/toc xung quanh giu nguyen, khong bi nhoe thanh mang
    smp = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", f"{dur:.3f}", "-i", path,
                          "-an", "-vf", vf.replace(f"fps={FPS}", f"fps={min(4.0, 24 / max(dur, 1)):.3f}"),
                          "-f", "rawvideo", "-"], capture_output=True).stdout
    nS = len(smp) // (w * h * 3)
    G = [cv2.cvtColor(np.frombuffer(smp[i * w * h * 3:(i + 1) * w * h * 3], np.uint8).reshape(h, w, 3),
                      cv2.COLOR_BGR2GRAY) for i in range(nS)]
    rois = []
    for b in boxes:
        m = 10
        x0, y0 = max(0, b[0] - m), max(0, b[1] - m)
        x1, y1 = min(w, b[0] + b[2] + m), min(h, b[1] + b[3] + m)
        box = np.zeros((y1 - y0, x1 - x0), np.uint8)
        box[b[1] - y0:b[1] - y0 + b[3], b[0] - x0:b[0] - x0 + b[2]] = 1
        if nS >= 4:
            ed = [cv2.Canny(g[y0:y1, x0:x1], 60, 160) > 0 for g in G]
            ed = [cv2.dilate(e.astype(np.uint8), np.ones((3, 3), np.uint8)) for e in ed]
            stack = np.stack([g[y0:y1, x0:x1] for g in G]).astype(np.float32)
            keep = (np.mean(ed, axis=0) >= 0.8) & (stack.std(axis=0) < 14)
            mask = cv2.dilate(keep.astype(np.uint8) * 255, np.ones((5, 5), np.uint8), iterations=2)
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8)) * box
            if mask.sum() < 255 * 20:
                mask = box * 255
        else:
            mask = box * 255
        rois.append((x0, y0, x1, y1, mask.astype(np.uint8)))
    n = 0
    size = w * h * 3
    while True:
        buf = rd.stdout.read(size)
        if len(buf) < size:
            break
        fr = np.frombuffer(buf, np.uint8).reshape(h, w, 3).copy()
        for x0, y0, x1, y1, mask in rois:
            fr[y0:y1, x0:x1] = cv2.inpaint(np.ascontiguousarray(fr[y0:y1, x0:x1]), mask, 5,
                                           cv2.INPAINT_TELEA)
        wr.stdin.write(fr.tobytes())
        n += 1
    rd.stdout.close()
    rd.wait()
    wr.stdin.close()
    wr.wait()
    if n == 0 or wr.returncode != 0:
        os.unlink(out)
        return None
    return out


def find_highlights(path, min_len=8.0, max_len=18.0, ideal=13.0, top=5,
                    min_gap=0.6, use_faces=True, open_end=False, every=False,
                    face_run=0.0, ref=None):
    """Cham diem cac doan gom nhieu cau lien tiep, tra ve top doan hay nhat.

    Tieu chi: tron cau (bat dau dau cau, ket thuc het cau), do dai gan `ideal`,
    noi lien mach, giong co nhan nhan (am luong dao dong), cau chot ngan & manh,
    khong bat dau bang 'and/but/so...', Whisper nghe ro.
    Khong ghep qua ranh gioi: ngung noi > 1.5s, hoac ngung > 0.6s ma hinh doi han sang canh khac.
    """
    words = words_of(path)
    sents = sentences_of(words)
    widx = {id(w): k for k, w in enumerate(words)}
    ft = face_track(path, ref) if use_faces else None
    th = thumbs(path)
    if ft:  # khong nhan ra mat nhung hinh van la canh do (quay dau, tay che mat) -> van co nhan vat;
        #     hinh doi han (bien, nguoi phong van) -> canh chen
        fs = faces_of(path)
        ft = [1 if (v == 0 and not fs[i] and ((i > 0 and ft[i - 1] and visual_jump(th, i / 2 - 0.5, i / 2) < 14) or
                                              (i + 1 < len(ft) and ft[i + 1] and
                                               visual_jump(th, i / 2, i / 2 + 0.5) < 14))) else v
              for i, v in enumerate(ft)]

    def clause_start(ws, k):
        """Tu thu k co the mo dau doan khong: sau cho ngung ro, hoac "I ..." mo y moi (khong phai "when I")."""
        prev = re.sub(r"\W", "", ws[k - 1]["w"].lower())
        if prev in JOINING:
            return False
        return ws[k]["s"] - ws[k - 1]["e"] >= 0.35 or re.match(r"I('|$)", ws[k]["w"]) is not None

    def noface(s, e):
        if not ft:
            return 0.0
        seg_ = ft[int(s * 2):max(int(s * 2) + 1, int(e * 2))]
        return 1 - sum(seg_) / len(seg_) if seg_ else 0.0
    rms = rms_track(path)

    def boundary(a_, b):
        g = b["s"] - a_["e"]
        return g > 1.5 or (g > 0.6 and visual_jump(th, a_["e"] - 0.2, b["s"] + 0.2) > 28)

    def loud(s, e):
        seg = rms[int(s * 10):max(int(s * 10) + 1, int(e * 10))]
        if not seg:
            return -60.0, 0.0
        m = sum(seg) / len(seg)
        return m, (sum((x - m) ** 2 for x in seg) / len(seg)) ** 0.5

    clip_loud = sum(rms) / max(1, len(rms))
    cands = []
    for i in range(len(sents)):
        for j in range(i, len(sents)):
            s0, s1 = sents[i][0]["s"], sents[j][-1]["e"]
            dur = s1 - s0
            ws = [w for k in range(i, j + 1) for w in sents[k]]
            if any(boundary(x, y) for x, y in zip(ws, ws[1:])) or dur > max_len:
                break
            # mo dau bang canh chen (bien, do vat...) -> bat dau tu y moi dau tien khi nhan vat
            # da len hinh (tu viet hoa, vd "I've been..."), bo phan noi de len canh chen
            trimmed = False
            pe = sents[i - 1][-1]["e"] if i > 0 else 0.0
            if ft and (noface(s0 + 0.05, s0 + 0.3) > 0 or
                       (ref and not opening_ok(path, max(pe + 0.05, s0 - 0.25), ref))):
                fo = next((k / 2 for k in range(int(s0 * 2), min(len(ft), int(s0 * 2) + 7)) if ft[k]), None)
                k2 = next((k for k, w in enumerate(ws) if fo is not None and k > 0
                           and w["s"] >= fo - 0.1 and clause_start(ws, k)
                           and (not ref or opening_ok(path, w["s"] - 0.1, ref))), None)
                if k2 is None or ws[k2]["s"] - s0 > 3.5:
                    continue
                ws = ws[k2:]
                s0, dur, trimmed = ws[0]["s"], s1 - ws[0]["s"], True
            if dur < min_len:
                continue
            if not re.search(r"[.!?…]$", ws[-1]["w"]) and not (open_end and ws[-1] is words[-1]):
                continue
            said = [re.sub(r"\W", "", "".join(w["w"] for w in sents[k]).lower()) for k in range(i, j + 1)
                    if len(sents[k]) >= 3]
            if len(set(said)) < len(said):      # clip bi lap lai cung mot cau
                continue
            # phai NOI HET Y: sau cau cuoi co khoang ngung that (khong bi cat khi dang noi)
            k_last = widx[id(ws[-1])]
            nxt = words[k_last + 1] if k_last + 1 < len(words) else None
            gap_after = (nxt["s"] - s1) if nxt else 99.0
            if gap_after < min_gap:
                continue
            # ngung ngan ma cau sau noi tiep y ("and/but...", chu thuong) -> chua xong
            if gap_after < 0.6 and nxt and (nxt["w"][:1].islower() or
                                            re.sub(r"\W", "", nxt["w"].lower()) in WEAK_STARTS):
                continue
            # ket bang cau hoi ma ngay sau con cau tra loi -> chua xong
            if ws[-1]["w"].endswith("?") and gap_after < 1.5:
                continue
            # canh chen khong co nguoi (quang cao, do vat...) -> loai / tru diem
            nf = noface(s0, s1)
            if face_run:    # muc noi long: cho phep tay che mat / quay di chop nhoang, khong cho canh chen dai
                seg_ = ft[int(s0 * 2):int(s1 * 2)] if ft else []
                run = max((len(x) for x in "".join(map(str, seg_)).split("1")), default=0) / 2
                if nf > 0.25 or run > face_run or noface(s0, s0 + 1.0) > 0.5:
                    continue
            elif nf * dur > 0.8 or noface(s0, s0 + 1.0) > 0.5:
                continue                                  # co canh chen khong co nhan vat / mo dau khong thay mat
            gaps = [b["s"] - a_["e"] for a_, b in zip(ws, ws[1:])]
            long_gaps = sum(g - 1.0 for g in gaps if g > 1.0)  # ngung lau hon 1s (phan vuot)
            m, var = loud(s0, s1)
            first = re.sub(r"\W", "", ws[0]["w"].lower())
            last_sent = sents[j]
            last_txt = " ".join(w["w"] for w in last_sent)
            strong = sum(1 for w in ws if re.sub(r"\W", "", w["w"].lower()) in STRONG_WORDS)
            conf = sum(w.get("p", 1.0) for w in ws) / len(ws)
            score = (
                - abs(dur - ideal) * 0.25                 # gan do dai ly tuong
                - long_gaps * 0.8                         # khong ngat quang
                + min(len(ws) / dur, 3.2) * 0.6           # noi lien mach
                + var * 0.08 + (m - clip_loud) * 0.05     # co nhan nhan, co luc
                + min(strong, 4) * 0.35                   # tu ngu manh
                + (0.8 if last_txt.endswith("!") else 0)
                - nf * 4                                  # co canh khong thay nhan vat
                + min(gap_after, 2.0) * 0.3               # ket o cho ngung ro rang
                + (0.6 if len(last_sent) <= 8 else 0)     # cau chot ngan, de nho
                - (1.2 if first in WEAK_STARTS else 0)    # khong mo dau bang "and/but"
                - (1.5 if ws[0]["w"][:1].islower() else 0)
                + (conf - 0.8) * 3                        # Whisper nghe ro
            )
            if trimmed:
                k_first = widx[id(ws[0])]
                start = max(words[k_first - 1]["e"] + 0.02, s0 - 0.12)
            else:
                prev_end = sents[i - 1][-1]["e"] if i > 0 else 0.0
                start = max(prev_end + 0.05, s0 - 0.25)
            cands.append({"start": round(start, 2), "speech_end": round(s1, 2),
                          "dur": round(dur, 2), "score": round(score, 2),
                          "next": round(nxt["s"], 2) if nxt else 0,
                          "text": " ".join(w["w"] for w in ws)})
    cands.sort(key=lambda c: -c["score"])
    if every:
        return cands
    picked = []  # bo cac doan trung lap nhau qua nhieu
    for c in cands:
        if all(min(c["speech_end"], p["speech_end"]) - max(c["start"], p["start"]) < 3 for p in picked):
            picked.append(c)
        if len(picked) >= top:
            break
    return picked


SHORT_CLIP = 23.0   # clip ngan hon muc nay: dung ca clip lam 1 intro


def analyzed(path):
    """Da nghe + nhan mat clip nay chua (phan cham)."""
    return all(os.path.exists(cache_path(path, k)) for k in ("ready2", "cuts"))


def analyze(path):
    n = probe_duration(path)
    if has_audio(path):
        words_of(path)
        rms_track(path)
        beat_of(path)
    faces_of(path)
    thumbs(path)
    scene_cuts(path)
    if n > NOVOICE_LEN + 1:     # clip ngan hon dung ca clip, khong can cham diem hinh
        look_track(path)
    json.dump({"len": n}, open(cache_path(path, "ready2"), "w"))


def quiet_window(path, ref=None):
    """Clip khong co giong noi: chon (bat dau, ket thuc) cua NOVOICE_LEN giay dang xem nhat.
    Uu tien hinh dep, thay ro nhan vat chinh (nhat la giay dau tien)."""
    n = probe_duration(path)
    if n <= NOVOICE_LEN + 1:
        return 0.0, round(min(n, NOVOICE_LEN), 2)
    cuts = scene_cuts(path)
    last = n - NOVOICE_LEN - 1.0        # con du hinh cho luc chuyen canh
    starts = {0.0} | {round(c + 1 / FPS, 3) for c in cuts if c <= last}
    if len(starts) < 4:                 # clip 1 canh dai: thu moi giay
        starts |= {float(k) for k in range(1, int(max(0, last)) + 1)}
    look, ft = look_track(path), face_track(path, ref)
    if look and look["v"]:
        v, step = look["v"], look["step"]
    else:
        v, step = [0.0], n

    def part(track, per, a_, b):
        got = track[int(a_ / per):max(int(a_ / per) + 1, int(b / per + 0.999))]
        return sum(got) / len(got) if got else 0.0
    best = None
    for s in sorted(starts):
        e = s + NOVOICE_LEN
        score = 0.65 * part(v, step, s, e) + 0.35 * part(v, step, s, s + 2)
        if ft:
            score += 1.2 * part(ft, 0.5, s, e) + 0.8 * part(ft, 0.5, s, s + 1)
        if frozen_at(path, s, e) is not None:
            score -= 3
        if any(s + 0.1 < c < s + 0.7 for c in cuts):     # vua mo dau da nhay canh
            score -= 0.4
        if best is None or score > best[0] + 0.05:       # gan bang nhau: lay doan som hon
            best = (score, s, e)
    return best[1], round(best[2], 2)


def segments(path, ref=None, earlier=False):
    """Tu cat 1 clip thanh cac doan intro khong trung nhau, xep theo thu tu thoi gian.
    Moi doan: start, end (het loi noi), next (cau sau bat dau), text, voice, whole, score,
    old (ban cu cua tool cung cat y het: ca clip ngan). `ref`: khuon mat nhan vat chinh (main_person)."""
    tag = hashlib.md5(json.dumps(ref).encode()).hexdigest()[:8]
    if earlier:     # cach cat cua cac ban truoc: [danh sach doan], moi nhat truoc
        olds = [cache_path(path, k + tag) for k in ("seg9", "seg6")]
        return [json.load(open(f, encoding="utf-8")) for f in olds if os.path.exists(f)]
    cache = cache_path(path, "seg10" + tag)
    if os.path.exists(cache):
        return json.load(open(cache, encoding="utf-8"))
    n = probe_duration(path)
    words = words_of(path) if has_audio(path) else []

    def whole():
        voice = bool(words) and has_voice(path, 0, n)
        end = 0.0
        if voice:
            end = speech_end(path, 0, n)
            last = [w for w in words if w["e"] <= end + 0.01]
            if last and last[-1]["w"].endswith("?") and words[-1]["e"] > end:
                end = words[-1]["e"]        # khong dung o cau hoi khi phia sau con cau tra loi
        nxt = next((w["s"] for w in words if w["s"] > end), 0) if voice else 0
        if not voice:
            start, end = quiet_window(path, ref)
            return {"start": start, "end": end, "next": 0, "voice": False, "whole": True, "score": 0,
                    "old": start == 0, "text": ""}
        return {"start": 0.0, "end": end, "next": nxt, "voice": voice, "whole": True, "score": 0, "old": True,
                "text": " ".join(w["w"] for w in words if w["e"] <= end + 0.01) if voice else ""}

    picked = []
    if n > SHORT_CLIP and len(words) >= 3:
        strict = find_highlights(path, every=True, ref=ref)
        ft = face_track(path)      # mat bat ky: ca clip hau nhu khong thay mat -> quay nghieng/xa
        seen = bool(ft) and sum(ft) / len(ft) >= 0.4
        loose = find_highlights(path, every=True, min_gap=0.25, open_end=True, use_faces=seen, face_run=1.5, ref=ref)
        keys = {(c["start"], c["speech_end"]) for c in strict}
        cands = strict + [dict(c, score=c["score"] - 2) for c in loose
                          if (c["start"], c["speech_end"]) not in keys and c["score"] >= 0
                          and re.sub(r"\W", "", c["text"].split()[0].lower()) not in WEAK_STARTS]
        cands = [c for c in cands if has_voice(path, c["start"], c["speech_end"])]
        cands = [c for c in cands if frozen_at(path, c["start"], c["speech_end"]) is None]
        cuts = scene_cuts(path)
        for c in cands:     # uu tien doan hinh dep, tranh doan ma hinh nhay canh ngay o 2 dau
            a_, b = c["start"], c["speech_end"]
            near = sum(1 for x in cuts if a_ + 0.01 < x < a_ + 0.8 or b - 0.25 < x < b + MIN_T)
            c["score"] = round(c["score"] + look_bonus(path, a_, b) - 0.6 * near, 2)
        # chon to hop doan khong chong nhau co tong diem cao nhat
        cands.sort(key=lambda c: c["speech_end"])
        best = [(0.0, [])]
        for k, c in enumerate(cands):
            p = next((q + 1 for q in range(k - 1, -1, -1) if cands[q]["speech_end"] <= c["start"] + 0.05), 0)
            take = best[p][0] + max(0.2, c["score"] + 4)
            best.append((take, best[p][1] + [c]) if take > best[-1][0] else best[-1])
        import difflib
        for c in sorted(best[-1][1], key=lambda c: -c["score"]):
            if any(difflib.SequenceMatcher(None, c["text"].lower(), p["text"].lower()).ratio() > 0.7 for p in picked):
                continue
            picked.append({"start": c["start"], "end": c["speech_end"], "next": c["next"], "voice": True,
                           "whole": False, "score": c["score"], "old": False, "text": c["text"]})
    if not picked:
        w = whole()
        if w["voice"] and w["end"] > 18.0:      # khong tim duoc doan tron y: lay cac cau dau <= 18s
            stop = frozen_at(path, 0, 18.0)     # dung truoc cho hinh bi treo, neu truoc do du dai
            stop = stop if stop and stop >= 5 else 18.0
            ends = [s_ for s_ in sentences_of(words) if s_[-1]["e"] <= stop and not s_[-1]["w"].endswith("?")]
            if ends:
                end = ends[-1][-1]["e"]
                w.update(end=end, old=False, next=next((x["s"] for x in words if x["s"] > end), 0),
                         text=" ".join(x["w"] for x in words if x["e"] <= end + 0.01))
        elif n > SHORT_CLIP:
            w["old"] = False
        picked = [w]
    picked.sort(key=lambda c: c["start"])
    json.dump(picked, open(cache, "w", encoding="utf-8"), ensure_ascii=False)
    return picked


def voice_doubt(path, g):
    """Ly do nen nghe lai doan intro nay (tool khong chac la loi noi hay bai hat); "" neu kha chac.
    Co y danh dau hoi du: bo sot te hon nghe thua vai doan."""
    if not has_audio(path):
        return ""
    ws = words_of(path)
    if g["voice"]:
        ws = [w for w in ws if g["start"] - 0.2 <= w["s"] < g["end"]]
    if not ws:
        return ""
    conf = sum(w.get("p", 1.0) for w in ws) / len(ws)
    if g["voice"]:
        if beat_of(path) >= 0.6:
            return "tool đang giữ tiếng, nhưng clip có nhạc đều nhịp nên lời này có thể là bài hát"
        return "tool đang giữ tiếng, nhưng nghe lời không rõ" if conf < 0.65 else ""
    if len(ws) >= 5 and conf >= 0.4:
        return "tool đang tắt tiếng, nhưng nghe được lời: “" + " ".join(w["w"] for w in ws[:14]) + "…”"
    return ""


def set_voice(g, path, keep, ref=None):
    """Nguoi dung tu dat tieng intro cho 1 doan: keep=True giu giong nhan vat, False tat tieng. Tra ve doan moi."""
    if keep == g["voice"]:
        return g
    if not keep:
        if g["whole"]:
            start, end = quiet_window(path, ref)
        else:
            start, end = g["start"], min(g["end"], g["start"] + NOVOICE_LEN)
        return dict(g, start=start, end=end, next=0, voice=False, text="")
    n = probe_duration(path)
    words = words_of(path) if has_audio(path) else []
    ends = [s_[-1]["e"] for s_ in sentences_of(words) if s_[-1]["e"] <= 18.0] if words else []
    end = ends[-1] if ends else min(n, 18.0)
    return dict(g, start=0.0, end=end, next=next((w["s"] for w in words if w["s"] > end), 0), voice=True,
                text=" ".join(w["w"] for w in words if w["e"] <= end + 0.01))


# ===================== AM LUONG =====================
LOUD = -14.0        # do to chung cua moi video (LUFS), muc cac mang xa hoi dung
PEAK = 0.78         # dinh am thanh toi da (-2.2 dB): chua cho cho viec nen AAC


def loudness(path, start=0.0, length=0.0):
    """Do to trung binh (LUFS) cua 1 doan; None neu im lang / khong do duoc."""
    cut = (["-ss", f"{start:.3f}"] if start > 0 else []) + (["-t", f"{length:.3f}"] if length > 0 else [])
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *cut, "-i", path, "-vn", "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True, errors="replace").stderr
    got = re.findall(r"I:\s+(-?[\d.]+) LUFS", r)
    return float(got[-1]) if got and float(got[-1]) > -60 else None


def level_gain(path, start, length):
    """Can tang/giam bao nhieu dB de doan nay to dung LOUD."""
    v = loudness(path, start, length)
    return 0.0 if v is None else max(-20.0, min(16.0, LOUD - v))


def master(raw, out):
    """Dua ca ban tron ve dung LOUD, chan dinh. Chi 1 muc tang chung nen khong lam nhac phap phong."""
    v = loudness(raw)
    gain = 0.0 if v is None else max(-20.0, min(20.0, LOUD - v))
    for _ in range(4):
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af",
                            f"volume={gain:.2f}dB,aresample=192000,alimiter=limit={PEAK}:attack=5:release=80:level=disabled,"
                            "aresample=48000", "-c:a", "pcm_s24le", out], stderr=subprocess.PIPE, text=True, errors="replace")
        if r.returncode:
            raise RuntimeError("ffmpeg loi (am luong):\n" + r.stderr[-1500:])
        got = None if v is None else loudness(out)
        if got is None or abs(LOUD - got) < 0.3 or gain >= 20:
            return
        gain = min(20.0, gain + LOUD - got)      # chan dinh lam nho di mot chut -> bu lai


# ===================== DUNG VIDEO =====================
def song_for(a, voice, intro_len, T, music_in, prod_len):
    """Cat san doan nhac cho video ra file wav tam. Tra ve {"file", "fade", "note"}; None neu khong nghe duoc bai.

    Co giong: nhac im cho het cau, to dan trong luc chuyen canh, moc chinh roi dung luc san pham hien ra.
    Khong giong: nhac chay tu dau video, doan dan vao nam duoi intro, moc chinh van roi dung luc do."""
    if not music_pick.analyze(a.music)["ok"]:
        return None
    drop = max(T * 0.6, music_in + 0.35)            # (tinh tu dau chuyen canh) san pham da hien ro
    total = intro_len + prod_len
    if voice:
        lead, length = drop, prod_len
    else:
        lead, length = intro_len + drop, total
    fade = drop - music_in if voice else 0.4
    if a.music_start >= 0:
        mark, note = a.music_start, "ban chon"
        if not voice:       # nhac nghe duoc ngay tu dau video -> dung giay nguoi dung ghi
            lead, fade = 0.0, 0.05
    else:
        mark, note = a.music_spot, "doan noi bat"
        if mark < 0:
            mark = music_pick.spots(a.music, length - lead, lead - (music_in if voice else 0))[0]["t"]
        if not voice and mark - lead < music_pick.analyze(a.music)["a"] - 0.05:
            lead = 0.0      # bai khong du doan dan vao -> vao thang doan hay
            fade = 0.05
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        out = f.name
    wait = max(0.0, lead - mark)        # moc o sat dau bai -> chen im lang phia truoc
    try:
        loops = music_pick.write_clip(a.music, mark - lead, length, out, wait)
    except BaseException:
        os.unlink(out)
        raise
    return {"file": out, "fade": fade,
            "note": f"nhac: {note} tu {int(mark) // 60}:{mark % 60:04.1f} cua bai"
                    + (f", lap lai {loops} lan (bai ngan hon video)" if loops else "")}


def build(a):
    name = (random.Random(a.seed if a.seed is not None else a.out).choice(list(TRANSITIONS))
            if a.transition == "random" else a.transition)
    xf, T, out_fx, in_fx = TRANSITIONS[name]
    gpu = ""
    if xf == "gpu":
        gpu, xf = gpu_device(), GPU_TRANSITIONS[name][1]
        if not gpu:
            print(f"card do hoa khong chay duoc '{name}' -> dung kieu thay the '{xf}'")

    clip_len = probe_duration(a.intro)
    clean_end = min(a.clean_end or clip_len, clip_len)
    # ----- intro co giong nhan vat khong? (auto: Whisper nghe; voice/mute: ep) -----
    if a.intro_audio == "auto":
        if a.no_whisper:
            voice = has_audio(a.intro)
        else:
            probe_end = a.intro_end or clip_len
            voice = has_voice(a.intro, a.intro_start, probe_end)
    else:
        voice = a.intro_audio == "voice"

    hls = []
    if a.speech_end:    # doan da chon san (batch_videos / segments)
        s_end = a.speech_end
    elif voice:
        # intro dai (hoac --highlight): tu chon doan hay nhat, tron cau
        auto_hl = a.highlight or (not a.intro_end and not a.intro_start and clip_len > a.hl_max + 5)
        if auto_hl and not a.no_whisper:
            hls = find_highlights(a.intro, a.hl_min, a.hl_max)
        if hls:
            h = hls[min(a.hl_rank, len(hls)) - 1]
            a.intro_start = h["start"]
            s_end = h["speech_end"]
            print(f"highlight #{a.hl_rank}: {h['start']:.2f}-{s_end:.2f}s  \"{h['text']}\"")
        else:
            target = a.intro_end or clip_len
            s_end = target if a.no_whisper else speech_end(a.intro, a.intro_start, target)
    else:
        # khong co giong nhan vat: tat tieng intro, cat theo moc ghi (hoac NOVOICE_LEN giay)
        s_end = a.intro_end or min(clip_len, a.intro_start + NOVOICE_LEN)
        s_end = min(s_end, clean_end) - BREATH
        print("intro: khong co giong nhan vat -> tat tieng intro, nhac chay tu dau video")

    # Khong de loe canh khac o 2 dau doan intro (hinh goc nhay canh ngay sau khi mo dau / luc dang chuyen canh)
    new_start, cut = edge_cuts(a.intro, a.intro_start, s_end, s_end + BREATH + T,
                               voice and not a.no_whisper)
    if new_start > a.intro_start:
        print(f"tranh dinh canh dau: bat dau tu {new_start:.2f}s thay vi {a.intro_start:.2f}s")
        a.intro_start = new_start
    if cut and cut < clean_end:
        print(f"tranh dinh canh cuoi: hinh goc doi canh / dung hinh luc {cut:.2f}s")
        clean_end = cut
    if clean_end - s_end < T:       # it hinh sach -> chuyen canh gon lai, bot de len loi noi
        T = round(max(min(MIN_T, T), clean_end - s_end), 3)

    # Khong bao gio dung hinh: neu hinh sach het truoc khi noi xong, chuyen canh som
    # va de giong noi tiep de len canh san pham (J-cut), nhac chi vao sau khi het cau.
    v_end = min(s_end + BREATH, clean_end - T)
    intro_len = v_end - a.intro_start   # vi tri chuyen canh tren timeline
    v_src_end = v_end + T
    a_end = min(s_end + VOICE_TAIL, clip_len)
    if a.next_word:     # nguoi khac noi tiep ngay sau do -> khong de lot tieng dau cau sau
        a_end = max(s_end + 0.05, min(a_end, a.next_word - 0.03))
    music_in = max(0.0, s_end + 0.15 - v_end)  # giay (tinh tu dau canh san pham) nhac bat dau len

    prod_len = a.product_len or (probe_duration(a.product) - a.product_start)
    total = intro_len + prod_len
    music = song_for(a, voice, intro_len, T, music_in, prod_len) if a.music else None
    zoom_len = intro_len + T

    # clip san pham quay khong co tieng -> dung tieng im de khong loi
    prod_a = "[1:a]" if has_audio(a.product) else "anullsrc=r=48000:cl=stereo,"

    cap_text, cap_size = caption_layout(a.caption.replace("\\n", "\n"))
    cap_png, cap_h = None, 0
    if cap_text.strip():
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            cap_png = f.name
        cap_h = render_caption(cap_text, cap_size, cap_png)[1]

    # khung intro bat dau ngay duoi caption (caption luon bat dau tu SAFE_TOP)
    area_top = SAFE_TOP + (cap_h - 48) + CAP_GAP if cap_png else BOX_Y
    box_h = min(a.intro_box_h, FIT_BOTTOM - area_top) // 2 * 2
    seg = v_src_end - a.intro_start
    # ----- vien den: tu cat (neu khong ghi --intro-crop) -----
    pre = a.intro_crop or ("" if a.keep_logo else detect_bars(a.intro, a.intro_start, seg))
    crop = f"crop={pre}," if pre else ""
    # ----- khung intro: cat ve ti le khung, canh theo nhan vat -----
    if pre:
        sw, sh = map(int, pre.split(":")[:2])
    else:
        sw, sh = probe_video(a.intro)
    fill = a.intro_fit == "auto" and 0.5 <= sw / sh <= 0.62     # clip quay doc: cho lap day man hinh
    subj = subject_box(a.intro, a.intro_start, seg, pre)
    if a.intro_focus >= 0:
        subj = dict(subj or {"eye": sh * 0.35, "head_top": 0.0, "face_h": 0.0}, cx=a.intro_focus * sw)
    fx = subj["cx"] / sw if subj else 0.5
    # intro doc lap day: phu de goc qua thap (bi ten trang / mo ta che) -> nhich hinh len
    shift, sub_top = 0, None
    if fill:
        kf = max(W / sw, H / sh)
        to_out = lambda y: y * kf - (sh * kf - H) / 2            # noqa: E731  toa do goc -> khung ra
        band = subtitle_band(a.intro, a.intro_start, seg, pre)
        if band:
            s_top, s_bot = to_out(band[0] * sh), to_out(band[1] * sh)
            if s_bot > SUB_LIMIT:      # chua them cho mo ta 2-3 dong
                room = to_out(subj["head_top"]) - 20 if subj else SHIFT_MAX
                shift = int(min(SHIFT_MAX, s_bot - (SUB_LIMIT - 20), max(0, room))) // 2 * 2
                if shift < 16:
                    shift = 0
            sub_top = s_top - shift
    # ----- logo: tranh bang cach dich/phong khung, khong duoc thi xoa (delogo) -----
    if a.keep_logo:
        logos = []
    else:
        w0 = max(0.0, a.intro_start - 45)
        wd = min(clip_len, a.intro_start + seg + 45) - w0   # clip dai: chi doi chieu vung xung quanh
        whole = detect_logos(a.intro, w0, wd, pre) if seg < wd * 0.7 else ()
        logos = detect_logos(a.intro, a.intro_start, seg, pre, confirmed=whole)
    if a.intro_fit != "crop":
        # khong cat: giu tron khung goc -> xoa moi logo (tru goc bo tron, giu nhu khung the)
        def corner_box(b):
            return (b[0] <= 2 or b[0] + b[2] >= sw - 2) and (b[1] <= 2 or b[1] + b[3] >= sh - 2) \
                and b[2] * b[3] < 0.01 * sw * sh
        rm_boxes = [b for b in logos if not corner_box(b)]
        cleaned = inpaint_logos(a.intro, a.intro_start, seg, pre, rm_boxes) if rm_boxes else None
        delogos = [] if cleaned else [
            f"delogo=x={b[0] + DELOGO_PAD}:y={b[1] + DELOGO_PAD}:w={max(2, b[2])}:h={max(2, b[3])}"
            for b in rm_boxes]
        frame_crop = "nguyen khung"
        logo_note = (f"xoa {len(rm_boxes)} logo ({'inpaint' if cleaned else 'delogo'})"
                     if rm_boxes else "")
        # vung dat video: duoi caption den gan day (chua giao dien app)
        ah = FIT_BOTTOM - area_top
        sc = min(W / sw, ah / sh)
        fw, fh = int(sw * sc) // 2 * 2, int(sh * sc) // 2 * 2
        # dat sat ngay duoi hook: mat roi vao vung nhin dau tien, phu de goc vao vung phu de,
        # phan trong con lai o duoi (bi ten trang / mo ta che) thay vi o giua
        fy = area_top
        if fill:
            frame_crop, fw, fh, fy = "lap day man hinh", W, H, 0
    else:
        frame_crop, delogos, logo_note = place_window(sw, sh, W, box_h, subj, logos, box_h)
        fy = area_top
        cleaned = None
    if cleaned:   # file tam da cat vien + xoa logo, bat dau tu 0
        vtrim, crop = f"trim=0:{seg:.3f}", ""
    else:
        vtrim = f"trim=0:{seg:.3f}"
        crop += delogo_chain(delogos)
    # ----- canh san pham: doc -> lap day 9:16; ngang/vuong -> nen mo + video nguyen khung -----
    pw, ph = probe_video(a.product)
    if pw / ph <= 0.75:
        p_fit = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    else:
        p_fit = (f"split[pbg][pfg];[pbg]scale={W}:{H}:force_original_aspect_ratio=increase,"
                 f"crop={W}:{H},gblur=sigma=40,eq=brightness=-0.12[pbg2];"
                 f"[pfg]scale={W}:-2[pfg2];[pbg2][pfg2]overlay=(W-w)/2:(H-h)/2")
    out_fx = out_fx.format(s=intro_len) + "," if out_fx else ""
    in_fx = in_fx.format(d=T, W=W, H=H) + "," if in_fx else ""

    # ----- chon look (ngau nhien theo ten file, co the ep bang tham so) -----
    rng = random.Random(f"{a.seed if a.seed is not None else a.out}#look")

    def pick(val, options):
        return rng.choice(list(options)) if val == "random" else val
    look = {
        "intro_grade": pick(a.intro_grade, usable("intro_grade", INTRO_GRADES)),
        "intro_motion": pick(a.intro_motion, INTRO_MOTION_WEIGHTS),
        "intro_overlay": pick(a.intro_overlay, usable("intro_overlay", INTRO_OVERLAYS)),
        "product_grade": pick(a.product_grade, PRODUCT_GRADES),
        "product_motion": pick(a.product_motion, PRODUCT_MOTIONS),
        "product_overlay": pick(a.product_overlay, PRODUCT_OVERLAYS),
        "caption_anim": pick(a.caption_anim, CAPTION_ANIMS),
    }
    alpha, dy = CAPTION_ANIMS[look["caption_anim"]]
    # "full" = khong cat mat chut nao, ke ca do chuyen dong
    i_motion = "null" if a.intro_fit == "full" else intro_motion(look["intro_motion"], zoom_len)
    p_motion = PRODUCT_MOTIONS[look["product_motion"]].format(W=W, H=H, P=prod_len)

    # caption la anh PNG (input cuoi), hien bang overlay; pad 24px cua anh tru vao khoang cach
    cap_fade = "" if alpha == "1" else ",fade=t=in:st=0:d=0.5:alpha=1"
    cap_y = f"{fy}-{CAP_GAP}-h+24"
    if fill and cap_png:    # chu nam de len hinh: tren dau nhan vat neu du cho, khong thi duoi cam
        k = max(W / sw, H / sh)
        head = subj["head_top"] * k - (sh * k - H) / 2 - shift if subj else H
        if head >= SAFE_TOP + cap_h - 48:
            cap_y = str(SAFE_TOP - 24)
        else:       # o thap ngang cot nut bam cua app -> xep chu hep lai
            cap_text, cap_size = caption_layout(a.caption.replace("\\n", "\n"), CAP_LOW_W)
            cap_h = render_caption(cap_text, cap_size, cap_png)[1]
            y_low = FILL_CAP_LOW
            if sub_top is not None and y_low + cap_h - 24 > sub_top - 10:   # dung phu de goc
                s_bot = sub_top + (band[1] - band[0]) * sh * kf
                if sub_top - 10 - cap_h + 24 >= 900:
                    y_low = int(sub_top - 10 - cap_h + 24)                 # ngay tren phu de
                elif s_bot + 10 + cap_h - 24 <= UI_BOTTOM:
                    y_low = int(s_bot + 10 - 24)                           # ngay duoi phu de
            cap_y = str(y_low)
        shade_caption(cap_png)
    caption = (f"null[cv];[CAPIN]format=rgba{cap_fade}[cap];"
               f"[cv][cap]overlay=x=(W-w)/2:y='{cap_y}+{dy}':eval=frame:eof_action=pass") if cap_png else "null"
    if fill:
        intro_v = (
            # ---------- INTRO (clip doc): lap day man hinh ----------
            f"[0:v]{vtrim},setpts=PTS-STARTPTS,fps={FPS},{crop}"
            f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={W}:{H}:'min(max({fx:.4f}*iw-ow/2,0),iw-ow)':(ih-oh)/2,"
            # nhich len `shift` px; dai trong o day (ten trang / mo ta che) lap bang hinh mo
            + (f"split[sa][sb];[sb]gblur=sigma=30,eq=brightness=-0.1[sbg];"
               f"[sa]crop={W}:{H - shift}:0:{shift}[sfg];[sbg][sfg]overlay=0:0," if shift else "")
            + f"{i_motion},{INTRO_GRADES[look['intro_grade']]},setsar=1[i0];"
            + overlay_chain("i0", "i1", look["intro_overlay"], W, H, zoom_len, "io")
            + "[i1]format=yuv420p," + caption + ","
            f"{out_fx}format=yuv420p,setsar=1[iv];"
        )
    elif a.intro_fit != "crop":
        intro_v = (
            # ---------- INTRO (khong cat): nen mo + video nguyen khung ----------
            f"[0:v]{vtrim},setpts=PTS-STARTPTS,fps={FPS},{crop}"
            f"{INTRO_GRADES[look['intro_grade']]},setsar=1,split[ib][if];"
            f"[ib]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"gblur=sigma=36,eq=brightness=-0.13:saturation=0.85,vignette=PI/6[ib2];"
            f"[if]scale={fw}:{fh},{i_motion},setsar=1[i0];"
            + overlay_chain("i0", "i1", look["intro_overlay"], fw, fh, zoom_len, "io")
            + f"[ib2][i1]overlay=(W-w)/2:{fy},format=yuv420p,"
            # caption tren nen mo: them bong cho de doc
            + caption + ","
            f"{out_fx}format=yuv420p,setsar=1[iv];"
        )
    else:
        intro_v = (
            # ---------- INTRO (cat khung) ----------
            f"[0:v]{vtrim},setpts=PTS-STARTPTS,fps={FPS},{crop}"
            f"{frame_crop},scale={W}:{box_h},"
            f"{i_motion},{INTRO_GRADES[look['intro_grade']]},vignette=PI/7,setsar=1[i0];"
            + overlay_chain("i0", "i1", look["intro_overlay"], W, box_h, zoom_len, "io")
            + f"[i1]format=yuv420p,pad={W}:{H}:0:{fy}:black,"
            + caption + ","
            f"{out_fx}format=yuv420p,setsar=1[iv];"
        )
    fx_chain, fx_png = product_fx("p0", "p1", look["product_overlay"], prod_len)
    fc = (
        intro_v +
        # ---------- SAN PHAM ----------
        f"[1:v]trim=start={a.product_start}:duration={prod_len},setpts=PTS-STARTPTS,fps={FPS},"
        f"{p_fit},"
        f"{p_motion},{PRODUCT_GRADES[look['product_grade']]},unsharp=5:5:0.5,vignette=PI/9,"
        f"{in_fx}setsar=1[p0];"
        + fx_chain
        + f"[p1]format=yuv420p,setsar=1[pv];"
        + "[XFADE];"
    )
    seek = ["-ss", f"{a.intro_start:.3f}"] if a.intro_start > 0 else []
    inputs = (["-i", cleaned] if cleaned else [*seek, "-i", a.intro]) + ["-i", a.product]
    if a.music:
        # doan nhac da cat san dung nhip; khong nghe duoc bai thi dung tu dau bai, lap lai neu ngan
        inputs += ["-i", music["file"]] if music else ["-stream_loop", "-1", "-i", a.music]
    ai = 0
    if cleaned:   # file tam chi co hinh -> lay tieng tu clip goc
        ai = inputs.count("-i")
        inputs += [*seek, "-i", a.intro]
    if cap_png:
        fc = fc.replace("[CAPIN]", f"[{inputs.count('-i')}:v]")
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{zoom_len:.3f}", "-i", cap_png]
    if fx_png:
        fc = fc.replace("[FXIN]", f"[{inputs.count('-i')}:v]")
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{prod_len:.3f}", "-i", fx_png]
    af = ""
    if voice:
        # ---------- AUDIO: co giong ----------
        # giong: giu tron den het cau, ngan them VOICE_TAIL roi fade out;
        # nhac (cua ban, hoac tieng goc canh san pham) vao sau khi het cau
        fade = MUSIC_FADE
        # giong va nhac dua ve cung do to truoc khi tron, neu khong phan nay lan at phan kia
        g_voice = level_gain(a.intro, a.intro_start, max(0.5, s_end - a.intro_start))
        g_music = (level_gain(music["file"], 0, prod_len) if music else
                   level_gain(a.music, max(0, a.music_start), prod_len) if a.music else
                   level_gain(a.product, a.product_start, prod_len) if has_audio(a.product) else 0.0)
        if music:       # nhac dan vao trong luc chuyen canh, cao trao dung luc san pham hien ra
            src, fade = f"[2:a]atrim=0:{prod_len:.3f},", music["fade"]
        elif a.music:
            src = f"[2:a]atrim=start={max(0, a.music_start)}:duration={prod_len},"
        else:
            src = f"{prod_a}atrim=start={a.product_start}:duration={prod_len},"
        af += (
            f"[{ai}:a]atrim=0:{a_end - a.intro_start:.3f},asetpts=PTS-STARTPTS,volume={g_voice:.2f}dB,afade=t=in:d=0.06,"
            f"afade=t=out:st={s_end - a.intro_start:.3f}:d={max(0.05, a_end - s_end):.3f}[ia];"
            f"{src}asetpts=PTS-STARTPTS,volume={g_music:.2f}dB,volume={a.music_volume},"
            f"afade=t=in:curve=qsin:st={music_in:.3f}:d={fade:.3f},"
            f"afade=t=out:st={max(0, prod_len - 1.2):.3f}:d=1.2,"
            f"adelay={int(intro_len * 1000)}:all=1[pa];"
            f"[ia][pa]amix=inputs=2:duration=longest:normalize=0[a]"
        )
    elif a.music:
        # ---------- AUDIO: khong giong + co nhac -> tat tieng intro, nhac chay tu dau ----------
        af += (
            f"[2:a]atrim=start={0 if music else max(0, a.music_start)}:duration={total:.3f},asetpts=PTS-STARTPTS,"
            f"volume={a.music_volume},afade=t=in:d={music['fade'] if music else 0.4},"
            f"afade=t=out:st={max(0, total - 1.2):.3f}:d=1.2[a]"
        )
    else:
        # ---------- AUDIO: khong giong + khong co nhac -> intro im, tieng goc san pham vao sau ----------
        print("CANH BAO: intro khong co giong va chua co nhac (--music) -> phan intro se im lang")
        af += (
            f"{prod_a}atrim=start={a.product_start}:duration={prod_len},asetpts=PTS-STARTPTS,"
            f"volume={a.music_volume},afade=t=in:d=0.6,"
            f"afade=t=out:st={max(0, prod_len - 1.2):.3f}:d=1.2,"
            f"adelay={int(intro_len * 1000)}:all=1,apad[a]"
        )
    cpu_x = f"[iv][pv]xfade=transition={xf}:duration={T}:offset={intro_len:.3f}[v]"

    def cmd(dev):
        g = fc.replace("[XFADE];", gpu_xfade(name, T, intro_len) if dev else cpu_x)
        hw = ["-init_hw_device", f"opencl=ocl:{dev}", "-filter_hw_device", "ocl"] if dev else []
        return ["ffmpeg", "-v", "error", "-y", *hw, *inputs,
           "-i", mix, "-filter_complex", g,
           "-map", "[v]", "-map", f"{inputs.count('-i')}:a", "-t", f"{total:.3f}",
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-maxrate", "16M", "-bufsize", "32M", "-pix_fmt", "yuv420p",
           "-profile:v", "high", "-r", str(FPS), "-ar", "48000",
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", a.out]
    # tieng lam rieng truoc: do duoc do to that cua ban tron roi moi chinh, thay vi doan trong luc chay
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f1, \
            tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f2:
        raw, mix = f1.name, f2.name
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", af, "-map", "[a]",
                            "-t", f"{total:.3f}", "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le", raw],
                           stderr=subprocess.PIPE, text=True, errors="replace")
        if r.returncode == 0:
            master(raw, mix)
            r = subprocess.run(cmd(gpu), stderr=subprocess.PIPE, text=True, errors="replace")
            if r.returncode != 0 and gpu:       # card do hoa truc trac giua chung -> lam lai bang kieu thay the
                print(f"card do hoa loi -> lam lai bang kieu thay the '{xf}'")
                r = subprocess.run(cmd(""), stderr=subprocess.PIPE, text=True, errors="replace")
    finally:
        for tmp in (cap_png, fx_png, cleaned, music and music["file"], raw, mix):
            if tmp and os.path.exists(tmp):
                os.unlink(tmp)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg loi:\n" + r.stderr[-1500:])
    if pre and not a.intro_crop:
        print(f"vien den: da cat ({pre})")
    if logo_note:
        print(f"logo: {logo_note}")
    print(f"khung: intro {frame_crop}{f', nhich len {shift}px cho phu de goc' if shift else ''} "
          f"(nhan vat x={fx:.2f}), {f'caption co {cap_size}' if cap_png else 'khong gan caption'}, "
          f"san pham {'lap day 9:16' if pw / ph <= 0.75 else 'nen mo'}")
    print("look: " + ", ".join(f"{k}={v}" for k, v in look.items()))
    if music:
        print(music["note"])
    music_at = (intro_len + music_in) if voice else (0.0 if a.music else intro_len)
    print(f"{a.out}: giong intro={'co' if voice else 'khong (tat tieng)'}, chuyen canh={name}, "
          f"chuyen canh luc={intro_len:.2f}s, nhac vao luc={music_at:.2f}s, tong={total:.2f}s")


def make_parser():
    p = argparse.ArgumentParser()
    p.add_argument("--intro")
    p.add_argument("--intro-start", type=float, default=0)
    p.add_argument("--intro-end", type=float, default=0,
                   help="diem cat mong muon; script tu chinh ve cho het cau gan nhat")
    p.add_argument("--clean-end", type=float, default=0,
                   help="sau moc nay hinh intro khong dung duoc (vd. clip co hieu ung o cuoi)")
    p.add_argument("--speech-end", type=float, default=0, help="moc nhan vat noi xong (doan da chon san)")
    p.add_argument("--next-word", type=float, default=0, help="moc cau tiep theo bat dau")
    p.add_argument("--no-whisper", action="store_true", help="cat dung --intro-end, khong do giong")
    p.add_argument("--intro-audio", default="auto", choices=["auto", "voice", "mute"],
                   help="auto: tu nghe co giong nhan vat khong; voice: giu giong; "
                        "mute: tat tieng intro, nhac chay tu dau")
    p.add_argument("--intro-crop", default="", help="crop w:h:x:y neu clip goc co vien/chu")
    p.add_argument("--intro-box-h", type=int, default=BOX_H)
    p.add_argument("--intro-fit", default="auto", choices=["auto", "crop", "full"],
                   help="auto: clip doc lap day man hinh, clip ngang/vuong giu nguyen khung; "
                        "crop: cat khung theo nhan vat; full: luon giu nguyen khung goc + nen mo")
    p.add_argument("--keep-logo", action="store_true",
                   help="tat tu dong cat vien den / tranh-xoa logo o intro")
    p.add_argument("--intro-focus", type=float, default=-1,
                   help="vi tri ngang nhan vat 0-1 (0=trai, 1=phai); mac dinh tu do")
    p.add_argument("--product")
    p.add_argument("--product-start", type=float, default=0)
    p.add_argument("--product-len", type=float, default=0, help="0 = het clip")
    p.add_argument("--music", default="", help="file nhac cho phan san pham (bo trong = tieng goc)")
    p.add_argument("--music-start", type=float, default=-1,
                   help="nhac bat dau tu giay thu may cua bai (bo trong = tu tim doan noi bat)")
    p.add_argument("--music-spot", type=float, default=-1,
                   help="moc cao trao da chon san (batch_videos dung)")
    p.add_argument("--music-volume", type=float, default=1.0)
    p.add_argument("--caption", default="")
    p.add_argument("--transition", default="random", help="ten kieu, 'random' hoac 'list'")
    p.add_argument("--highlight", action="store_true",
                   help="tu cat doan hay nhat tu intro (tu bat khi intro dai hon --hl-max + 5s)")
    p.add_argument("--hl-min", type=float, default=8.0, help="highlight ngan nhat (giay)")
    p.add_argument("--hl-max", type=float, default=18.0, help="highlight dai nhat (giay)")
    p.add_argument("--hl-rank", type=int, default=1, help="lay doan xep hang thu may (1 = hay nhat)")
    p.add_argument("--list-highlights", action="store_true",
                   help="chi in top 5 doan highlight cua --intro, khong render")
    p.add_argument("--seed", type=int)
    p.add_argument("--out", help="file video xuat")
    for k in ("intro-grade", "intro-motion", "intro-overlay", "product-grade",
              "product-motion", "product-overlay", "caption-anim"):
        p.add_argument(f"--{k}", default="random")
    return p


def main(argv=None):
    args = make_parser().parse_args(argv)
    if args.transition == "list":
        print("\n".join(TRANSITIONS))
    elif args.list_highlights:
        for k, h in enumerate(find_highlights(args.intro, args.hl_min, args.hl_max), 1):
            print(f"#{k}  {h['start']:7.2f} -> {h['speech_end']:7.2f}s  "
                  f"({h['dur']:.1f}s, diem {h['score']})\n     \"{h['text']}\"")
    else:
        build(args)


if __name__ == "__main__":
    main()
