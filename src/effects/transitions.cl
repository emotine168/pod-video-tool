// Chuyen canh chay tren card do hoa qua FFmpeg xfade_opencl (transition=custom).
// A = canh intro (dang di), B = canh san pham (dang den), p = 0 -> 1, uv: (0,0) goc tren trai.
// Cach lam tham khao bo suu tap GL Transitions (https://gl-transitions.com, giay phep MIT);
// cross_warp chuyen the tu CrossWarp cua Eke Peter (MIT).

__constant sampler_t LIN = CLK_NORMALIZED_COORDS_TRUE | CLK_ADDRESS_MIRRORED_REPEAT | CLK_FILTER_LINEAR;
__constant sampler_t PIX = CLK_NORMALIZED_COORDS_FALSE | CLK_ADDRESS_CLAMP_TO_EDGE | CLK_FILTER_NEAREST;
#define PI 3.14159265f
#define IMG __read_only image2d_t
#define S(img, pos) read_imagef(img, LIN, pos)
#define V2(a, b) ((float2)((a), (b)))

#define TR(n) \
float4 f_##n(IMG A, IMG B, float2 uv, float asp, float p); \
__kernel void n(__write_only image2d_t dst, IMG A, IMG B, float progress) { \
    int2 ip = (int2)(get_global_id(0), get_global_id(1)); \
    float2 sz = convert_float2(get_image_dim(dst)); \
    float p = 1.0f - progress; \
    float4 c; \
    if (p <= 0.0f) c = read_imagef(A, PIX, ip); \
    else if (p >= 1.0f) c = read_imagef(B, PIX, ip); \
    else c = f_##n(A, B, (convert_float2(ip) + 0.5f) / sz, sz.x / sz.y, p); \
    c.w = 1.0f; \
    write_imagef(dst, ip, clamp(c, 0.0f, 1.0f)); \
} \
float4 f_##n(IMG A, IMG B, float2 uv, float asp, float p)

// ---------- ham phu ----------
float ease(float x) { x = clamp(x, 0.0f, 1.0f); return x < 0.5f ? 4*x*x*x : 1 - 4*(1-x)*(1-x)*(1-x); }
float soft(float x) { x = clamp(x, 0.0f, 1.0f); return x*x*(3 - 2*x); }
float ease_out(float x) { x = 1 - clamp(x, 0.0f, 1.0f); return 1 - x*x*x; }
float ease_in(float x) { x = clamp(x, 0.0f, 1.0f); return x*x*x; }
float bump(float p) { return sin(PI * clamp(p, 0.0f, 1.0f)); }
float frac1(float x) { return x - floor(x); }
float hash1(float n) { return frac1(sin(n * 12.9898f) * 43758.5453f); }
float hash2(float2 v) { return frac1(sin(v.x * 127.1f + v.y * 311.7f) * 43758.5453f); }
float vnoise(float2 v) {
    float2 i = floor(v), f = v - i;
    f = f * f * (3.0f - 2.0f * f);
    return mix(mix(hash2(i), hash2(i + V2(1, 0)), f.x), mix(hash2(i + V2(0, 1)), hash2(i + V2(1, 1)), f.x), f.y);
}
float fbm(float2 v) {
    return 0.5f * vnoise(v) + 0.27f * vnoise(v * 2.1f + 7.3f) + 0.15f * vnoise(v * 4.3f + 1.7f) + 0.08f * vnoise(v * 9.1f);
}
float2 rot(float2 v, float a) { float c = cos(a), s = sin(a); return V2(v.x * c - v.y * s, v.x * s + v.y * c); }
// phong to z lan quanh tam
float2 zoomed(float2 uv, float z) { return 0.5f + (uv - 0.5f) / z; }
float4 zoom_blur(IMG I, float2 uv, float z, float amt) {
    float4 c = 0;
    float j = hash2(uv * 917);
    for (int i = 0; i < 40; i++) c += S(I, zoomed(uv, z * (1 + amt * ((i + j) / 40.0f - 0.5f))));
    return c / 40;
}
int inside(float2 q) { return q.x >= 0 && q.x <= 1 && q.y >= 0 && q.y <= 1; }

// ---------- lia may nhanh (mo chuyen dong) ----------
float4 whip(IMG A, IMG B, float2 uv, float2 dir, float p) {
    float off = 3 * ease(p), len = 0.42f * pow(bump(p), 2.0f), j = hash2(uv * 917);
    float4 c = 0;
    for (int i = 0; i < 64; i++) {
        float2 q = uv + dir * (off + len * ((i + j) / 64.0f - 0.5f));
        float s = dot(q, dir) + (dir.x + dir.y < 0 ? 1.0f : 0.0f);
        c += s < 2 ? S(A, q) : S(B, q - dir * 3);
    }
    return c / 64;
}
TR(whip_left)  { return whip(A, B, uv, V2(1, 0), p); }
TR(whip_right) { return whip(A, B, uv, V2(-1, 0), p); }
TR(whip_up)    { return whip(A, B, uv, V2(0, 1), p); }
TR(whip_down)  { return whip(A, B, uv, V2(0, -1), p); }

// ---------- phong / xoay / rung ----------
TR(zoom_through) {
    float e = ease(p), b = 0.5f * bump(p);
    return mix(zoom_blur(A, uv, 1 + 2.6f * e, b), zoom_blur(B, uv, mix(0.4f, 1.0f, e), b), smoothstep(0.4f, 0.6f, p));
}
TR(zoom_pull) {
    float e = ease(p), b = 0.5f * bump(p);
    return mix(zoom_blur(A, uv, 1 - 0.55f * e, b), zoom_blur(B, uv, mix(3.2f, 1.0f, e), b), smoothstep(0.4f, 0.6f, p));
}
TR(spin_zoom) {
    float e = ease(p), k = smoothstep(0.42f, 0.58f, p), b = 0.55f * pow(bump(p), 2.0f), z = 1 + 0.7f * bump(p), h = hash2(uv * 917);
    float4 ca = 0, cb = 0;
    float2 v = (uv - 0.5f) * V2(asp, 1) / z;
    for (int i = 0; i < 48; i++) {
        float j = b * ((i + h) / 48.0f - 0.5f);
        ca += S(A, rot(v, 2.4f * e + j) / V2(asp, 1) + 0.5f);
        cb += S(B, rot(v, 2.4f * (e - 1) + j) / V2(asp, 1) + 0.5f);
    }
    return mix(ca, cb, k) / 48;
}
TR(shake_cut) {
    float a = pow(bump(p), 1.5f);
    float2 o = V2(sin(p * 47) + 0.5f * sin(p * 83 + 1), cos(p * 41) + 0.5f * sin(p * 71 + 2)) * 0.035f * a;
    float2 q = zoomed(uv, 1 + 0.16f * a) + o, m = o * 0.6f;
    float k = smoothstep(0.46f, 0.54f, p);
    float4 c = 0;
    for (int i = 0; i < 12; i++) {
        float2 j = m * (i / 11.0f - 0.5f), s = V2(0.007f * a, 0);
        float4 x = mix(S(A, q + j), S(B, q + j), k);
        x.x = mix(S(A, q + j + s), S(B, q + j + s), k).x;
        x.z = mix(S(A, q + j - s), S(B, q + j - s), k).z;
        c += x;
    }
    return c / 12;
}

// ---------- anh sang ----------
TR(flash_zoom) {
    float k = smoothstep(0.42f, 0.5f, p), f = p < 0.45f ? ease_in(p / 0.45f) : pow(1 - (p - 0.45f) / 0.55f, 2.2f);
    float4 c = mix(zoom_blur(A, uv, 1 + 0.35f * ease_in(p * 2), 0.18f * bump(p)),
                   zoom_blur(B, uv, 1 + 0.22f * (1 - ease_out((p - 0.42f) / 0.58f)), 0.12f * bump(p)), k);
    return mix(c, (float4)(1.0f), 0.95f * f);
}
TR(light_leak) {
    float4 c = mix(S(A, uv), S(B, uv), smoothstep(0.35f, 0.65f, p));
    float2 v = V2(uv.x * asp, uv.y);
    float x = mix(-0.5f, 1.1f, p);
    float g1 = exp(-5.5f * length((v - V2(x, 0.32f)) * V2(1, 0.55f))), g2 = exp(-6.5f * length((v - V2(x - 0.15f, 0.8f)) * V2(1, 0.6f)));
    float n = 0.7f + 0.6f * fbm(v * 3 + p * 2), b = pow(bump(p), 0.8f);
    float4 l = (float4)(1.0f, 0.46f, 0.14f, 0) * 2.3f * g1 * n + (float4)(1.0f, 0.72f, 0.36f, 0) * 1.9f * g2 * n;
    l = (l + (float4)(0.5f, 0.2f, 0.05f, 0) * pow(bump(p), 4.0f)) * b;
    return 1 - (1 - c) * exp(-1.5f * l);
}
TR(light_sweep) {
    float d = (uv.x * asp + 0.35f * (1 - uv.y)) / (asp + 0.35f), e = mix(-0.2f, 1.2f, p * 0.4f + 0.6f * soft(p)), x = d - e;
    float4 c = mix(S(B, uv), S(A, uv), smoothstep(-0.03f, 0.03f, x));
    float g = exp(-x * x * 900) + 0.45f * exp(-fabs(x) * 11);
    return c + g * (float4)(1.0f, 0.95f, 0.84f, 0);
}

// ---------- nhieu song ----------
TR(glitch_blocks) {
    float t = floor(p * 15), a = pow(bump(p), 0.7f);
    float row = floor(uv.y * (8 + 14 * hash1(t))), r = hash2(V2(row, t));
    float sh = r > 0.45f ? (hash2(V2(row, t + 9)) - 0.5f) * 0.36f * a : 0;
    float2 bl = floor(uv * V2(5, 11)), q = V2(uv.x + sh, uv.y);
    float k = step(mix(0.12f, 0.88f, hash2(bl + t * 0.37f)), p), s = 0.022f * a * (0.4f + r);
    float4 c = mix(S(A, q), S(B, q), k);
    c.x = mix(S(A, q + V2(s, 0)), S(B, q + V2(s, 0)), k).x;
    c.z = mix(S(A, q - V2(s, 0)), S(B, q - V2(s, 0)), k).z;
    c *= 1 - 0.18f * a * step(0.5f, frac1(uv.y * 320));
    return c + (hash2(uv * 900 + t) - 0.5f) * 0.14f * a;
}

// ---------- giay ----------
TR(page_turn) {
    float r = 0.09f, e = p * 0.45f + 0.55f * soft(p);
    float2 n = normalize(V2(1.0f, 0.28f)), P = V2(uv.x * asp, uv.y), q;
    float c = mix(asp * n.x + n.y + 0.02f, -2.2f * r, e), d = dot(P, n) - c;
    float4 under = S(B, uv) * (1 - 0.5f * exp(-max(d - r * 0.6f, 0.0f) * 11) * (1 - smoothstep(0.85f, 1.0f, p)));
    if (d > r) return under;
    float th = d > 0 ? asin(clamp(d / r, 0.0f, 1.0f)) : 0;
    q = (P + n * ((d > 0 ? r * (PI - th) : PI * r - d) - d)) / V2(asp, 1);       // mat sau to giay
    if (inside(q)) {
        float4 back = mix(S(A, q), (float4)(0.97f, 0.96f, 0.93f, 1), 0.82f);
        return back * (d > 0 ? mix(0.62f, 0.98f, cos(th)) : 1 - 0.1f * exp(d * 8));
    }
    if (d <= 0) return S(A, uv) * (1 - 0.35f * exp(d * 9));
    q = (P + n * (r * th - d)) / V2(asp, 1);
    if (inside(q)) return S(A, q) * mix(0.7f, 1.0f, cos(th));
    return under;
}
TR(paper_tear) {
    float g = ease_in(p * 1.02f) * 0.95f + 0.02f * smoothstep(0.0f, 0.25f, p);
    float wav = 0.05f * (fbm(V2(uv.x * 5, 3)) - 0.5f) * 2 + 0.018f * (vnoise(V2(uv.x * 42, 8)) - 0.5f);
    float ln = 0.5f + wav + 0.14f * (uv.x - 0.5f), grow = smoothstep(uv.x - 0.15f, uv.x + 0.02f, p * 3.2f);
    g *= grow;
    float up = ln - g * 0.72f, dn = ln + g * 0.72f;
    float rag = 0.008f + 0.012f * vnoise(V2(uv.x * 70, 21));
    float4 paper = (float4)(0.97f, 0.96f, 0.94f, 1) * (0.93f + 0.07f * vnoise(uv * V2(300, 500)));
    if (uv.y < up) return uv.y > up - rag * smoothstep(0.0f, 0.02f, g) ? paper : S(A, uv + V2(0, g * 0.72f));
    if (uv.y > dn) return uv.y < dn + rag * smoothstep(0.0f, 0.02f, g) ? paper : S(A, uv - V2(0, g * 0.72f));
    float sh = exp(-min(uv.y - up, dn - uv.y) * 26) * 0.55f * (1 - p);
    return S(B, zoomed(uv, 1.12f - 0.12f * ease_out(p))) * (1 - sh);
}
TR(burn_edge) {
    float n = 0.36f * fbm(V2(uv.x * asp, uv.y) * 6) + 0.09f * fbm(V2(uv.x * asp, uv.y) * 22) + 0.6f * (1 - uv.y);
    float d = n - mix(0.05f, 1.02f, p);
    if (d < 0) return S(B, uv) * (1 - 0.35f * exp(d * 30) * (1 - p));
    float4 c = S(A, uv) * smoothstep(0.015f, 0.11f, d);
    return c + (float4)(1.0f, 0.5f, 0.12f, 0) * 1.5f * exp(-d * 60) + (float4)(1.0f, 0.85f, 0.5f, 0) * exp(-d * 180);
}
TR(ink_bleed) {
    float2 v = (uv - 0.5f) * V2(asp, 1);
    float n = length(v) * 0.95f + 0.34f * (fbm(v * 5 + 3) - 0.5f) + 0.07f * (fbm(v * 19) - 0.5f);
    float d = n - mix(-0.16f, 0.82f, p);
    float4 a = S(A, uv), b = S(B, zoomed(uv, 1.1f - 0.1f * ease_out(p)));
    float4 c = mix(b, a, smoothstep(-0.015f, 0.035f, d));
    return c * (1 - 0.6f * exp(-d * d * 1500) * (1 - p));
}

// ---------- khoi / manh ----------
TR(glass_shatter) {
    float2 G = V2(6, 10), hit = V2(0.5f, 0.42f);
    float crack = smoothstep(0.0f, 0.16f, p), t = max(0.0f, (p - 0.14f) / 0.86f);
    float4 c = S(B, zoomed(uv, 1.14f - 0.14f * ease_out(t))) * (0.6f + 0.4f * smoothstep(0.0f, 0.6f, t));
    for (int y = 0; y < 10; y++) for (int x = 0; x < 6; x++) {
        float2 id = V2(x, y), seed = (id + 0.15f + 0.7f * V2(hash2(id), hash2(id + 31))) / G;
        float h = hash2(id + 77), far = length((seed - hit) * V2(asp, 1));
        float u = max(0.0f, t * 1.5f - far * 0.55f - 0.12f * h);
        float2 mv = (seed - hit) * 0.55f * u + V2((h - 0.5f) * 0.25f * u, 2.3f * u * u - 0.12f * u);
        float z = 1 + 0.5f * u * h;
        float2 w = (uv - seed - mv) * V2(asp, 1);
        if (dot(w, w) > 0.09f) continue;
        float2 src = seed + rot(w, (h - 0.5f) * 7 * u) / z / V2(asp, 1);
        if (!inside(src)) continue;
        float d1 = 9, d2 = 9; float2 bi = 0, b = floor(src * G);
        for (int j = -2; j <= 2; j++) for (int i = -2; i <= 2; i++) {
            float2 k = b + V2(i, j);
            if (k.x < 0 || k.y < 0 || k.x >= G.x || k.y >= G.y) continue;
            float2 s = (k + 0.15f + 0.7f * V2(hash2(k), hash2(k + 31))) / G;
            float d = length((src - s) * V2(asp, 1));
            if (d < d1) { d2 = d1; d1 = d; bi = k; } else if (d < d2) d2 = d;
        }
        if (bi.x != id.x || bi.y != id.y) continue;
        float edge = 1 - smoothstep(0.0f, 0.006f, d2 - d1);
        c = S(A, src) * (1 + 0.35f * (h - 0.4f) * min(1.0f, u * 4)) + 0.75f * edge * crack * step(far, p * 6);
    }
    return c;
}
// tia nhin -> mat phang da xoay goc a quanh truc doc, tam (0,0,zc)
int face(float2 v, float a, float push, float asp, float2 *hit, float *z) {
    float D = 1.8f, h = asp * 0.5f;
    float2 o = rot(V2(0, -D - push - h), a), d = rot(V2(v.x, D), a);
    if (d.y <= 0.0001f) return 0;
    float s = (-h - o.y) / d.y;
    *hit = V2((o.x + s * d.x) / asp + 0.5f, v.y * s + 0.5f);
    *z = s;
    return s > 0 && inside(*hit);
}
TR(cube) {
    float a = soft(p) * PI / 2, push = 0.55f * bump(p), z;
    float2 v = (uv - 0.5f) * V2(asp, 1), q;
    if (face(v, a, push, asp, &q, &z)) return S(A, q) * mix(0.45f, 1.0f, cos(a));
    if (face(v, a - PI / 2, push, asp, &q, &z)) return S(B, q) * mix(0.45f, 1.0f, sin(a));
    return (float4)(0.05f, 0.05f, 0.06f, 1) * (1.4f - length(v));
}
TR(doorway) {
    float e = soft(p), x = fabs(uv.x - 0.5f) * 2, open = e;
    float4 b = S(B, zoomed(uv, mix(0.62f, 1.0f, ease_out(p)) + 0.0f)) * mix(0.35f, 1.0f, e);
    if (x < open) return b;
    float u = (x - open) / max(1 - open, 0.001f), sk = 1 + 0.45f * e * (1 - u);       // canh cua xoay vao trong
    float2 q = V2(0.5f + sign(uv.x - 0.5f) * 0.5f * u, 0.5f + (uv.y - 0.5f) * sk);
    return inside(q) ? S(A, q) * (1 - 0.55f * e) : b;
}
TR(slices) {
    float n = 6, i = floor(uv.x * n), up = fmod(i, 2.0f) < 1 ? 1.0f : -1.0f;
    float t = clamp(p * 1.45f - 0.45f * fabs(i - 2.5f) / 2.5f, 0.0f, 1.0f), e = soft(t), l = 0.12f * pow(bump(t), 2.0f);
    float4 c = 0;
    float j = hash2(uv * 917);
    for (int k = 0; k < 32; k++) {
        float y = uv.y + up * (e + l * ((k + j) / 32.0f - 0.5f));
        c += (y >= 0 && y <= 1) ? S(A, V2(uv.x, y)) : S(B, V2(uv.x, y - up));
    }
    float ed = frac1(uv.x * n);
    return c / 32 * (1 - 0.35f * bump(t) * exp(-min(ed, 1 - ed) * 25));
}
TR(slash) {
    float2 v = (uv - 0.5f) * V2(asp, 1), dir = normalize(V2(0.5f, -1.0f)), n = V2(-dir.y, dir.x);
    float d = dot(v, n), al = dot(v, dir), cut = smoothstep(0.0f, 0.22f, p), g = ease_in((p - 0.16f) / 0.84f) * 0.95f;
    float4 c;
    if (fabs(d) < g) c = S(B, zoomed(uv, 1.18f - 0.18f * ease_out(p))) * (1 - 0.5f * exp(-(g - fabs(d)) * 28) * (1 - p));
    else c = S(A, uv - sign(d) * (n * g + dir * g * 0.25f) / V2(asp, 1));
    float ln = step(al, mix(-0.75f, 0.75f, cut)) * (1 - smoothstep(0.2f, 0.5f, p));
    return c + ln * (exp(-fabs(fabs(d) - g) * 420) + 0.35f * exp(-fabs(fabs(d) - g) * 45));
}

// ---------- mem ----------
TR(water_ripple) {
    float2 v = (uv - 0.5f) * V2(asp, 1);
    float l = length(v) + 0.0001f, fr = p * 1.5f, a = bump(p);
    float w = sin((l - fr) * 46) * exp(-8 * fabs(l - fr)) * 0.06f * a;
    float2 q = uv + v / l * w / V2(asp, 1);
    return mix(S(B, q), S(A, q), smoothstep(-0.12f, 0.04f, l - fr + 0.14f)) + 1.8f * fmax(w, 0.0f);
}
TR(defocus) {
    float r = 0.045f * pow(bump(p), 1.3f), k = smoothstep(0.38f, 0.62f, p), w = 0, j = hash2(uv * 917);
    float4 c = 0;
    for (int i = 0; i < 96; i++) {
        float2 o = V2(cos(i * 2.39996f + j * 6.28f), sin(i * 2.39996f + j * 6.28f)) * sqrt((i + j) / 96.0f) * r / V2(asp, 1);
        float4 x = mix(S(A, uv + o), S(B, uv + o), k);
        float lum = dot(x, (float4)(0.3f, 0.6f, 0.1f, 0)), g = 1 + 5 * lum * lum * lum * min(1.0f, r * 60);
        c += x * g; w += g;
    }
    return c / w;
}
TR(push_layer) {
    float e = ease(p), x = uv.x - (1 - e);
    if (x >= 0) return S(B, V2(x, uv.y));
    return S(A, zoomed(V2(uv.x + 0.3f * e, uv.y), 1 - 0.06f * e)) * (1 - 0.5f * e) * (1 - 0.45f * exp(x * 16) * (1 - e));
}
TR(iris_glow) {
    float2 v = (uv - 0.5f) * V2(asp, 1);
    float d = length(v) - 0.68f * soft(p) * p - 0.04f * p;
    float4 c = mix(S(B, zoomed(uv, 1.25f - 0.25f * ease_out(p))), zoom_blur(A, uv, 1 + 0.2f * p, 0.1f * p), smoothstep(-0.004f, 0.004f, d));
    return c + (float4)(1.0f, 0.93f, 0.8f, 0) * (0.9f * exp(-fabs(d) * 130) + 0.3f * exp(-fabs(d) * 22)) * (1 - p) * smoothstep(0.0f, 0.1f, p);
}
TR(cross_warp) {
    float x = smoothstep(0.0f, 1.0f, p * 2 + uv.x - 1);
    return mix(S(A, (uv - 0.5f) * (1 - x) + 0.5f), S(B, (uv - 0.5f) * x + 0.5f), x);
}
