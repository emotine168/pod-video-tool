"""Chon doan noi bat cua 1 bai nhac, cat dung nhip, noi mem khi bai ngan hon video.

Chi dung numpy + ffmpeg. Cac moc thoi gian deu tinh bang giay trong file nhac goc.
  analyze(path)              -> nhip, do to, do day, do lap lai (luu cache)
  spots(path, need, lead)    -> toi da 3 moc dang lam cao trao, hay nhat truoc
  write_clip(...)            -> ghi doan nhac da cat/noi ra file wav
"""
import json, os, subprocess, wave

import numpy as np

SR, HOP, WIN = 22050, 512, 2048
OUT_SR = 48000
MAX_LEN = 900       # file qua dai (mix ca tieng): chi nghe 15 phut dau
STEP = 0.5          # luoi thoi gian de cham diem (giay)


def _decode(path, sr, ch, start=0.0, dur=0.0):
    trim = (f"atrim=start={start:.4f}" + (f":duration={dur:.4f}" if dur else "") + ",asetpts=PTS-STARTPTS")
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-map", "0:a:0", "-af", trim,
                        "-ac", str(ch), "-ar", str(sr), "-f", "s16le", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    x = np.frombuffer(r.stdout[:len(r.stdout) // (2 * ch) * 2 * ch], dtype=np.int16)
    return x.astype(np.float32).reshape(-1, ch) / 32768.0


def _smooth(x, n):
    n = max(1, int(n))
    if n == 1 or len(x) == 0:
        return np.asarray(x, dtype=float)
    p = np.pad(np.asarray(x, dtype=float), (n // 2, n - 1 - n // 2), mode="edge")
    return np.convolve(p, np.ones(n) / n, mode="valid")


def _spectra(x):
    """Pho theo 40 dai tan (log) va 12 not nhac cho tung khung 23ms."""
    f = np.fft.rfftfreq(WIN, 1 / SR)
    edges = np.geomspace(40, 10000, 41)
    band = np.zeros((len(f), 40), np.float32)
    for i in range(40):
        m = (f >= edges[i]) & (f < edges[i + 1])
        if not m.any():
            m[np.argmin(abs(f - (edges[i] + edges[i + 1]) / 2))] = True
        band[m, i] = 1
    note = np.zeros((len(f), 12), np.float32)
    ok = (f > 110) & (f < 2500)
    note[np.where(ok)[0], np.round(12 * np.log2(f[ok] / 440)).astype(int) % 12] = 1
    x = np.pad(x, (WIN // 2, WIN // 2))
    n = 1 + (len(x) - WIN) // HOP
    w = np.hanning(WIN).astype(np.float32)
    B, C = np.empty((n, 40), np.float32), np.empty((n, 12), np.float32)
    for a in range(0, n, 2000):
        idx = np.arange(a, min(n, a + 2000))[:, None] * HOP + np.arange(WIN)
        P = np.abs(np.fft.rfft(x[idx] * w, axis=1)).astype(np.float32)
        B[a:a + len(idx)] = (P ** 2) @ band
        C[a:a + len(idx)] = P @ note
    return B, C


def _beats(onset, fps):
    """Nhip cua bai (quy hoach dong kieu Ellis). Tra ve (chi so khung cac nhip, do ro 0-1)."""
    o = onset - _smooth(onset, fps * 1.5)
    o = np.maximum(o, 0)
    if o.std() < 1e-6 or len(o) < fps * 6:
        return np.array([], int), 0.0
    o = o / o.std()
    n = 2 ** int(np.ceil(np.log2(2 * len(o))))
    ac = np.fft.irfft(abs(np.fft.rfft(o - o.mean(), n)) ** 2)[:int(fps * 2.2)]
    ac = ac / (ac[0] + 1e-9)
    lag = np.arange(len(ac))
    lo, hi = int(fps * 60 / 180), int(fps * 60 / 62)
    prior = np.exp(-0.5 * (np.log2(np.maximum(lag, 1) / (fps * 0.5)) / 0.7) ** 2)
    two = np.interp(lag * 2, lag, ac, right=0)
    best = lo + int(np.argmax(((ac + 0.5 * two) * prior)[lo:hi]))
    clear = float(np.clip(ac[best] / 0.35, 0, 1))
    P = float(best)
    if 0 < best < len(ac) - 1:      # noi suy dinh cho dung nhip hon
        y0, y1, y2 = ac[best - 1:best + 2]
        d = y0 - 2 * y1 + y2
        P += float(np.clip(0.5 * (y0 - y2) / d, -0.5, 0.5)) if abs(d) > 1e-9 else 0
    s = np.convolve(o, np.exp(-0.5 * (np.arange(-3, 4) / 1.5) ** 2), mode="same")
    back = np.arange(int(round(P * 0.55)), int(round(P * 1.9)) + 1)
    pen = -80.0 * np.log(back / P) ** 2
    score, prev = s.copy(), np.full(len(s), -1)
    for t in range(back[-1], len(s)):
        v = score[t - back] + pen
        k = int(np.argmax(v))
        score[t], prev[t] = s[t] + v[k], t - back[k]
    t = len(s) - 1 - int(np.argmax(score[::-1][:int(P * 2)]))
    out = []
    while t >= 0:
        out.append(t)
        t = prev[t]
    return np.array(out[::-1], int), clear


def _measure(path):
    x = _decode(path, SR, 1, dur=MAX_LEN)[:, 0]
    dur = len(x) / SR
    if dur < 0.5 or abs(x).max() < 1e-4:
        return {"ok": False, "dur": dur}
    fps = SR / HOP
    B, C = _spectra(x)
    n = len(B)
    rms = np.sqrt(np.convolve(np.pad(x ** 2, (HOP, HOP)), np.ones(HOP * 2) / (HOP * 2), mode="same")[HOP::HOP])[:n]
    db = 20 * np.log10(np.maximum(_smooth(np.pad(rms, (0, n - len(rms)), mode="edge"), 5), 1e-6))
    loud = np.percentile(db, 90)
    # bo khoang lang 2 dau; phan nho dan o cuoi bai cung khong dung de noi vong
    heard = np.where(db > max(loud - 35, -60))[0]
    body = np.where(_smooth(db, fps * 0.5) > loud - 14)[0]
    a, b = heard[0] / fps, min(dur, (heard[-1] + 1) / fps)
    solid = min(b, (body[-1] + 1) / fps) if len(body) else b
    L = np.log1p(B * 10)
    d = np.maximum(0, np.diff(L, axis=0, prepend=L[:1]))
    onset, bass = d.mean(1), d[:, :10].mean(1)
    beats, clear = _beats(onset, fps)
    # phach manh: trong 4 nhip, nhip nao tram + doi hop am nhieu nhat
    Cn = C / (np.linalg.norm(C, axis=1, keepdims=True) + 1e-6)
    down = []
    if len(beats) >= 8 and clear >= 0.25:
        near = np.array([bass[max(0, t - 2):t + 3].max() for t in beats])
        bar = int(np.median(np.diff(beats)))
        turn = np.array([1 - float(Cn[max(0, t - bar):t].mean(0) @ Cn[t:t + bar].mean(0)) if 0 < t < n - 1 else 0
                         for t in beats])
        s = near / (near.std() + 1e-6) + 1.5 * turn / (turn.std() + 1e-6)
        phase = int(np.argmax([s[k::4].mean() for k in range(4)]))
        down = beats[phase::4]
    # thuoc do tren luoi 0.5s
    m = max(1, int(dur / STEP))
    cut = (np.arange(m + 1) * STEP * fps).astype(int).clip(0, n)

    def grid(v):
        return np.array([v[p:max(q, p + 1)].mean(0) if p < n else v[-1] for p, q in zip(cut[:-1], cut[1:])])
    G = np.hstack([grid(Cn) - Cn.mean(0), 0.06 * (grid(L) - L.mean(0))])
    G = G / (np.linalg.norm(G, axis=1, keepdims=True) + 1e-6)
    S = G @ G.T
    # lap lai: doan ~8s bat dau tu day co xuat hien lai o cho khac khong
    w = 16
    again = np.zeros(m)
    if m > 3 * w:
        for lg in range(w, m - w // 2):
            v = _smooth(np.diagonal(S, lg), w)
            again[:m - lg] += np.maximum(0, v - 0.5) ** 2
            again[lg:] += np.maximum(0, v - 0.5) ** 2
    full = np.percentile(L, 60, axis=0)
    return {"ok": True, "dur": round(dur, 3), "a": round(float(a), 3), "b": round(float(b), 3),
            "solid": round(float(max(solid, min(b, a + 1))), 3), "clear": round(clear, 3),
            "beats": [round(float(t) / fps, 3) for t in beats] if clear >= 0.25 else [],
            "down": [round(float(t) / fps, 3) for t in down],
            "onsets": _peaks(onset, fps),
            "db": [round(float(v), 2) for v in grid(db)],
            "thick": [round(float(v), 3) for v in grid((L > full).mean(1))],
            "busy": [round(float(v), 4) for v in grid(onset)],
            "again": [round(float(v), 4) for v in again],
            "feat": [[round(float(v), 3) for v in r] for r in G]}


def _peaks(o, fps):
    """Cac tieng go ro nhat (dung khi bai khong co nhip ro)."""
    r = int(fps * 0.4)
    th = o.mean() + o.std()
    return [round(t / fps, 3) for t in range(len(o)) if o[t] > th and o[t] >= o[max(0, t - r):t + r + 1].max()]


_MEM = {}


def _cache(path):
    import build_video as bv
    return bv.cache_path(path, "music1")


def analyzed(path):
    return os.path.exists(_cache(path))


def analyze(path):
    c = _cache(path)
    if c not in _MEM:
        try:
            _MEM[c] = json.load(open(c))
        except (OSError, ValueError):
            _MEM[c] = _measure(path)
            with open(c + ".tmp", "w") as f:
                json.dump(_MEM[c], f)
            os.replace(c + ".tmp", c)
    return _MEM[c]


def _rank(v):
    """Doi sang thang 0-1 theo thu hang trong bai -> so sanh duoc giua cac thuoc do."""
    v = np.asarray(v, float)
    if len(v) < 2 or v.std() < 1e-6:
        return np.full(len(v), 0.5)
    lo, hi = np.percentile(v, 5), np.percentile(v, 95)
    return np.clip((v - lo) / (hi - lo + 1e-9), 0, 1)


def spots(path, need, lead=0.5, top=5):
    """Cac moc cao trao [{"t", "score"}]. need: can bao nhieu giay nhac tu moc do;
    lead: can bao nhieu giay nhac truoc moc (doan dan vao)."""
    m = analyze(path)
    if not m["ok"]:
        return []
    db, thick, busy, again = (np.array(m[k]) for k in ("db", "thick", "busy", "again"))
    n = len(db)
    heat = 0.4 * _rank(np.maximum(db, db.max() - 30)) + 0.25 * _rank(thick) + 0.1 * _rank(_smooth(busy, 4)) \
        + 0.25 * _rank(again)
    cand = m["down"] or m["beats"] or m["onsets"]
    # khong bat dau sat cuoi bai (vua vao da phai lap lai)
    latest = m["solid"] - min(need, 0.4 * (m["solid"] - m["a"]))
    cand = [t for t in cand if m["a"] <= t <= latest] or [m["a"]]
    fit = [t for t in cand if t - lead >= m["a"] - 0.05]
    cand = fit or cand
    F = np.array(m["feat"])
    span = int(np.clip(need, 6, 20) / STEP)
    out = []
    for t in cand:
        i = int(round(t / STEP))
        seg = heat[i:i + span]
        if not len(seg):
            continue
        w = np.linspace(1.5, 0.7, span)[:len(seg)]      # vai giay dau quan trong nhat
        s = float((seg * w).sum() / w.sum())
        before, after = db[max(0, i - 8):i], db[i:i + 8]
        if len(before) >= 4:        # nhac bung len ngay tai moc nay -> dung la cao trao
            s += 0.2 * float(np.clip((after.mean() - before.mean()) / 8, -0.5, 1))
            s += 0.12 * (1 - float(F[max(0, i - 8):i].mean(0) @ F[i:i + 8].mean(0)))
        short = t + need - m["solid"]       # het bai giua chung -> phai lap lai
        if short > 0 and need < m["solid"] - m["a"]:     # (bai ngan hon video thi cho nao cung phai lap)
            s -= 0.25 + 0.5 * min(1.0, short / max(need, 1))
        out.append((s, t, i))
    out.sort(key=lambda x: (-x[0], x[1]))
    if not out:
        return [{"t": round(m["a"], 3), "score": 0.0}]
    full = np.percentile(db, 90) - 3

    def good(s, i):     # sat diem doan hay nhat, hoac kem hon mot chut nhung to het co (diep khuc khac cua bai)
        return s >= out[0][0] - 0.22 or (s >= out[0][0] - 0.4 and float(db[i:i + 20].mean()) >= full)
    picked = [out[0]]
    gap = max(6.0, min(need, 15.0) * 0.6)
    while len(picked) < top:
        best = None
        for s, t, i in out:
            if any(abs(t - p[1]) < gap for p in picked) or not good(s, i):
                continue
            same = 0.0      # nghe giong het doan da chon (diep khuc lap lai) -> uu tien doan khac
            for p in picked:
                k = min(span, n - i, n - p[2])
                if k > 0:
                    same = max(same, float((F[i:i + k] * F[p[2]:p[2] + k]).sum(1).mean()))
            v = s - 0.15 * max(0.0, same)
            if best is None or v > best[0]:
                best = (v, (s, t, i))
        if best is None:
            break
        picked.append(best[1])
    return [{"t": round(t, 3), "score": round(s, 3)} for s, t, _ in picked]


def _seam(m):
    """Cho noi vong (ra o `out`, vao lai o `into`) nghe lien mach nhat."""
    a, end = m["a"], m["solid"]
    pts = [t for t in (m["down"] or m["beats"]) if a <= t <= end]
    F, db = np.array(m["feat"]), np.array(m["db"])
    best = None
    for p in pts:
        for q in pts:
            if q - p < max(4.0, 0.5 * (end - a)):
                continue
            i, j = int(p / STEP), int(q / STEP)
            k = min(4, i, j)        # phan truoc moc noi giong nhau -> tai nghe doan sau la tiep noi
            like = float((F[i - k:i] * F[j - k:j]).sum(1).mean()) if k else 0.0
            r = min(4, len(F) - j)
            like += float((F[i:i + r] * F[j:j + r]).sum(1).mean()) if r > 0 else 0.0
            x, y = db[max(0, j - 4):j], db[i:i + 4]     # dang nho dan ma vao lai cho to -> nghe giat
            jump = abs(float(x.mean() - y.mean())) if len(x) and len(y) else 0.0
            v = like + 1.0 * (q - p) / (end - a) - 0.08 * jump
            if best is None or v > best[0]:
                best = (v, p, q)
    return (best[1], best[2], True) if best else (a, end, False)


def write_clip(path, start, length, out, wait=0.0):
    """Ghi `length` giay nhac bat dau tu `start` ra wav; het bai thi noi vong mem. Tra ve so lan noi.
    wait: so giay im lang chen truoc."""
    full, length = int(length * OUT_SR), max(0.1, length - wait)
    m = analyze(path)
    start = max(0.0, start)
    stop = m["b"] if m["ok"] else start + length
    if start + length <= stop + 0.05 or not m["ok"]:
        x = _decode(path, OUT_SR, 2, start, length)
        loops = 0
    else:
        src = _decode(path, OUT_SR, 2, 0, MAX_LEN)
        p, q, beat = _seam(m)
        xf = 0.12 if beat else min(0.8, (q - p) / 4)      # dung nhip: noi ngan; khong ro nhip: noi dai cho em
        if not beat:
            q = max(p + xf * 2, q - xf / 2)
            p = p + xf / 2
        if start > q - 1.0:     # moc bat dau nam sau cho noi -> vao lai tu dau vong
            start = p
        h = int(xf * OUT_SR / 2)
        P, Q, s0 = int(p * OUT_SR), int(q * OUT_SR), int(start * OUT_SR)
        h = min(h, P if P > 200 else h, max(1, len(src) - Q) if len(src) - Q > 200 else h)
        total = int(length * OUT_SR) + 1
        ramp = np.sin(np.linspace(0, np.pi / 2, 2 * h, dtype=np.float32))[:, None]
        pad = np.zeros((h, 2), np.float32)
        S = np.vstack([pad, src, pad])      # S[h + i] = src[i]
        head = S[P:P + 2 * h] * ramp        # quanh diem vao
        tail = S[Q:Q + 2 * h] * ramp[::-1]  # quanh diem ra
        join, loop = head + tail, src[P + h:Q - h]
        parts, size, loops = [src[s0:max(s0, Q - h)]], max(0, Q - h - s0), 0
        while size < total:
            parts += [join, loop]
            size += len(join) + len(loop)
            loops += 1
        x = np.vstack(parts)[:total]
    x = np.vstack([np.zeros((int(wait * OUT_SR), 2), np.float32), x])
    if len(x) < full:
        x = np.vstack([x, np.zeros((full - len(x), 2), np.float32)])
    x = x[:full]
    with wave.open(out, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(OUT_SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    return loops
