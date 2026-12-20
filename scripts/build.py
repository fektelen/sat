#!/usr/bin/env python3
"""Európai helyzetkép: kis műholdképek + átlátszó front-réteg.

Mit csinál (óránként fut, GitHub Actions):
 1. Letölti a DWD legfrissebb felszíni elemzését (színes), a Last-Modified időből megállapítja az
    érvényességi időt (00/06/12/18 UTC).
 2. Kiválasztja az ODP műholdképek közül az elemzés előtti 6 órát (óránként egy kép), a hiányzókat
    letölti, retro színezi, és két méretben (840 és 1680 px) WebP-be menti.
 3. A DWD képből kiszedi a frontokat és a T/H betűket, és a megtervezett (TV-s) stílusban átlátszó
    réteget rajzol (840 és 1680 px).
 4. Kiírja a meta.json-t, amiből az oldal összerakja a hurkot.
"""
import argparse, datetime as dt, email.utils, json, os, re, sys, time, urllib.request
from collections import deque
import cv2, numpy as np
from PIL import Image, ImageDraw, ImageFont
from skimage.morphology import skeletonize
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
ODP_DIR = 'https://odp.met.hu/weather/satellite/MSG/png/InfraCloud/'
DWD_URL = 'https://opendata.dwd.de/weather/charts/analysis/Z__C_EDZW_LATEST_tka01,ana_bwkman_dwdna_O_000000_000000_LATEST_WV12.png'
UA = 'sat-frames/1.0'
BW, BH = 1680, 957          # a közös vászon (a hurok nagy mérete)
SMALL_W = 840
HOURS_BACK, STEP_H = 6, 1   # a hurok hossza és lépése
MAX_GAP_MIN = 30            # ennyivel térhet el a keresett időponttól a választott kép
ATTRIB = 'HungaroMet Nonprofit Zrt. & Deutscher Wetterdienst, eigene Bearbeitung.'
NAP = ['HÉTFŐ', 'KEDD', 'SZERDA', 'CSÜTÖRTÖK', 'PÉNTEK', 'SZOMBAT', 'VASÁRNAP']
RESZ = {0: 'ÉJFÉL', 6: 'REGGEL', 12: 'DÉL', 18: 'ESTE'}
CAL = json.load(open(os.path.join(HERE, 'calib.json')))

def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=60) as r:
                return r.read(), r.headers
        except Exception as e:
            if i == tries - 1: raise
            time.sleep(3 * (i + 1))

# ---------------------------------------------------------------- idő
def valid_from_lastmod(h):
    lm = email.utils.parsedate_to_datetime(h['Last-Modified']).astimezone(dt.timezone.utc)
    return lm.replace(hour=lm.hour // 6 * 6, minute=0, second=0, microsecond=0)

def list_odp():
    html = get(ODP_DIR)[0].decode('utf8', 'replace')
    out = {}
    for m in re.finditer(r'href="(satellite_MSG-InfraCloud-(\d{8})_(\d{4})\.png)"', html):
        t = dt.datetime.strptime(m.group(2) + m.group(3), '%Y%m%d%H%M').replace(tzinfo=dt.timezone.utc)
        out[t] = m.group(1)
    return out

def pick_frames(avail, valid):
    res = []
    for k in range(HOURS_BACK // STEP_H + 1):
        target = valid - dt.timedelta(hours=HOURS_BACK) + dt.timedelta(hours=k * STEP_H)
        if not avail: break
        t = min(avail, key=lambda x: abs((x - target).total_seconds()))
        if abs((t - target).total_seconds()) <= MAX_GAP_MIN * 60 and t not in [r[1] for r in res]:
            res.append((target, t, avail[t]))
    return res

# ---------------------------------------------------------------- műholdkép
def retro(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(np.float32); h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    g = (h > 25) & (h < 75) & (s > 40)
    h[g] = 18 + (h[g] - 25) * 0.25; s[g] = np.clip(s[g] * 0.85, 0, 255); v[g] = np.clip(v[g] * 1.25 + 10, 0, 255)
    return cv2.cvtColor(np.stack([h, s, v], -1).clip(0, 255).astype(np.uint8), cv2.COLOR_HSV2BGR)

# ---------------------------------------------------------------- címkék (a képbe sütve)
FONT_BI = next((p for p in [os.path.join(ROOT, 'assets', 'DejaVuSans-BoldOblique.ttf'), '/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf', '/usr/share/fonts/dejavu/DejaVuSans-BoldOblique.ttf', '/usr/share/fonts/truetype/freefont/FreeSansBoldOblique.ttf'] if os.path.exists(p)), None)
FONT_B = next((p for p in [os.path.join(ROOT, 'assets', 'DejaVuSans-Bold.ttf'), '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', '/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf', '/usr/share/fonts/truetype/freefont/FreeSansBold.ttf'] if os.path.exists(p)), None)
PLATE = (226, 230, 238)
LBL_BLUE = (40, 62, 170)
LBL_GRAY = (230, 230, 232)          # a HungaroMet-logó szürke színe
LBL_SIZE = 30                      # az EUMETSAT-felirat betűmérete; a nap/napszak felirat ennek kétszerese
M = 17                             # a szélektől mért távolság: EUMETSAT-tábla (fent, jobbra), nap-felirat (lent, jobbra), forrás-tábla (lent); az alsó vonal a HungaroMet-logó alja (a 957 px magas képen y=940)
STYLE = '7'                        # a képek megjelenési változata: ha változik, a régi kész képeket újra elkészíti
SRC_TEXT = 'HungaroMet Nonprofit Zrt. & Deutscher Wetterdienst, eigene Bearbeitung.'
SRC_LEFT = 84                      # a bal alsó HungaroMet-logó mellett

def _plate(w, h, S, radius=9, alpha=255):
    im = Image.new('RGBA', (w * S, h * S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, w * S - 1, h * S - 1], radius=radius * S, fill=PLATE + (alpha,))
    d.rounded_rectangle([S, S, w * S - 1 - S, h * S - 1 - S], radius=max(radius - 1, 0) * S, outline=(255, 255, 255, min(alpha, 190)), width=S)
    return im

def pixel_text(text, font_path, half, fill, track=0, px=2):
    """pixeles (retro) felirat: fél méretben, élsimítás nélkül rajzolva, majd px-szeresére nagyítva (NEAREST); fill: (h,w,3) színmező vagy szín"""
    f = ImageFont.truetype(font_path, half); bb = f.getbbox(text)
    w = int(sum(f.getlength(c) + track for c in text) - track) + 2; h = bb[3] - bb[1] + 2
    m = Image.new('L', (w, h), 0); md = ImageDraw.Draw(m); x = 1
    for c in text: md.text((x, 1 - bb[1]), c, font=f, fill=255); x += f.getlength(c) + track
    a = np.asarray(m) > 110; out = np.zeros((h, w, 4), np.uint8)
    out[a, :3] = np.asarray(fill(h, w), np.uint8)[a] if callable(fill) else fill; out[a, 3] = 255
    return Image.fromarray(out, 'RGBA').resize((w * px, h * px), Image.NEAREST)

def source_badge(text=None, half=10, px=2):
    """forrásmegjelölés: doboz nélkül, pixeles felirat, a HungaroMet-logó szürke színével és sötét szegéllyel (mint a nap/napszak felirat)"""
    text = text or SRC_TEXT; f = ImageFont.truetype(FONT_B, half); sw = 1; bb = f.getbbox(text, stroke_width=sw)
    w = bb[2] - bb[0] + 2 * sw + 2; h = bb[3] - bb[1] + 2 * sw + 2; org = (sw + 1 - bb[0], sw + 1 - bb[1])
    mo = Image.new('L', (w, h), 0); ImageDraw.Draw(mo).text(org, text, font=f, fill=255, stroke_width=sw, stroke_fill=255)
    mf = Image.new('L', (w, h), 0); ImageDraw.Draw(mf).text(org, text, font=f, fill=255)
    o = np.asarray(mo) > 110; y = np.asarray(mf) > 110; a = np.zeros((h, w, 4), np.uint8)
    a[o] = (28, 22, 10, 255); a[y] = LBL_GRAY + (255,)
    im = Image.fromarray(a, 'RGBA').resize((w * px, h * px), Image.NEAREST)
    return im.crop(im.getchannel('A').getbbox())

def eumetsat_badge(text='EUMETSAT', width=None, S=3, bevel=4, track=1):
    """világosszürke, gombszerűen domború (lesarkított szélű) tábla, rajta kék, dőlt, félkövér, pixeles EUMETSAT-felirat"""
    grad = lambda h, w: np.dstack([np.linspace(a, b, h)[:, None] * np.ones((1, w)) for a, b in zip((58, 88, 214), (22, 36, 132))])
    t = pixel_text(text, FONT_BI, LBL_SIZE // 2, grad, track=track)
    w, h = width or t.width + 40, 46
    if t.width + 16 > w: print('FIGYELEM: a felirat nem fér ki a táblába:', text, t.width, w)
    im = _plate(w, h, S); W2, H2 = im.size; b = bevel * S
    pm = np.asarray(im.getchannel('A')) > 128                          # a tábla alakja
    def shift(m, dx, dy):
        o = np.zeros_like(m); o[max(dy, 0):H2 + min(dy, 0), max(dx, 0):W2 + min(dx, 0)] = m[max(-dy, 0):H2 - max(dy, 0), max(-dx, 0):W2 - max(dx, 0)]; return o
    light = pm & ~shift(pm, b, b); dark = pm & ~shift(pm, -b, -b)      # felső-bal világos, alsó-jobb sötét perem
    rim = np.zeros((H2, W2, 4), np.uint8); rim[dark] = (112, 126, 160, 235); rim[light] = (255, 255, 255, 245)
    im = Image.alpha_composite(im, Image.fromarray(rim, 'RGBA')).resize((w, h), Image.LANCZOS)
    im.alpha_composite(t, ((w - t.width) // 2, (h - t.height) // 2))
    a = np.asarray(im).copy(); a[..., 3] = (a[..., 3] * 0.95).astype(np.uint8)   # 95%-os fedés
    return Image.fromarray(a, 'RGBA')

def day_text(text, size=None, px=2):
    """sárga, sötét szegélyes, kissé pixeles (retro) felirat: fél méretben rajzolva, majd px-szeresére nagyítva (NEAREST)"""
    size = size or LBL_SIZE; f = ImageFont.truetype(FONT_BI, size); sw = 2
    bb = f.getbbox(text, stroke_width=sw); w = bb[2] - bb[0] + 2 * sw + 4; h = bb[3] - bb[1] + 2 * sw + 4; org = (sw + 2 - bb[0], sw + 2 - bb[1])
    mo = Image.new('L', (w, h), 0); ImageDraw.Draw(mo).text(org, text, font=f, fill=255, stroke_width=sw, stroke_fill=255)
    mf = Image.new('L', (w, h), 0); ImageDraw.Draw(mf).text(org, text, font=f, fill=255)
    o = np.asarray(mo) > 110; y = np.asarray(mf) > 110; a = np.zeros((h, w, 4), np.uint8)
    a[o] = (28, 22, 10, 255); a[y] = (255, 214, 40, 255)
    im = Image.fromarray(a, 'RGBA').resize((w * px, h * px), Image.NEAREST)
    return im.crop(im.getchannel('A').getbbox())

def paste_bgr(img, badge, x, y):
    a = np.asarray(badge, np.float32); al = a[..., 3:] / 255; h, w = al.shape[:2]
    img[y:y + h, x:x + w] = (img[y:y + h, x:x + w].astype(np.float32) * (1 - al) + a[..., :3][..., ::-1] * al).clip(0, 255).astype(np.uint8)

def patch(img, x0, y0, x1, y1):
    """felirat eltüntetése: a mellette lévő képsáv tükrözött másával pótoljuk, lágy (belső) szélekkel"""
    H, W = img.shape[:2]; h, w = y1 - y0, x1 - x0; up = y1 + h > H or y0 - h >= 0 and y0 > H // 2
    src = (img[y0 - h:y0, x0:x1] if up else img[y1:y1 + h, x0:x1])[::-1].astype(np.float32)
    ay = np.ones((h, 1), np.float32); ax = np.ones((1, w), np.float32); r = np.linspace(0, 1, 8)
    if y0 > 0: ay[:8, 0] = r
    if y1 < H: ay[-8:, 0] = r[::-1]
    if x0 > 0: ax[0, :8] = r
    if x1 < W: ax[0, -8:] = r[::-1]
    al = (ay * ax)[..., None]; img[y0:y1, x0:x1] = (src * al + img[y0:y1, x0:x1].astype(np.float32) * (1 - al)).astype(np.uint8)

def infra_badge():
    """bal felső tábla: "INFRA" (idő nélkül); ugyanakkora belső margóval, mint az EUMETSAT-tábla"""
    return eumetsat_badge('INFRA')

def stamp_base(img):
    """az ODP saját feliratainak (bal felső név, jobb felső időbélyeg, jobb alsó skála) eltüntetése + a saját táblák"""
    H, W = img.shape[:2]
    patch(img, 0, 0, 216, 38); patch(img, W - 312, 0, W, 40); patch(img, W - 772, H - 74, W, H)
    e = eumetsat_badge(); s = source_badge()
    paste_bgr(img, infra_badge(), M, M)
    paste_bgr(img, e, W - e.width - M, M); paste_bgr(img, s, SRC_LEFT, H - s.height - M); return img

def add_day_label(C, A, text):
    # a táblák az átfedő frontok fölé is kerülnek (az EUMETSAT- és forrás-tábla a hurok képein is rajta van); a nap felirat a jobb alsó sarokban
    W, H = C.shape[1], C.shape[0]; e = eumetsat_badge(); sb = source_badge(); dt_ = day_text(text)
    lay = Image.new('RGBA', (W, H), (0, 0, 0, 0)); lay.alpha_composite(e, (W - e.width - M, M))
    lay.alpha_composite(infra_badge(), (M, M))
    lay.alpha_composite(sb, (SRC_LEFT, H - sb.height - M))
    lay.alpha_composite(dt_, (W - dt_.width - M, H - dt_.height - M))
    la = np.array(lay).astype(np.float32); over(C, A, la[..., :3], la[..., 3] / 255)

def save_webp(arr, path, q=80):
    Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)).save(path, 'WEBP', quality=q, method=4)

ATTRIB_IMG = 'HungaroMet Nonprofit Zrt. & Deutscher Wetterdienst, eigene Bearbeitung'

def modern_base(img):
    """modern változat: az eredeti műholdkép, az ODP feliratai nélkül; bal alul fehér hivatkozás (a gombot és az órát az oldal rajzolja)"""
    H, W = img.shape[:2]
    patch(img, 0, 0, 216, 38); patch(img, W - 312, 0, W, 40); patch(img, W - 772, H - 74, W, H)
    pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)); d = ImageDraw.Draw(pil)
    d.text((SRC_LEFT, 927), ATTRIB_IMG, font=ImageFont.truetype(FONT_B, 15), fill=(255, 255, 255), anchor='lm')
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)

def process_frame(png_bytes, base):
    raw = cv2.imdecode(np.frombuffer(png_bytes, np.uint8), cv2.IMREAD_COLOR)
    if raw.shape[1] != BW: raw = cv2.resize(raw, (BW, BH), interpolation=cv2.INTER_AREA)
    small = lambda im: cv2.resize(im, (SMALL_W, round(SMALL_W * BH / BW)), interpolation=cv2.INTER_AREA)
    img = stamp_base(retro(raw.copy()))                     # retro változat (_l / _s)
    save_webp(img, base + '_l.webp', 80); save_webp(small(img), base + '_s.webp', 80)
    mod = modern_base(raw.copy())                           # modern változat (_ml / _ms)
    save_webp(mod, base + '_ml.webp', 80); save_webp(small(mod), base + '_ms.webp', 80)

# ---------------------------------------------------------------- frontok
def front_masks(col):
    b, g, r = [col[:, :, i].astype(int) for i in range(3)]
    M = {'cold': (b > 170) & (r < 90) & (g < 90), 'warm': (r > 170) & (g < 90) & (b < 90),
         'occ': (r > 190) & (b > 190) & (g > 90) & (g < 185)}
    out = {}
    for k, m in M.items():
        m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        keep = np.zeros_like(m)
        for i in range(1, n):
            if st[i, cv2.CC_STAT_AREA] > 600: keep[lab == i] = 1
        out[k] = keep
    return out

def trace(mask):
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask, 8); res = []
    for i in range(1, n):
        x, y, w, h, a = st[i]; pad = 10
        x0 = max(x - pad, 0); y0 = max(y - pad, 0); sub = (lab[y0:y + h + pad, x0:x + w + pad] == i)
        sk = skeletonize(sub); ys, xs = np.nonzero(sk)
        if len(ys) < 60: continue
        idx = {(a_, b_): k for k, (a_, b_) in enumerate(zip(ys, xs))}
        nb = [[idx[(yy + dy, xx + dx)] for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy or dx) and (yy + dy, xx + dx) in idx] for yy, xx in zip(ys, xs)]
        def bfs(s):
            d = {s: 0}; prev = {s: None}; q = deque([s])
            while q:
                u = q.popleft()
                for v in nb[u]:
                    if v not in d: d[v] = d[u] + 1; prev[v] = u; q.append(v)
            return max(d, key=d.get), prev
        a_, _ = bfs(0); b_, prev = bfs(a_)
        path = []; u = b_
        while u is not None: path.append(u); u = prev[u]
        P = np.array([[xs[k] + x0, ys[k] + y0] for k in path], float)
        if len(P) < 60: continue
        P[:, 0] = gaussian_filter1d(P[:, 0], 10, mode='nearest'); P[:, 1] = gaussian_filter1d(P[:, 1], 10, mode='nearest')
        T = np.gradient(P, axis=0); T /= np.linalg.norm(T, axis=1, keepdims=True) + 1e-9; N = np.stack([-T[:, 1], T[:, 0]], 1)
        sy, sx = np.nonzero(sub); S = np.stack([sx + x0, sy + y0], 1).astype(float)
        d, k = cKDTree(P).query(S); far = d > 9
        side = np.sign(np.sum(np.einsum('ij,ij->i', S[far] - P[k[far]], N[k[far]]))) or 1
        res.append((P, int(side)))
    return res

def find_letters(col):
    g = cv2.cvtColor(col, cv2.COLOR_BGR2GRAY); blk = ((g < 60) * 255).astype(np.uint8)
    out = {}
    for key in ('T', 'H'):
        t = cv2.imread(os.path.join(ROOT, 'assets', key + '.png'), cv2.IMREAD_GRAYSCALE); h, w = t.shape
        r = cv2.matchTemplate(blk, t, cv2.TM_CCOEFF_NORMED); ys, xs = np.where(r > 0.72); pts = []
        for yy, xx in sorted(zip(ys, xs), key=lambda p: -r[p]):
            if all(abs(xx - px) > 30 or abs(yy - py) > 30 for px, py in pts): pts.append((xx, yy))
        out[key] = [(x + w / 2, y + h / 2) for x, y in pts]
    return out

# ---------------------------------------------------------------- réteg (TV-s stílus, átlátszó RGBA)
SS = 4
FE = {'cold': ((165, 28, 10), (245, 120, 70)), 'warm': ((18, 22, 170), (70, 95, 250)), 'occ': ((135, 20, 115), (225, 100, 205))}  # BGR szél, közép
RED, BLUE = 'warm', 'cold'
HL_, SW, HW, LT = 34, 26, 58, 80
GS, ES = 3.5, 0.6

def resample(P, step):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    t = np.arange(0, d[-1], step); return np.stack([np.interp(t, d, P[:, 0]), np.interp(t, d, P[:, 1])], 1), d[-1]

def tangents(Q):
    T = np.gradient(Q, axis=0); return T / (np.linalg.norm(T, axis=1, keepdims=True) + 1e-9)

def shapes(kind, P, side):
    Q, L = resample(np.array(P), 2.0); T = tangents(Q); N = np.stack([-T[:, 1], T[:, 0]], 1) * side
    polys = []; tri = []
    for j, s in enumerate(np.arange(34, L - 34, 64)):
        i = int(s / 2.0); c = Q[i]; t = T[i]; n = N[i]
        shape = kind if kind != 'occ' else ('cold' if j % 2 == 0 else 'warm')
        if shape == 'cold':
            polys.append(np.array([c - t * 17, c + n * 34 + t * 5, c + t * 17])); tri.append((s, i))
        else:
            ang = np.linspace(0, np.pi, 20); polys.append(np.array([c + t * 18 * np.cos(a) + n * 18 * np.sin(a) * 1.25 for a in ang]))
    return Q, L, polys, tri, N

def arrow_poly(centre, d):
    pv = np.array([-d[1], d[0]]); tip = centre + d * LT / 2
    P = lambda u, v: tip + d * u + pv * v
    NK, TL, NT = SW * 0.36, SW * 0.72, 7
    return np.array([P(0, 0), P(-HL_, HW / 2), P(-HL_, NK), P(-LT, TL), P(-LT + NT, 0), P(-LT, -TL), P(-HL_, -NK), P(-HL_, -HW / 2)])

def over(C, A, col, a):
    """C: premultiplied szín (H,W,3), A: alfa (H,W); col: (3,) vagy (H,W,3); a: (H,W) 0..1"""
    a3 = a[..., None]
    C[:] = np.asarray(col, np.float32) * a3 + C * (1 - a3); A[:] = a + A * (1 - a)

def render_overlay(F, HL):
    H, W = BH, BW
    C = np.zeros((H, W, 3), np.float32); A = np.zeros((H, W), np.float32)
    down = lambda m: cv2.resize(m, (W, H), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    MK = {k: np.zeros((H * SS, W * SS), np.uint8) for k in FE}; info = []
    for kind, lst in F.items():
        for P, side in lst:
            Q, L, polys, tri, N = shapes(kind, P, side)
            m = np.zeros((H * SS, W * SS), np.uint8); cv2.polylines(m, [np.round(Q * SS).astype(np.int32)], False, 255, int(16 * SS), cv2.LINE_AA)
            for p in polys: cv2.fillPoly(m, [np.round(p * SS).astype(np.int32)], 255, cv2.LINE_AA)
            MK[kind] = np.maximum(MK[kind], m); info.append((kind, Q, L, tri, N, P))
    allq = {id(i[5]): i[1] for i in info}
    arrows = []
    inside = lambda p: 40 < p[0] < W - 40 and 70 < p[1] < H - 60
    OFF = 34 + 8 + HW / 2 + 8
    for kind, Q, L, tri, N, P in info:
        if kind == 'cold':
            v = [i for i, p in enumerate(Q) if inside(p)]
            if len(v) * 2.0 < 170: continue
            i = v[len(v) // 2]; n = N[i]; c = Q[i]
            arrows.append((arrow_poly(c - n * (30 + LT / 2), n), BLUE))
            arrows.append((arrow_poly(c + n * OFF, np.array([n[1], -n[0]])), RED))
        if kind == 'occ' and tri:
            oth = [q for k2, q in allq.items() if k2 != id(P)]
            if not oth: oth = [np.array([[1e9, 1e9]])]
            oth = np.vstack(oth)
            alone = all(np.min(np.linalg.norm(oth - e, axis=1)) > 60 for e in (Q[0], Q[-1]))
            if not alone: continue
            s_t = L / 3 if Q[0][1] > Q[-1][1] else 2 * L / 3
            s, i = min(tri, key=lambda a: abs(a[0] - s_t)); n = N[i]; c = Q[i]
            if inside(c): arrows.append((arrow_poly(c + n * OFF, np.array([n[1], -n[0]])), RED))
    # frontok
    for kind, m in MK.items():
        Mk = down(m); e, c = [np.array(v, np.float32) for v in FE[kind]]
        if Mk.max() == 0: continue
        gl = np.clip(cv2.GaussianBlur(Mk, (0, 0), GS) * 1.1, 0, 0.75); over(C, A, ((e + c) / 2)[::-1], gl)
        m2 = cv2.resize(m, (W * 2, H * 2), interpolation=cv2.INTER_AREA)
        dt_ = cv2.distanceTransform((m2 > 127).astype(np.uint8), cv2.DIST_L2, 5); dt_ = np.clip(dt_ / 16.0, 0, 1) ** 0.6
        fill = e[None, None, :] * (1 - dt_[..., None]) + c[None, None, :] * dt_[..., None]
        Fl = cv2.resize(fill, (W, H), interpolation=cv2.INTER_AREA)[..., ::-1]
        over(C, A, Fl, cv2.GaussianBlur(Mk, (0, 0), ES) * 0.85)
    # nyilak
    for P, kind in arrows:
        x0 = int(max(P[:, 0].min() - 50, 0)); x1 = int(min(P[:, 0].max() + 50, W)); y0 = int(max(P[:, 1].min() - 50, 0)); y1 = int(min(P[:, 1].max() + 50, H))
        if x1 <= x0 or y1 <= y0: continue
        sh = np.zeros(((y1 - y0) * SS, (x1 - x0) * SS), np.uint8)
        cv2.fillPoly(sh, [np.round((P - [x0, y0]) * SS).astype(np.int32)], 255, cv2.LINE_AA)
        white = cv2.dilate(sh, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(4 * SS) * 2 + 1,) * 2))
        dt_ = cv2.distanceTransform((sh > 127).astype(np.uint8), cv2.DIST_L2, 5); dt_ = np.clip(dt_ / (dt_.max() + 1e-6), 0, 1) ** 0.6
        e, c = [np.array(v, np.float32) for v in FE[kind]]
        fill = e[None, None, :] * (1 - dt_[..., None]) + c[None, None, :] * dt_[..., None]
        rs = lambda z: cv2.resize(z, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
        Mw = cv2.GaussianBlur(rs(white).astype(np.float32) / 255, (0, 0), ES); Mf = cv2.GaussianBlur(rs(sh).astype(np.float32) / 255, (0, 0), ES)
        Fl = rs(fill)[..., ::-1]
        Cv, Av = C[y0:y1, x0:x1], A[y0:y1, x0:x1]
        over(Cv, Av, ((e + c) / 2)[::-1], np.clip(cv2.GaussianBlur(Mw, (0, 0), GS) * 1.1, 0, 0.8))
        over(Cv, Av, np.array([255, 255, 255], np.float32), Mw * 0.92)
        over(Cv, Av, Fl, Mf)
    # pixeles A (alacsony) és M (magas) betűk
    PX = 3
    try: font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 30)
    except Exception: font = ImageFont.load_default()
    lay = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    for ch, key, colr in (('A', 'T', (225, 35, 35, 255)), ('M', 'H', (35, 70, 215, 255))):
        sm = Image.new('RGBA', (32, 32), (0, 0, 0, 0)); ImageDraw.Draw(sm).text((16, 16), ch, font=font, fill=colr, anchor='mm', stroke_width=2, stroke_fill=(255, 255, 255, 255))
        a_ = np.array(sm); a_[..., 3] = np.where(a_[..., 3] > 110, 255, 0); im = Image.fromarray(a_).resize((32 * PX, 32 * PX), Image.NEAREST)
        for x, y in HL.get(key, []):
            if 40 < x < W - 40 and 60 < y < H - 60: lay.alpha_composite(im, (int(x - 16 * PX), int(y - 16 * PX)))
    la = np.array(lay).astype(np.float32); over(C, A, la[..., :3], la[..., 3] / 255)
    return C, A

def save_overlay(C, A, path, width):
    if width != C.shape[1]:
        h = round(C.shape[0] * width / C.shape[1])
        C = cv2.resize(C, (width, h), interpolation=cv2.INTER_AREA); A = cv2.resize(A, (width, h), interpolation=cv2.INTER_AREA)
    rgb = np.where(A[..., None] > 1e-4, C / np.maximum(A[..., None], 1e-4), 0).clip(0, 255)
    Image.fromarray(np.dstack([rgb, A * 255]).astype(np.uint8), 'RGBA').save(path, 'WEBP', quality=90, method=4)

def build_fronts(dwd_png):
    col = cv2.imdecode(np.frombuffer(dwd_png, np.uint8), cv2.IMREAD_COLOR)
    r = col.shape[1] / CAL['dwd_size'][0]
    W = np.array(CAL['W']) * r; Wi = cv2.invertAffineTransform(W)
    tosat = lambda p: np.asarray(p, float) @ Wi[:, :2].T + Wi[:, 2]
    masks = front_masks(col)
    F = {k: [(tosat(P), side) for P, side in trace(m)] for k, m in masks.items()}
    HL = {k: [tosat(p) for p in v] for k, v in find_letters(col).items()}
    return F, HL

# ---------------------------------------------------------------- főprogram
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--site', default=os.path.join(ROOT, 'site'))
    ap.add_argument('--local-sat'); ap.add_argument('--local-dwd'); ap.add_argument('--valid'); ap.add_argument('--local-time')
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args()
    site = a.site; os.makedirs(os.path.join(site, 'frames'), exist_ok=True)
    meta_p = os.path.join(site, 'meta.json'); old = json.load(open(meta_p)) if os.path.exists(meta_p) else {}
    if old.get('style') != STYLE:      # új megjelenés: a régi (feliratok nélküli) kész képek törlése
        for f in os.listdir(os.path.join(site, 'frames')): os.remove(os.path.join(site, 'frames', f))
        a.force = True

    if a.local_dwd: dwd, hdr = open(a.local_dwd, 'rb').read(), None
    else: dwd, hdr = get(DWD_URL)
    valid = dt.datetime.fromisoformat(a.valid.replace('Z', '+00:00')) if a.valid else valid_from_lastmod(hdr)
    stamp = valid.strftime('%Y%m%d%H')
    print('Elemzés érvényessége:', valid.isoformat())

    frames = []
    if a.local_sat:
        sat = open(a.local_sat, 'rb').read(); fr = [(valid - dt.timedelta(hours=HOURS_BACK) + dt.timedelta(hours=k * STEP_H), valid, 'local') for k in range(HOURS_BACK // STEP_H + 1)]
        fr = [fr[-1]]
        if a.local_time: fr = [(fr[0][0], dt.datetime.fromisoformat(a.local_time.replace('Z', '+00:00')), 'local')]
        avail = {}
    else:
        avail = list_odp(); fr = pick_frames(avail, valid)
    if not fr: print('Nincs használható műholdkép'); sys.exit(1)
    for target, t, name in fr:
        base = os.path.join(site, 'frames', t.strftime('%Y%m%d%H%M'))
        if not all(os.path.exists(base + x + '.webp') for x in ('_s', '_l', '_ms', '_ml')):
            png = sat if a.local_sat else get(ODP_DIR + name)[0]
            process_frame(png, base); print('Új kép:', name)
        frames.append({'t': t.strftime('%Y-%m-%dT%H:%MZ'), 's': 'frames/%s_s.webp' % t.strftime('%Y%m%d%H%M'), 'l': 'frames/%s_l.webp' % t.strftime('%Y%m%d%H%M'),
                       'ms': 'frames/%s_ms.webp' % t.strftime('%Y%m%d%H%M'), 'ml': 'frames/%s_ml.webp' % t.strftime('%Y%m%d%H%M')})
    keep = {os.path.basename(f[k]) for f in frames for k in ('s', 'l', 'ms', 'ml')}
    for f in os.listdir(os.path.join(site, 'frames')):
        if f not in keep: os.remove(os.path.join(site, 'frames', f))

    ov = {'s': 'overlay_%s_s.webp' % stamp, 'l': 'overlay_%s_l.webp' % stamp}
    ovm = {'s': 'overlay_%s_ms.webp' % stamp, 'l': 'overlay_%s_ml.webp' % stamp}   # modern: csak a frontok, feliratok nélkül
    if a.force or old.get('analysis') != valid.strftime('%Y-%m-%dT%H:%MZ') or not os.path.exists(os.path.join(site, ov['l'])) or not os.path.exists(os.path.join(site, ovm['l'])):
        F, HL = build_fronts(dwd); C, A = render_overlay(F, HL)
        for f in os.listdir(site):
            if f.startswith('overlay_') and f not in list(ov.values()) + list(ovm.values()): os.remove(os.path.join(site, f))
        save_overlay(C, A, os.path.join(site, ovm['l']), BW); save_overlay(C, A, os.path.join(site, ovm['s']), SMALL_W)
        add_day_label(C, A, '%s %s' % (NAP[valid.weekday()], RESZ[valid.hour]))
        save_overlay(C, A, os.path.join(site, ov['l']), BW); save_overlay(C, A, os.path.join(site, ov['s']), SMALL_W)
        print('Front-réteg kész:', {k: len(v) for k, v in F.items()})
    meta = {'analysis': valid.strftime('%Y-%m-%dT%H:%MZ'), 'label': '%s %s' % (NAP[valid.weekday()], RESZ[valid.hour]),
            'frames': frames, 'overlay': ov, 'overlayM': ovm, 'size': {'s': [SMALL_W, round(SMALL_W * BH / BW)], 'l': [BW, BH]},
            'attribution': ATTRIB, 'style': STYLE, 'updated': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')}
    json.dump(meta, open(meta_p, 'w'), ensure_ascii=False, indent=1); print('Kész.')

if __name__ == '__main__':
    main()
