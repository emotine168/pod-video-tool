"""Lam hang loat video tu 1 thu muc du an.

Cau truc thu muc du an:
  1_intro/        clip nguoi noi tieng; clip dai (> 23s) duoc tu cat thanh nhieu doan intro
  2_san_pham/     clip quay san pham: lich, ao, coc... (du an cu: 2_lat_lich van dung duoc)
  3_nhac/         nhac cho phan san pham (tuy chon, xoay vong)
  captions.txt    (chi dung khi bat --hook) moi dong 1 caption, xuong dong viet \n (xoay vong)
  4_video_xuat/   video xuat ra (tu tao)
  captions_rieng.json   caption rieng cho tung doan intro (app tu tao), {ma doan: caption}
  nhac_giay.json        giay bat dau nhac tu dat cho tung video (app tu tao), {ma video: {music, start}}
  giong_rieng.json      tieng intro tu dat cho tung doan (app tu tao), {ma doan: true giu giong / false tat tieng}
  nhac_rieng.json       nhac chon rieng cho tung video (app tu tao), {ma video: ten bai, "" = khong nhac}

Cach ghep:
  cross (mac dinh): moi clip san pham ghep voi TAT CA intro -> so doan intro x so clip san pham
  pair            : intro 1 + san pham 1, intro 2 + san pham 2... -> so video = so intro

Moi video co 1 bo hieu ung rieng. Bo da dung luu trong 4_video_xuat/.hieu_ung.json.

Vi du:
  python batch_videos.py "D:/VideoSanPham/DuAn1" --dry-run      # xem ke hoach, khong render
  python batch_videos.py "D:/VideoSanPham/DuAn1"                # render cac video chua co
  python batch_videos.py "D:/VideoSanPham/DuAn1" --only 3       # chi render video so 3
"""
import argparse, glob, hashlib, json, os, random, re, subprocess, sys, traceback

import build_video as bv
import music_pick

VIDEO_EXT = (".mp4", ".mov", ".m4v", ".mkv", ".webm")
AUDIO_EXT = (".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac")
OUT_DIR = "4_video_xuat"
PRODUCT_DIRS = ("2_san_pham", "2_lat_lich")      # ten moi, ten cu
PART = ".dang_lam.mp4"      # ten tam khi dang render -> video do dang khong bi tinh la da xong

# thanh phan hieu ung cua 1 video + do de nhan ra bang mat (de chon cac bo khac nhau ro)
LOOK = {
    "transition": (list(bv.TRANSITIONS), 3.0),
    "product_grade": (list(bv.PRODUCT_GRADES), 0.7),
    "product_overlay": (list(bv.PRODUCT_OVERLAYS), 3.0),
    "product_motion": (list(bv.PRODUCT_MOTIONS), 2.0),
    "intro_grade": (bv.usable("intro_grade", bv.INTRO_GRADES), 2.0),
    "intro_overlay": (bv.usable("intro_overlay", bv.INTRO_OVERLAYS), 1.5),
    "intro_motion": (list(bv.INTRO_MOTIONS), 0.5),
    "caption_anim": (list(bv.CAPTION_ANIMS), 0.5),
}
FLIP_KEYS = ("transition", "product_grade", "product_overlay", "product_motion")


def files(folder, exts):
    if not os.path.isdir(folder):
        return []
    return sorted(os.path.join(folder, f) for f in os.listdir(folder)
                  if f.lower().endswith(exts) and not f.startswith("."))


def short(path):
    """Ten ngan on dinh cua 1 clip (khong phu thuoc cac clip khac trong thu muc)."""
    base = os.path.basename(path)
    stem, ext = os.path.splitext(base)
    if len(stem) <= 50 and ext == ".mp4":
        return stem
    return stem[:42].rstrip() + "_" + hashlib.md5(base.encode("utf-8")).hexdigest()[:6]


def record_path(project):
    return os.path.join(project, OUT_DIR, ".hieu_ung.json")


def load_records(project):
    try:
        return json.load(open(record_path(project), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_record(project, job):
    rec = load_records(project)
    rec[os.path.basename(job["out"])] = {k: job[k] for k in ("look", "caption")} | {
        "intro": os.path.basename(job["intro"]), "product": os.path.basename(job["product"]),
        "music": os.path.basename(job["music"]), "own_music": job["own_music"],
        "music_at": job["at"], "own_at": job["own_at"],
        "voice": job["seg"]["voice"], "own_voice": job["own_voice"]}
    tmp = record_path(project) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    os.replace(tmp, record_path(project))


def flip_key(look):
    return tuple(look[k] for k in FLIP_KEYS)


def valid_look(look):
    return isinstance(look, dict) and all(look.get(k) in v or look.get(k) in bv.RETIRED.get(k, ())
                                          for k, (v, _) in LOOK.items())


def fresh_look(look, name):
    """Lam lai video cu: thay cac mau / lop phu da bo bang cai con dung, phan con lai giu nguyen."""
    rng = random.Random(name)
    return {k: rng.choice(LOOK[k][0]) if v in bv.RETIRED.get(k, ()) else v for k, v in look.items()}


def pick_look(name, intro, product, used):
    """Chon bo hieu ung khac cac bo da dung nhat. used: [(intro, product, look)].
    Uu tien khac voi video dung chung clip san pham / chung intro."""
    rng = random.Random(name)
    taken = {flip_key(l) for _, _, l in used}
    near = [u for u in used if u[0] == intro or u[1] == product][-40:] + used[-15:]
    best = None
    for _ in range(60):
        look = {k: rng.choice(v) for k, (v, _) in LOOK.items()}
        cost = 1e6 if flip_key(look) in taken else 0.0
        for i, p, l in near:
            same = sum(w for k, (_, w) in LOOK.items() if l[k] == look[k])
            cost += same * same * ((3 if p == product else 1) + (1 if i == intro else 0))
        if best is None or cost < best[0]:
            best = (cost, look)
    return best[1]


_OK = {}


def is_ok(path):
    """Video xuat co mo duoc khong (file do dang do tat may / tat app -> False)."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    key = (path, st.st_size, st.st_mtime)
    if key not in _OK:
        o = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:format=duration",
                            "-of", "csv=p=0", path], capture_output=True, text=True).stdout
        _OK[key] = "video" in o and "audio" in o
    return _OK[key]


SENSITIVE = {
    "từ tục": r"fuck\w*|motherfuck\w*|shit\w*|bullshit|bitch\w*|asshole\w*|dick|cock|pussy|bastard\w*|goddamn",
    "tình dục": r"sex|sexual\w*|naked|nude|porn\w*|horny|orgasm\w*",
    "chết chóc, bạo lực": r"kill\w*|murder\w*|dead|died|dies|dying|death|suicid\w*|corpse\w*|funeral|"
                          r"shot|shoot\w*|gun|guns|rape\w*|blood\w*|bod(?:y|ies) (?:in|of|on)|burning a house|heart attack",
    "ma tuý": r"cocaine|heroin|meth|drugs?",
}


def sensitive(text):
    """Cac loai noi dung nhay cam co trong loi thoai (do theo tu khoa, co the sot/bao nham)."""
    out = []
    for k, rx in SENSITIVE.items():
        hit = re.search(rf"\b(?:{rx})\b", text, re.I)
        if hit:
            out.append(f"{k} (“{hit[0]}”)")
    return out


DULL = set("omg oh my god wow i we you need want love like this that it these so much very cute cool nice amazing "
           "beautiful perfect best awesome must have get yours now check out look at the a an is just here buy "
           "new great good really".split())


def hook_tips(text):
    """Nhac khi hook co loi co ban (dai, chao hoi, chung chung). Chi la goi y, khong doan duoc video nao se nhieu nguoi xem."""
    flat = text.replace("\\n", " ")
    ws = re.findall(r"[^\W_]+(?:['’][^\W_]+)*", flat.lower())
    out = []
    if not ws:
        return out
    if len(ws) > 14:
        out.append(f"dài {len(ws)} từ, khó đọc kịp trong 3 giây đầu (nên dưới 12 từ)")
    if re.match(r"\s*(hey|hi|hello|what'?s up|welcome|good morning)\b", flat, re.I):
        out.append("mở đầu bằng lời chào, nên vào thẳng ý chính")
    if re.search(r"stop scrolling|don'?t scroll|in (this|today'?s) (video|reel)|wait (for|till|until) (the|it)", flat, re.I):
        out.append("câu đã quá quen hoặc chỉ xin người ta xem tiếp, nên nói luôn điều hấp dẫn")
    if all(w in DULL for w in ws):
        out.append("chung chung, sản phẩm nào cũng dùng được; nên nhắc tới nhân vật, người xem hoặc một chi tiết cụ thể")
    return out


def legacy_outputs(out_dir, intros, flips, records):
    """Video lam bang ban cu (ten '01_<intro>.mp4', ghep theo cap) -> {(intro, san pham): file}."""
    found = {}
    by_stem = {os.path.splitext(os.path.basename(p))[0][:40]: p for p in intros}
    for f in sorted(os.listdir(out_dir)) if os.path.isdir(out_dir) else []:
        m = re.match(r"^(\d{2,})_(.+)\.mp4$", f)
        if m and int(m[1]) > 0 and m[2] in by_stem:
            # da ghi lai clip san pham cua video nay thi dung ban ghi (thu muc san pham co the da doi)
            known = records.get(f, {}).get("product")
            flip = flips[(int(m[1]) - 1) % len(flips)]
            if known:
                flip = next((x for x in flips if os.path.basename(x) == known), None)
            if flip:
                found.setdefault((by_stem[m[2]], flip), os.path.join(out_dir, f))
    return found


def caption_file(project):
    return os.path.join(project, "captions_rieng.json")


def own_captions(project):
    try:
        return json.load(open(caption_file(project), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def set_own_caption(project, seg_ids, caption):
    d = own_captions(project)
    for k in seg_ids:
        if caption:
            d[k] = caption
        else:
            d.pop(k, None)
    with open(caption_file(project), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


def music_files(project):
    return files(os.path.join(project, "3_nhac"), AUDIO_EXT + VIDEO_EXT)


def own_music(project):
    """Nhac chon rieng: {ma video: ten bai}; "" = khong dung nhac; khong co trong bang = tu dong."""
    try:
        return json.load(open(os.path.join(project, "nhac_rieng.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def set_own_music(project, keys, name):
    """name: ten file trong 3_nhac, "" = khong dung nhac, None = quay ve tu dong."""
    d, at = own_music(project), own_start(project)
    for k in keys:
        if name is None:
            d.pop(k, None)
        else:
            d[k] = name
        if k in at and (name is None or at[k]["music"] != name):
            del at[k]           # doi bai -> so giay cua bai cu khong con dung
            write_json(os.path.join(project, "nhac_giay.json"), at)
    write_json(os.path.join(project, "nhac_rieng.json"), d)


def own_voice(project):
    """Tieng intro tu dat: {ma doan intro: true = giu giong nhan vat, false = tat tieng}; khong co = tool tu nghe."""
    try:
        d = json.load(open(os.path.join(project, "giong_rieng.json"), encoding="utf-8"))
        return {k: v for k, v in d.items() if isinstance(v, bool)}
    except (OSError, ValueError, AttributeError):
        return {}


def set_own_voice(project, seg_ids, keep):
    """keep: True / False / None (tool tu nghe)."""
    d = own_voice(project)
    for k in seg_ids:
        if keep is None:
            d.pop(k, None)
        else:
            d[k] = keep
    write_json(os.path.join(project, "giong_rieng.json"), d)


def write_json(f, d):
    with open(f + ".tmp", "w", encoding="utf-8") as h:
        json.dump(d, h, ensure_ascii=False, indent=1)
    os.replace(f + ".tmp", f)


def own_start(project):
    """Giay bat dau nhac tu dat: {ma video: {"music", "start", "pin"}}."""
    try:
        d = json.load(open(os.path.join(project, "nhac_giay.json"), encoding="utf-8"))
        return {k: v for k, v in d.items() if isinstance(v, dict) and "music" in v and "start" in v}
    except (OSError, ValueError, AttributeError):
        return {}


def set_own_start(project, jobs, start):
    """start: giay (giu luon bai dang dung cho video do), None = de tool tu tim doan noi bat."""
    at, songs = own_start(project), own_music(project)
    for j in jobs:
        k = j["key"]
        if start is None:
            if at.pop(k, {}).get("pin"):
                songs.pop(k, None)
        else:
            pin = at[k].get("pin", False) if k in at else k not in songs
            at[k] = {"music": os.path.basename(j["music"]), "start": start, "pin": pin}
            songs[k] = at[k]["music"]       # them bai moi cung khong lam video nay doi nhac
    write_json(os.path.join(project, "nhac_giay.json"), at)
    write_json(os.path.join(project, "nhac_rieng.json"), songs)


_LEN = {}


def clip_len(path):
    k = (path, os.path.getmtime(path))
    if k not in _LEN:
        try:
            _LEN[k] = bv.probe_duration(path)
        except (ValueError, OSError):
            _LEN[k] = 15.0
    return _LEN[k]


def music_spot(song, seg, product, turn):
    """Moc noi bat cho 1 video. turn: video thu may dung bai nay -> chia deu cac doan hay."""
    prod = clip_len(product)
    ahead = 0.5 if seg["voice"] else seg["end"] - seg["start"] + 0.8      # khong giong: nhac chay tu dau intro
    got = music_pick.spots(song, prod, ahead)
    return got[turn % len(got)]["t"] if got else -1


def product_clips(project):
    """Clip san pham trong 2_san_pham va 2_lat_lich (du an cu); trung ten thi lay ban o thu muc moi."""
    by = {}
    for d in PRODUCT_DIRS:
        for p in files(os.path.join(project, d), VIDEO_EXT):
            by.setdefault(os.path.basename(p).lower(), p)
    return [by[k] for k in sorted(by)]


def intro_clips(project):
    return files(os.path.join(project, "1_intro"), VIDEO_EXT)


def person_of(project, intros):
    """Khuon mat nhan vat chinh cua du an, luu lai de cac doan da cat khong doi khi them clip."""
    f = os.path.join(project, OUT_DIR, ".nhan_vat.json")
    try:
        known = json.load(open(f, encoding="utf-8"))
    except (OSError, ValueError):
        known = None
    ref = bv.main_person(intros, known)
    if ref != known and os.path.isdir(os.path.dirname(f)):
        with open(f, "w", encoding="utf-8") as h:
            json.dump(ref, h)
    return ref


def pieces(intro, max_segs, ref=None, made=(), voices=None):
    """Cac doan intro cua 1 clip, gan ma on dinh (ten clip + moc bat dau)."""
    # `made`: ten cac video da xuat. Clip da co video cat theo ban truoc -> giu nguyen cach cat cu,
    # neu khong danh sach se doi va video da lam bi lac mat
    for segs in bv.segments(intro, ref, earlier=True) if made else []:
        ids = [f"{short(intro)}_{int(g['start']) // 60:02d}m{int(g['start']) % 60:02d}s__" for g in segs if not g["whole"]]
        if any(f.startswith(i) for i in ids for f in made):
            break
    else:
        segs = bv.segments(intro, ref)
    if len(segs) > max_segs:
        segs = sorted(sorted(segs, key=lambda x: -x["score"])[:max_segs], key=lambda x: x["start"])
    out = []
    for g in segs:
        t = int(g["start"])
        sid = short(intro) + ("" if g["whole"] else f"_{t // 60:02d}m{t % 60:02d}s")
        if sid in (voices or {}):
            g = bv.set_voice(g, intro, voices[sid], ref)
        doubt = "" if sid in (voices or {}) else bv.voice_doubt(intro, g)
        out.append(dict(g, id=sid, intro=intro, warn=sensitive(g["text"]), doubt=doubt))
    return out


def plan(project, mode="cross", max_segs=10, skip=(), hook=False):
    """Tra ve (jobs, thieu, canh_bao). hook=False: khong gan chu hook len video. Clip intro chua phan tich se duoc phan tich ngay (cham)."""
    intros = [p for p in intro_clips(project) if p not in skip]
    flips = product_clips(project)
    musics = music_files(project)
    deaf = [m for m in musics if not music_pick.analyze(m)["ok"]]
    musics = [m for m in musics if m not in deaf]
    by_name, chosen, lost = {os.path.basename(m): m for m in musics}, own_music(project), set()
    caps, own = (read_captions(project), own_captions(project)) if hook else ([""], {})
    out_dir = os.path.join(project, OUT_DIR)
    missing = [n for n, v in (("1_intro", intros), ("2_san_pham", flips), ("captions.txt", caps)) if not v]
    warn = [] if musics else ["3_nhac trống: phần sản phẩm dùng tiếng gốc; intro không có giọng sẽ bị im."]
    if deaf:
        warn.append("Không nghe được bài: " + ", ".join(map(os.path.basename, deaf)) + " (không dùng).")
    if missing:
        return [], missing, warn
    for p in intros:
        if not bv.analyzed(p):
            bv.analyze(p)
    ref = person_of(project, intros)
    made = [f for f in os.listdir(out_dir) if f.endswith(".mp4")] if os.path.isdir(out_dir) else []
    voices = own_voice(project)
    parts = [g for p in intros for g in pieces(p, max_segs, ref, made, voices)]
    rounds = len(flips) if mode == "cross" else 1
    # xen ke: moi vong di het cac doan intro, moi doan gap 1 clip san pham khac
    pairs = [(i, (i + k) % len(flips)) for k in range(rounds) for i in range(len(parts))]
    records, starts, turns = load_records(project), own_start(project), {}
    legacy = {k: p for k, p in legacy_outputs(out_dir, intros, flips, records).items() if is_ok(p)}
    jobs = []
    for n, (i, k) in enumerate(pairs):
        g, flip = parts[i], flips[k]

        def name(x):
            return os.path.join(out_dir, f"{g['id']}__{short(x)}.mp4")
        # video ban cu chi tinh la da co neu no dung cung doan intro nay
        old = {x: p for (a, x), p in legacy.items() if a == g["intro"]} if g["old"] else {}
        out, done = name(flip), is_ok(name(flip))
        if not done and flip in old:
            out, done = old[flip], True
        if not done and mode == "pair":     # doan nay da co video voi mot clip san pham khac
            for x in flips:
                p = name(x) if is_ok(name(x)) else old.get(x)
                if p:
                    out, done, flip = p, True, x
                    break
        key = f"{g['id']}__{short(flip)}"
        song, mine = musics[n % len(musics)] if musics else "", False
        if key in chosen:
            if chosen[key] and chosen[key] not in by_name:
                lost.add(chosen[key])       # bai da bi xoa/doi ten -> tam dung nhac tu dong
            else:
                song, mine = by_name.get(chosen[key], ""), True
        # video da lam nhung nhac da duoc chon lai -> can lam lai
        rec, stale = records.get(os.path.basename(out), {}), False
        if done and mine:
            stale = rec.get("music") != os.path.basename(song)
        elif done and key not in chosen and rec.get("own_music"):
            stale = rec.get("music") != os.path.basename(song)
        at, own_at = -1, False
        if song:
            turn = turns[song] = turns.get(song, -1) + 1
            s = starts.get(key)
            if s and s["music"] == os.path.basename(song):
                at, own_at = float(s["start"]), True
            else:
                at = music_spot(song, g, flip, turn)
        if done and own_at:
            stale = stale or not rec.get("own_at") or abs(rec.get("music_at", -1) - at) > 0.01
        elif done and rec.get("own_at"):
            stale = True
        # tieng intro duoc dat lai sau khi lam video -> can lam lai
        if done and (g["id"] in voices or rec.get("own_voice")):
            stale = stale or rec.get("voice") != g["voice"]
        # video da lam: hien dung doan nhac dang co trong video (ban cu khong ghi lai -> None)
        shown = rec.get("music_at") if done and not stale else at
        jobs.append({
            "own_voice": g["id"] in voices, "at": at, "own_at": own_at, "shown_at": shown, "key": key, "own_music": mine, "stale": stale,
            "n": n + 1, "intro": g["intro"], "seg": g, "product": flip,
            "music": song,
            # (i + vong) -> cung 1 intro o cac vong khac nhau nhan caption khac nhau
            "own": g["id"] in own,
            "caption": own.get(g["id"]) or caps[(i + n // len(parts)) % len(caps)],
            "out": out, "done": done})
    # video da lam giu bo hieu ung cua no; video moi chon bo khac voi tat ca
    used = [(x.get("intro"), x.get("product"), x["look"]) for f, x in records.items()
            if valid_look(x.get("look")) and os.path.exists(os.path.join(out_dir, f))]
    for j in jobs:
        rec = records.get(os.path.basename(j["out"]), {})
        j["look"] = rec.get("look") if j["done"] and valid_look(rec.get("look")) else None
    for j in jobs:
        if j["look"] is None:
            a, b = os.path.basename(j["intro"]), os.path.basename(j["product"])
            j["look"], j["known"] = pick_look(os.path.basename(j["out"]), a, b, used), not j["done"]
            used.append((a, b, j["look"]))      # known=False: video ban cu, khong ro hieu ung
        else:
            j["known"] = True
    for j in jobs:
        j["tips"] = hook_tips(j["caption"])
    if hook and len(jobs) >= 4 and len({j["caption"] for j in jobs}) == 1:
        warn.append(f"Cả {len(jobs)} video đang dùng chung 1 hook, nên thêm vài câu khác.")
    if lost:
        warn.append("Không thấy bài nhạc đã chọn: " + ", ".join(sorted(lost)) + " (tạm dùng nhạc tự động).")
    return jobs, missing, warn


def read_captions(project):
    f = os.path.join(project, "captions.txt")
    if not os.path.exists(f):
        return []
    caps = [l.strip() for l in open(f, encoding="utf-8-sig")]
    return [c for c in caps if c and not c.startswith("#")]


def build_args(job, music_volume=1.0, extra=(), plain_flip=False):
    args = [f"--intro={job['intro']}", f"--product={job['product']}", f"--caption={job['caption']}",
            f"--out={job['out'] + PART}", f"--music-volume={music_volume}"]
    if job["music"]:
        args += [f"--music={job['music']}", f"--music-{'start' if job['own_at'] else 'spot'}={job['at']}"]
    g = job["seg"]
    args += [f"--intro-start={g['start']}", f"--intro-audio={'voice' if g['voice'] else 'mute'}"]
    if g["voice"]:
        args += [f"--speech-end={g['end']}", f"--next-word={g['next']}"]
    elif g["end"] > g["start"]:
        args += [f"--intro-end={g['end']}"]
    look = dict(job["look"])
    if plain_flip:      # giu nguyen mau clip san pham
        look.update(product_grade="clean", product_motion="static", product_overlay="none")
    args += [f"--{k.replace('_', '-')}={v}" for k, v in look.items()]
    return args + list(extra)


def render(project, job, music_volume=1.0, extra=(), plain_flip=False):
    """Lam 1 video: render ra ten tam, xong moi doi ten -> loi giua chung khong mat video cu."""
    os.makedirs(os.path.join(project, OUT_DIR), exist_ok=True)
    part = job["out"] + PART
    job["look"] = fresh_look(job["look"], os.path.basename(job["out"]))
    try:
        bv.main(build_args(job, music_volume, extra, plain_flip))
        os.replace(part, job["out"])
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
    save_record(project, job)


def remember_legacy(project):
    """Ghi lai video ban cu da ghep voi clip san pham nao, truoc khi thu muc san pham thay doi."""
    intros = files(os.path.join(project, "1_intro"), VIDEO_EXT)
    flips = product_clips(project)
    rec = load_records(project)
    new = {os.path.basename(p): {"intro": os.path.basename(a), "product": os.path.basename(b)}
           for (a, b), p in (legacy_outputs(os.path.join(project, OUT_DIR), intros, flips, rec)
                             if flips else {}).items() if os.path.basename(p) not in rec}
    if new:
        with open(record_path(project), "w", encoding="utf-8") as f:
            json.dump(rec | new, f, ensure_ascii=False, indent=1)


def clean_partial(project):
    """Xoa video do dang con sot (vd. tat app khi dang lam)."""
    remember_legacy(project)
    for f in glob.glob(os.path.join(glob.escape(os.path.join(project, OUT_DIR)), "*" + PART)):
        try:
            os.remove(f)
        except OSError:
            pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument("project", help="thu muc du an (chua 1_intro, 2_san_pham, ...)")
    p.add_argument("--mode", default="cross", choices=["cross", "pair"],
                   help="cross: moi clip san pham voi tat ca intro; pair: ghep theo cap")
    p.add_argument("--max-segs", type=int, default=10, help="so doan intro toi da cat tu 1 clip dai")
    p.add_argument("--dry-run", action="store_true", help="chi in ke hoach, khong render")
    p.add_argument("--only", type=int, default=0, help="chi lam video so N (bat dau tu 1)")
    p.add_argument("--force", action="store_true", help="lam lai ca video da co")
    p.add_argument("--plain-flip", action="store_true", help="khong phu hieu ung len clip san pham")
    p.add_argument("--hook", action="store_true", help="gan chu hook (captions.txt) len video")
    p.add_argument("--music-volume", type=float, default=1.0)
    p.add_argument("--extra", default="", help="tham so them cho build_video.py, vd \"--intro-fit crop\"")
    a = p.parse_args()
    jobs, missing, warn = plan(a.project, a.mode, a.max_segs, hook=a.hook)
    if missing:
        sys.exit("Thieu: " + ", ".join(missing))
    for w in warn:
        print("Luu y:", w)
    if not a.dry_run:
        clean_partial(a.project)
    done, failed = [], []
    for j in jobs:
        if a.only and j["n"] != a.only:
            continue
        skip = j["done"] and not j["stale"] and not a.force
        print(f"[{j['n']:02d}] {j['seg']['id']} + {os.path.basename(j['product'])}"
              f"{' + ' + os.path.basename(j['music']) + f" tu {j['at']:.1f}s" if j['music'] else ''}"
              f"  caption: {j['caption'][:50] or '(khong)'}  hieu ung: {'/'.join(flip_key(j['look']))}"
              f"{'  (da co, bo qua)' if skip else ''}")
        if j["seg"]["warn"]:
            print("     ! noi dung nhay cam:", "; ".join(j["seg"]["warn"]))
        if j["seg"]["doubt"]:
            print("     ! nen nghe lai:", j["seg"]["doubt"])
        if j["tips"]:
            print("     ! hook:", "; ".join(j["tips"]))
        if a.dry_run or skip:
            continue
        try:
            render(a.project, j, a.music_volume, a.extra.split(), a.plain_flip)
            done.append(j["out"])
        except (Exception, SystemExit):
            traceback.print_exc()
            failed.append(j["out"])
    if not a.dry_run:
        print(f"\nXong {len(done)} video, loi {len(failed)}.")
        for f in failed:
            print("  LOI:", f)


if __name__ == "__main__":
    main()
