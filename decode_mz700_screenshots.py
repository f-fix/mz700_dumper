#!/usr/bin/env python3
import argparse
import hashlib
import math
import os
import struct
import zlib

COLS, ROWS, CHAR_W, CHAR_H = 40, 25, 8, 8
INNER_COLS = 38


def _unfilter_scanlines(raw, idx, w, h, bpp, bit_depth):
    stride = (w * bpp * bit_depth + 7) // 8
    fstep = max(1, (bpp * bit_depth + 7) // 8)
    prev = bytearray(stride)
    rows_raw = [None] * h
    for y in range(h):
        ftype = raw[idx]
        idx += 1
        row = bytearray(raw[idx:idx + stride])
        idx += stride
        if ftype == 0:
            pass
        elif ftype == 1:
            for i in range(fstep, stride):
                row[i] = (row[i] + row[i - fstep]) & 0xFF
        elif ftype == 2:
            if any(prev):
                for i in range(stride):
                    row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(fstep):
                row[i] = (row[i] + (prev[i] >> 1)) & 0xFF
            for i in range(fstep, stride):
                row[i] = (row[i] + ((row[i - fstep] + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            if any(row) or any(prev):
                for i in range(fstep):
                    row[i] = (row[i] + prev[i]) & 0xFF
                for i in range(fstep, stride):
                    a = row[i - fstep]
                    b = prev[i]
                    c = prev[i - fstep]
                    pa = b - c
                    if pa < 0:
                        pa = -pa
                    pb = a - c
                    if pb < 0:
                        pb = -pb
                    pc = a + b - c - c
                    if pc < 0:
                        pc = -pc
                    if pa <= pb and pa <= pc:
                        pr = a
                    elif pb <= pc:
                        pr = b
                    else:
                        pr = c
                    row[i] = (row[i] + pr) & 0xFF
        rows_raw[y] = row
        prev = row
    return rows_raw, idx


class LazyPngLuma:
    """Pure-Python PNG reader with lazy Rec.601 luminance conversion."""
    def __init__(self, path):
        with open(path, 'rb') as f:
            data = f.read()
        if data[:8] != b'\x89PNG\r\n\x1a\n':
            raise ValueError(f"{path} is not a valid PNG file")
        pos, idat, palette = 8, bytearray(), None
        w = h = bit_depth = color_type = interlace = 0
        while pos < len(data):
            length, ctype = struct.unpack('>I4s', data[pos:pos + 8])
            chunk = data[pos + 8:pos + 8 + length]
            pos += 12 + length
            if ctype == b'IHDR':
                w, h, bit_depth, color_type, _, _, interlace = struct.unpack('>IIBBBBB', chunk)
            elif ctype == b'PLTE':
                palette = chunk
            elif ctype == b'IDAT':
                idat.extend(chunk)
            elif ctype == b'IEND':
                break
        self.w = w
        self.h = h
        self.bit_depth = bit_depth
        self.color_type = color_type
        self.palette = palette
        self.channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
        raw = zlib.decompress(bytes(idat))
        self._cache = {}

        if interlace == 0:
            self._rows_raw, _ = _unfilter_scanlines(raw, 0, w, h, self.channels, bit_depth)
            self._interlaced = False
        else:
            self._interlaced = True
            self._rows_raw = self._decode_adam7(raw, w, h)

    def _decode_adam7(self, raw, w, h):
        passes = [
            (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8),
            (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2),
        ]
        out = [bytearray(w) for _ in range(h)]
        idx = 0
        for x0, y0, dx, dy in passes:
            pw = (w - x0 + dx - 1) // dx
            ph = (h - y0 + dy - 1) // dy
            if pw <= 0 or ph <= 0:
                continue
            sub_rows, idx = _unfilter_scanlines(raw, idx, pw, ph, self.channels, self.bit_depth)
            for sy in range(ph):
                luma = self._row_to_luma(sub_rows[sy], pw)
                dy_row = out[y0 + sy * dy]
                for sx in range(pw):
                    dy_row[x0 + sx * dx] = luma[sx]
        return out

    def _row_to_luma(self, row, w):
        ct = self.color_type
        bd = self.bit_depth
        ch = self.channels
        pal = self.palette
        if bd == 8:
            if ct == 3 and pal is not None:
                return bytes((77 * pal[b * 3] + 150 * pal[b * 3 + 1] + 29 * pal[b * 3 + 2]) >> 8 for b in row)
            elif ch >= 3:
                if not any(row):
                    return bytes(w)
                r = row[0::ch]
                g = row[1::ch]
                b = row[2::ch]
                return bytes((77 * rv + 150 * gv + 29 * bv) >> 8 for rv, gv, bv in zip(r, g, b))
            else:
                return bytes(row[0::ch])
        elif bd == 16:
            if ch >= 3:
                r = row[0::2 * ch]
                g = row[2::2 * ch]
                b = row[4::2 * ch]
                return bytes((77 * rv + 150 * gv + 29 * bv) >> 8 for rv, gv, bv in zip(r, g, b))
            else:
                return bytes(row[0::2 * ch])
        else:
            mask = (1 << bd) - 1
            vals = bytearray(w)
            scale = 255 // mask if ct != 3 else 1
            ppb = 8 // bd
            for x in range(w):
                byte_val = row[x // ppb]
                shift = 8 - bd * ((x % ppb) + 1)
                idx_v = (byte_val >> shift) & mask
                if ct == 3 and pal is not None:
                    vals[x] = (77 * pal[idx_v * 3] + 150 * pal[idx_v * 3 + 1] + 29 * pal[idx_v * 3 + 2]) >> 8
                else:
                    vals[x] = idx_v * scale
            return bytes(vals)

    def row(self, y):
        res = self._cache.get(y)
        if res is not None:
            return res
        res = self._rows_raw[y] if self._interlaced else self._row_to_luma(self._rows_raw[y], self.w)
        self._cache[y] = res
        return res

    def row_sample(self, y, step_x):
        if y in self._cache or self._interlaced or self.bit_depth != 8:
            return self.row(y)[0:self.w:step_x]
        raw_row = self._rows_raw[y]
        ch = self.channels
        ct = self.color_type
        pal = self.palette
        if ct == 3 and pal is not None:
            return bytes((77 * pal[b * 3] + 150 * pal[b * 3 + 1] + 29 * pal[b * 3 + 2]) >> 8
                         for b in raw_row[0:self.w:step_x])
        if ch >= 3:
            if not any(raw_row):
                return bytes((self.w + step_x - 1) // step_x)
            stride_x = ch * step_x
            r = raw_row[0::stride_x]
            g = raw_row[1::stride_x]
            b = raw_row[2::stride_x]
            return bytes((77 * rv + 150 * gv + 29 * bv) >> 8 for rv, gv, bv in zip(r, g, b))
        return bytes(raw_row[0::ch * step_x])


def lin_fit(xs, ys):
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) * (x - mx) for x in xs)
    if den <= 1e-12:
        return 0.0, my
    slp = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    icp = my - slp * mx
    return slp, icp


def robust_lin_fit(xs, ys):
    slp, icp = lin_fit(xs, ys)
    res = sorted(abs(y - (slp * x + icp)) for x, y in zip(xs, ys))
    mad = max(0.15, res[len(res) // 2] * 3.0)
    in_x = [x for x, y in zip(xs, ys) if abs(y - (slp * x + icp)) <= mad]
    in_y = [y for x, y in zip(xs, ys) if abs(y - (slp * x + icp)) <= mad]
    if len(in_x) >= max(10, len(xs) // 2):
        return lin_fit(in_x, in_y)
    return slp, icp


def median(vals):
    s = sorted(vals)
    n = len(s)
    if n == 0:
        return 0.0
    if n & 1:
        return float(s[n >> 1])
    return 0.5 * (s[(n >> 1) - 1] + s[n >> 1])


def analyze_screen(path):
    png = LazyPngLuma(path)
    w, h = png.w, png.h

    step_y = max(1, h // 100)
    step_x = max(1, w // 80)
    samples = []
    for y in range(0, h, step_y):
        samples.extend(png.row_sample(y, step_x))
    samples.sort()
    p_lo = float(samples[max(0, int(0.05 * len(samples)))])
    p_hi = float(samples[min(len(samples) - 1, int(0.995 * len(samples)))])
    mid = 0.5 * (p_lo + p_hi)

    # Coarse active y detection using subsampled x (fast!)
    probe_step = max(1, w // 160)
    min_bright_probes = max(4, (w // probe_step) // 64)
    y_step_c = max(1, h // 120)
    rough_ys = []
    for y in range(0, h, y_step_c):
        r = png.row_sample(y, probe_step)
        if sum(1 for v in r if v > mid) >= min_bright_probes:
            rough_ys.append(y)
    if not rough_ys:
        raise ValueError(f"Could not locate active MZ-700 screen region in {path}")
    y0_r = max(0, rough_ys[0] - y_step_c - max(2, h // 100))
    y1_r = min(h, rough_ys[-1] + y_step_c + max(2, h // 100) + 1)

    lx_list, rx_list = [], []
    need = 1 if w <= 340 else 2
    for frac_y in (0.2, 0.35, 0.5, 0.65, 0.8):
        yt = min(h - 1, max(0, int(rough_ys[0] + frac_y * (rough_ys[-1] - rough_ys[0]))))
        rt = png.row(yt)
        lx = None
        for x in range(w - need + 1):
            if rt[x] > mid and (need == 1 or rt[x + 1] > mid):
                lx = x
                break
        rx = None
        for x in range(w - 1, need - 2, -1):
            if rt[x] > mid and (need == 1 or rt[x - 1] > mid):
                rx = x
                break
        if lx is not None and rx is not None and rx > lx:
            lx_list.append(lx)
            rx_list.append(rx)
    lx0 = int(median(lx_list))
    rx1 = int(median(rx_list))
    pw = max(1, (rx1 - lx0) // 80)
    lx_in = min(w - 1, lx0 + pw)
    rx_in = max(0, rx1 - pw)

    def probe_val(y, x):
        if y in png._cache or png._interlaced or png.bit_depth != 8:
            return png.row(y)[x]
        raw_row = png._rows_raw[y]
        ch = png.channels
        if png.color_type == 3 and png.palette is not None:
            b = raw_row[x]
            return (77 * png.palette[b * 3] + 150 * png.palette[b * 3 + 1] + 29 * png.palette[b * 3 + 2]) >> 8
        if ch >= 3:
            p = x * ch
            return (77 * raw_row[p] + 150 * raw_row[p + 1] + 29 * raw_row[p + 2]) >> 8
        return raw_row[x * ch]

    def find_y_edges(x_probe):
        if probe_val(0, x_probe) > mid:
            top_y = 0.0
        else:
            top_y = float(rough_ys[0])
            for y in range(max(1, y0_r), min(h, rough_ys[0] + y_step_c + max(10, h // 40))):
                v = probe_val(y, x_probe)
                if v > mid:
                    vp = probe_val(y - 1, x_probe)
                    top_y = (y - 1) + (mid - vp) / (v - vp) if v != vp else float(y)
                    break
        if probe_val(h - 1, x_probe) > mid:
            bot_y = float(h)
        else:
            bot_y = float(rough_ys[-1] + 1)
            for y in range(min(h - 2, y1_r - 1), max(-1, rough_ys[-1] - y_step_c - max(10, h // 40)), -1):
                v = probe_val(y, x_probe)
                if v > mid:
                    vn = probe_val(y + 1, x_probe)
                    bot_y = y + (v - mid) / (v - vn) if v != vn else float(y + 1)
                    break
        return top_y, bot_y

    top_l, bot_l = find_y_edges(lx_in)
    top_r, bot_r = find_y_edges(rx_in)
    top_y = 0.5 * (top_l + top_r)
    bot_y = 0.5 * (bot_l + bot_r)
    ch = bot_y - top_y
    tilted = (abs(top_l - top_r) > 1.0) or (abs(bot_l - bot_r) > 1.0)

    scanline_h = ch / (ROWS * CHAR_H)
    rad_y = max(0, int(0.25 * scanline_h))
    ys_l, ys_r = [], []
    for s_idx in range(ROWS * CHAR_H):
        if tilted:
            yl = max(0, min(h - 1, int(math.floor(top_l + (s_idx + 0.5) * (bot_l - top_l) / (ROWS * CHAR_H)))))
            yr = max(0, min(h - 1, int(math.floor(top_r + (s_idx + 0.5) * (bot_r - top_r) / (ROWS * CHAR_H)))))
            ys_l.append(yl)
            ys_r.append(yr)
        else:
            y_nom = max(0, min(h - 1, int(math.floor(top_y + (s_idx + 0.5) * ch / (ROWS * CHAR_H)))))
            if rad_y >= 1:
                v_nom = probe_val(y_nom, lx_in) + probe_val(y_nom, rx_in)
                best_y = y_nom
                best_v = v_nom * 1.08
                for yy in sorted(range(max(0, y_nom - rad_y), min(h, y_nom + rad_y + 1)), key=lambda yv: abs(yv - y_nom)):
                    if yy == y_nom:
                        continue
                    sc_v = probe_val(yy, lx_in) + probe_val(yy, rx_in)
                    if sc_v > best_v:
                        best_v = sc_v
                        best_y = yy
                y_nom = best_y
            ys_l.append(y_nom)
            ys_r.append(y_nom)

    white_vals = [probe_val(ys_l[s], lx_in) for s in range(0, 200, 4)] + \
                 [probe_val(ys_r[s], rx_in) for s in range(0, 200, 4)]
    white = median(white_vals)
    dark_vals = []
    if lx0 >= 16:
        for s in range(0, 200, 8):
            dark_vals.extend(png.row(ys_l[s])[0:lx0 - 8:max(1, (lx0 - 8) // 8)])
    if len(dark_vals) < 40:
        for s in range(0, 200, 8):
            r = png.row(ys_l[s])
            dark_vals.extend(r[lx_in:rx_in:max(1, (rx_in - lx_in) // 32)])
    dark_vals.sort()
    black = float(dark_vals[max(0, int(0.05 * len(dark_vals)))])
    if white - black < 20.0:
        black, white = 0.0, 255.0

    scale = 1.0 / (white - black)
    norm_rows = []
    if not tilted:
        for y in ys_l:
            r = png.row(y)
            norm_rows.append([0.0 if v <= black else (1.0 if v >= white else (v - black) * scale) for v in r])
    else:
        span_x = max(1, rx1 - lx0)
        for s_idx in range(ROWS * CHAR_H):
            yl, yr = ys_l[s_idx], ys_r[s_idx]
            if yl == yr:
                r = png.row(yl)
                norm_rows.append([0.0 if v <= black else (1.0 if v >= white else (v - black) * scale) for v in r])
            else:
                out_r = [0.0] * w
                for x in range(w):
                    t = max(0.0, min(1.0, (x - lx0) / span_x))
                    yy = yl + t * (yr - yl)
                    y_i = int(yy)
                    fy = yy - y_i
                    y_i2 = min(h - 1, y_i + 1)
                    v = png.row(y_i)[x] * (1.0 - fy) + png.row(y_i2)[x] * fy
                    out_r[x] = 0.0 if v <= black else (1.0 if v >= white else (v - black) * scale)
                norm_rows.append(out_r)

    search_pad = max(12, int(0.05 * (rx1 - lx0)))
    x_l_min = max(0, lx0 - search_pad)
    x_l_max = min(w, lx_in + search_pad)
    x_r_min = max(0, rx_in - search_pad)
    x_r_max = min(w - 1, rx1 + search_pad)
    need_edge = 1 if w <= 340 else 2

    ls, rs = [], []
    clipped_l = False
    clipped_r = False
    for row in norm_rows:
        if row[0] > 0.5:
            clipped_l = True
            sl = -0.5
        else:
            lx = lx0
            for x in range(x_l_min, x_l_max - need_edge + 1):
                if row[x] > 0.5 and (need_edge == 1 or row[x + 1] > 0.5):
                    lx = x
                    break
            sl = (lx - 1) + (0.5 - row[lx - 1]) / (row[lx] - row[lx - 1]) if lx > 0 and row[lx] != row[lx - 1] else float(lx)

        if row[w - 1] > 0.5:
            clipped_r = True
            sr = w - 0.5
        else:
            rx = rx1
            for x in range(x_r_max, x_r_min + need_edge - 2, -1):
                if row[x] > 0.5 and (need_edge == 1 or row[x - 1] > 0.5):
                    rx = x
                    break
            sr = rx + (row[rx] - 0.5) / (row[rx] - row[rx + 1]) if rx + 1 < w and row[rx] != row[rx + 1] else float(rx + 1)

        ls.append(sl)
        rs.append(sr)

    idx_list = list(range(200))
    slp_l, icp_l = robust_lin_fit(idx_list, ls)
    slp_r, icp_r = robust_lin_fit(idx_list, rs)
    fit_l = [slp_l * i + icp_l for i in idx_list]
    fit_r = [slp_r * i + icp_r for i in idx_list]

    jit = sorted(abs(ls[i] - fit_l[i]) for i in idx_list)
    if jit[len(jit) // 2] > 0.25 and not clipped_l:
        x_l = ls
    else:
        x_l = fit_l

    return {
        'path': path,
        'w': w, 'h': h,
        'top_y': top_y, 'bot_y': bot_y,
        'norm_rows': norm_rows,
        'x_l': x_l, 'fit_l': fit_l, 'fit_r': fit_r,
        'ls': ls, 'rs': rs,
        'clipped_l': clipped_l, 'clipped_r': clipped_r,
        'black': black, 'white': white,
    }


def extract_clean_steps(screens):
    s_approx = median([fr[100] - fl[100] for sc in screens for fl, fr in [(sc['fit_l'], sc['fit_r'])]]) / 320.0
    r_spans = []
    per_scr_sb = []

    for sc in screens:
        scr_spans = []
        rows = sc['norm_rows']
        x_l = sc['x_l']
        fit_r = sc['fit_r']
        w = sc['w']
        for s_idx in range(200):
            row = rows[s_idx]
            xl = x_l[s_idx]
            xr = fit_r[s_idx]

            vals_r = []
            for k in range(305, 310):
                xi = int(round(xl + k * s_approx))
                if 0 <= xi < w:
                    vals_r.append(row[xi])
            if len(vals_r) == 5 and (sum(vals_r) / 5.0) < 0.08 and max(vals_r) < 0.20:
                x_in = min(w - 1, int(xr - 3.5 * s_approx))
                rx = x_in
                while rx > 0 and row[rx] >= 0.5:
                    rx -= 1
                rx += 1
                if 0 < rx < w and row[rx] != row[rx - 1]:
                    sr = (rx - 1) + (0.5 - row[rx - 1]) / (row[rx] - row[rx - 1])
                    sl = sc['ls'][s_idx]
                    span = (sr - sl) / 312.0
                    scr_spans.append(span)
                    r_spans.append(span)
        per_scr_sb.append(median(scr_spans) if len(scr_spans) >= 8 else None)

    global_sb = median(r_spans) if r_spans else s_approx
    scr_sbs = []
    for sb in per_scr_sb:
        if sb is not None and abs(sb - global_sb) > 0.0015 * global_sb:
            scr_sbs.append(sb)
        else:
            scr_sbs.append(global_sb)
    return global_sb, scr_sbs


def nelder_mead(fn, x0, steps, max_iter=200, tol=1e-7):
    n = len(x0)
    simplex = [list(x0)]
    for i in range(n):
        pt = list(x0)
        pt[i] += steps[i]
        simplex.append(pt)
    fvals = [fn(p) for p in simplex]

    for _ in range(max_iter):
        order = sorted(range(n + 1), key=lambda k: fvals[k])
        simplex = [simplex[k] for k in order]
        fvals = [fvals[k] for k in order]
        if fvals[-1] - fvals[0] < tol and max(abs(simplex[-1][i] - simplex[0][i]) for i in range(n)) < 1e-4:
            break
        cent = [sum(simplex[k][i] for k in range(n)) / n for i in range(n)]
        xr = [cent[i] + (cent[i] - simplex[-1][i]) for i in range(n)]
        fr = fn(xr)
        if fvals[0] <= fr < fvals[-2]:
            simplex[-1], fvals[-1] = xr, fr
            continue
        if fr < fvals[0]:
            xe = [cent[i] + 2.0 * (xr[i] - cent[i]) for i in range(n)]
            fe = fn(xe)
            simplex[-1], fvals[-1] = (xe, fe) if fe < fr else (xr, fr)
            continue
        xc = [cent[i] + 0.5 * (simplex[-1][i] - cent[i]) for i in range(n)]
        fc = fn(xc)
        if fc < fvals[-1]:
            simplex[-1], fvals[-1] = xc, fc
            continue
        for k in range(1, n + 1):
            simplex[k] = [simplex[0][i] + 0.5 * (simplex[k][i] - simplex[0][i]) for i in range(n)]
            fvals[k] = fn(simplex[k])
    best = min(range(n + 1), key=lambda k: fvals[k])
    return simplex[best], fvals[best]


def build_mz_kernel(dx_mz, sig_mz, tau_mz, sub=8):
    t_hr = [(i - 5 * sub) / sub for i in range(11 * sub)]
    box = [1.0 if (dx_mz <= t < dx_mz + 1.0) else 0.0 for t in t_hr]
    if tau_mz > 0.005:
        alpha = 1.0 - math.exp(-1.0 / (tau_mz * sub))
        y = 0.0
        for i in range(len(box)):
            y = y + alpha * (box[i] - y)
            box[i] = y
    if sig_mz > 0.005:
        rad = min(4 * sub, int(4.0 * sig_mz * sub) + 1)
        ker = [math.exp(-0.5 * ((k / sub) / sig_mz) ** 2) for k in range(-rad, rad + 1)]
        ksum = sum(ker)
        ker = [v / ksum for v in ker]
        n = len(box)
        conv = [0.0] * n
        for i in range(n):
            acc = 0.0
            for k in range(-rad, rad + 1):
                j = i - k
                if 0 <= j < n:
                    acc += box[j] * ker[k + rad]
            conv[i] = acc
        box = conv
    return t_hr, box


def interp_linear(xs, t0, dt, ys):
    n = len(ys)
    pos = (xs - t0) / dt
    if pos <= 0.0 or pos >= n - 1:
        return 0.0
    i = int(pos)
    f = pos - i
    return ys[i] * (1.0 - f) + ys[i + 1] * f


def resample_screen(sc, s_b, M=4):
    rows = sc['norm_rows']
    x_l = sc['x_l']
    w = sc['w']
    out = []
    n_s = 320 * M
    inv_m = s_b / M
    for s_idx in range(200):
        row = rows[s_idx]
        xl = x_l[s_idx]
        rr = [0.0] * n_s
        for m in range(n_s):
            xf = xl + m * inv_m
            if xf <= 0.0:
                rr[m] = row[0]
            elif xf >= w - 1:
                rr[m] = row[w - 1]
            else:
                xi = int(xf)
                f = xf - xi
                rr[m] = row[xi] * (1.0 - f) + row[xi + 1] * f
        out.append(rr)
    return out


def build_pred_32(dx_mz, sig_mz, tau_mz, gamma, amp, M=4):
    t_hr, box = build_mz_kernel(dx_mz, sig_mz, tau_mz, sub=8)
    t0 = t_hr[0]
    dt = t_hr[1] - t_hr[0]
    offs = [0.25, 0.50, 0.75, 1.00] if M == 4 else [(k + 0.5) / M for k in range(M)]
    K = [[interp_linear(off - k, t0, dt, box) for off in offs] for k in (-2, -1, 0, 1, 2)]
    inv_g = 1.0 / gamma
    pred = []
    for p in range(32):
        bits = ((p >> 4) & 1, (p >> 3) & 1, (p >> 2) & 1, (p >> 1) & 1, p & 1)
        vec = []
        norm2 = 0.0
        for m in range(M):
            lin = 0.0
            for idx_b, bval in enumerate(bits):
                if bval:
                    lin += K[idx_b][m]
            val = amp * lin
            pv = 0.0 if val <= 0.0 else (1.0 if val >= 1.0 else val ** inv_g)
            vec.append(pv)
            norm2 += pv * pv
        pred.append((vec, norm2))
    return pred, t_hr, box


def viterbi_screen(res_rows, pred_32, M=4):
    N = 306
    p0s = [p[0][0] for p in pred_32]
    p1s = [p[0][1] for p in pred_32]
    p2s = [p[0][2] for p in pred_32]
    p3s = [p[0][3] for p in pred_32]
    pn2 = [p[1] for p in pred_32]
    INF = 1e18
    out_bits = []
    for row in res_rows:
        cost = [INF] * 16
        cost[15] = 0.0
        bp = [None] * N
        for idx_j in range(N):
            base = (6 + idx_j) * M + 1
            a0 = -2.0 * row[base]
            a1 = -2.0 * row[base + 1]
            a2 = -2.0 * row[base + 2]
            a3 = -2.0 * row[base + 3]
            pc = [pn2[k] + a0 * p0s[k] + a1 * p1s[k] + a2 * p2s[k] + a3 * p3s[k] for k in range(32)]
            nc = [0.0] * 16
            row_bp = [0] * 16
            if idx_j < 304:
                for s in range(16):
                    sp = s >> 1
                    v0 = cost[sp] + pc[s]
                    v1 = cost[sp + 8] + pc[s + 16]
                    if v1 < v0:
                        nc[s] = v1
                        row_bp[s] = sp + 8
                    else:
                        nc[s] = v0
                        row_bp[s] = sp
            else:
                for s in range(16):
                    if (s & 1) == 0:
                        nc[s] = INF
                    else:
                        sp = s >> 1
                        v0 = cost[sp] + pc[s]
                        v1 = cost[sp + 8] + pc[s + 16]
                        if v1 < v0:
                            nc[s] = v1
                            row_bp[s] = sp + 8
                        else:
                            nc[s] = v0
                            row_bp[s] = sp
            bp[idx_j] = row_bp
            cost = nc
        st = min((3, 7, 11, 15), key=lambda k: cost[k])
        b = [1] * 320
        for idx_j in range(N - 1, -1, -1):
            j = 6 + idx_j
            if 8 <= j + 2 < 312:
                b[j + 2] = st & 1
            st = bp[idx_j][st]
        out_bits.append(b)
    return out_bits


def viterbi_screen_nll(res_rows, mu_emp, var_emp, M=4):
    """Heteroscedastic Gaussian NLL 16-state Viterbi using empirical (mu, var) per 5-bit pattern."""
    N = 306
    m0 = [mu_emp[k][0] for k in range(32)]
    m1 = [mu_emp[k][1] for k in range(32)]
    m2 = [mu_emp[k][2] for k in range(32)]
    m3 = [mu_emp[k][3] for k in range(32)]
    w0 = [0.5 / var_emp[k][0] for k in range(32)]
    w1 = [0.5 / var_emp[k][1] for k in range(32)]
    w2 = [0.5 / var_emp[k][2] for k in range(32)]
    w3 = [0.5 / var_emp[k][3] for k in range(32)]
    ld = [0.5 * (math.log(var_emp[k][0]) + math.log(var_emp[k][1]) +
                 math.log(var_emp[k][2]) + math.log(var_emp[k][3])) for k in range(32)]
    INF = 1e18
    out_bits = []
    for row in res_rows:
        cost = [INF] * 16
        cost[15] = 0.0
        bp = [None] * N
        for idx_j in range(N):
            base = (6 + idx_j) * M + 1
            a0 = row[base]
            a1 = row[base + 1]
            a2 = row[base + 2]
            a3 = row[base + 3]
            pc = [
                ld[k] + (a0 - m0[k]) * (a0 - m0[k]) * w0[k] + (a1 - m1[k]) * (a1 - m1[k]) * w1[k] +
                (a2 - m2[k]) * (a2 - m2[k]) * w2[k] + (a3 - m3[k]) * (a3 - m3[k]) * w3[k]
                for k in range(32)
            ]
            nc = [0.0] * 16
            row_bp = [0] * 16
            if idx_j < 304:
                for s in range(16):
                    sp = s >> 1
                    v0 = cost[sp] + pc[s]
                    v1 = cost[sp + 8] + pc[s + 16]
                    if v1 < v0:
                        nc[s] = v1
                        row_bp[s] = sp + 8
                    else:
                        nc[s] = v0
                        row_bp[s] = sp
            else:
                for s in range(16):
                    if (s & 1) == 0:
                        nc[s] = INF
                    else:
                        sp = s >> 1
                        v0 = cost[sp] + pc[s]
                        v1 = cost[sp + 8] + pc[s + 16]
                        if v1 < v0:
                            nc[s] = v1
                            row_bp[s] = sp + 8
                        else:
                            nc[s] = v0
                            row_bp[s] = sp
            bp[idx_j] = row_bp
            cost = nc
        st = min((3, 7, 11, 15), key=lambda k: cost[k])
        b = [1] * 320
        for idx_j in range(N - 1, -1, -1):
            j = 6 + idx_j
            if 8 <= j + 2 < 312:
                b[j + 2] = st & 1
            st = bp[idx_j][st]
        out_bits.append(b)
    return out_bits


def direct_sample_bits(sc, s_b):
    rows = sc['norm_rows']
    x_l = sc['x_l']
    w = sc['w']
    out = []
    for s_idx in range(200):
        row = rows[s_idx]
        x0 = x_l[s_idx] + 0.5 * s_b
        b = [1] * 320
        for j in range(8, 312):
            xi = max(0, min(w - 1, int(math.floor(x0 + j * s_b))))
            b[j] = 1 if row[xi] > 0.5 else 0
        out.append(b)
    return out


def bits_to_cells(bits_200x320):
    grid = []
    for r in range(ROWS):
        y0 = r * CHAR_H
        for ic in range(INNER_COLS):
            c8 = (ic + 1) * CHAR_W
            gb = bytearray(8)
            for py in range(8):
                row = bits_200x320[y0 + py]
                bv = 0
                for px in range(8):
                    bv = (bv << 1) | row[c8 + px]
                gb[py] = bv
            grid.append(bytes(gb))
    return grid


def byte_to_cg_idx(val):
    if val < 0x80:
        return val
    if val < 0xEF:
        return 256 + val
    return 256 + (val - 0xEE)


POPCNT = bytes(bin(i).count('1') for i in range(256))


def hamming(a, b):
    return (POPCNT[a[0] ^ b[0]] + POPCNT[a[1] ^ b[1]] + POPCNT[a[2] ^ b[2]] + POPCNT[a[3] ^ b[3]] +
            POPCNT[a[4] ^ b[4]] + POPCNT[a[5] ^ b[5]] + POPCNT[a[6] ^ b[6]] + POPCNT[a[7] ^ b[7]])


def build_ground_truth_screens(cg_cons, rom_bytes, n_screens):
    cg_bits = [
        [[(cg_cons[ci][py] >> (7 - px)) & 1 for px in range(8)] for py in range(8)]
        for ci in range(512)
    ]
    rom_crc = zlib.crc32(rom_bytes) & 0xFFFFFFFF
    crc_str = f"{rom_crc:08X}"
    hl = 0
    scr_gt = []
    for scr_i in range(n_screens):
        scr_num = scr_i + 1
        grid_b = [[1] * 320 for _ in range(200)]
        for r in range(ROWS):
            if r == 0:
                top = [0x68, 256 + 0x0F, 0x20 + scr_num, 0x2E, 256 + 0x10, 256 + 0x0E, 256 + 0x07, 0x69]
                for i, ci in enumerate(top):
                    c = 1 + i
                    tb = cg_bits[ci]
                    for py in range(8):
                        grid_b[r * 8 + py][c * 8 : (c + 1) * 8] = [1 - x for x in tb[py]]
                c_start, count = 9, 30
            elif r == 24:
                c_start, count = 1, 26
            else:
                c_start, count = 1, 38
            for k in range(count):
                c = c_start + k
                if hl < 512:
                    tb = cg_bits[hl]
                elif hl < 512 + len(rom_bytes):
                    tb = cg_bits[byte_to_cg_idx(rom_bytes[hl - 512])]
                else:
                    tb = [[0] * 8 for _ in range(8)]
                for py in range(8):
                    grid_b[r * 8 + py][c * 8 : (c + 1) * 8] = list(tb[py])
                hl += 1
            if r == 24:
                bot = [0x68, 0x13, 0x03, 0x12, 0x05, 0x05, 0x0E, 0x00, 0x20 + scr_num, 0x2D, 0x25, 0x69]
                for i, ci in enumerate(bot):
                    c = 27 + i
                    tb = cg_bits[ci]
                    for py in range(8):
                        grid_b[r * 8 + py][c * 8 : (c + 1) * 8] = [1 - x for x in tb[py]]
                if scr_num == 5:
                    pre = [0x68, 0x13, 0x19, 0x13, 0x12, 0x0F, 0x0D, 0x00, 0x03, 0x12, 0x03, 0x23, 0x22, 0x2B]
                    for i, ci in enumerate(pre):
                        c = 1 + i
                        tb = cg_bits[ci]
                        for py in range(8):
                            grid_b[24 * 8 + py][c * 8 : (c + 1) * 8] = [1 - x for x in tb[py]]
                    for i, ch in enumerate(crc_str):
                        ci = (0x20 + int(ch)) if ch.isdigit() else (1 + ord(ch) - ord('A'))
                        c = 15 + i
                        tb = cg_bits[ci]
                        for py in range(8):
                            grid_b[24 * 8 + py][c * 8 : (c + 1) * 8] = [1 - x for x in tb[py]]
                    tb = cg_bits[0x69]
                    for py in range(8):
                        grid_b[24 * 8 + py][23 * 8 : 24 * 8] = [1 - x for x in tb[py]]
        scr_gt.append(grid_b)
    return scr_gt


def learn_empirical_nll(resampled, scr_gt, pred_1d, M=4):
    sums = [[0.0] * M for _ in range(32)]
    sumsqs = [[0.0] * M for _ in range(32)]
    counts = [0] * 32

    for scr_i in range(1, len(resampled)):
        gt = scr_gt[scr_i]
        res_im = resampled[scr_i]
        for ry in range(8, 192):
            row_gt = gt[ry]
            row_obs = res_im[ry]
            for j in range(6, 312):
                p = ((row_gt[j - 2] << 4) | (row_gt[j - 1] << 3) | (row_gt[j] << 2) |
                     (row_gt[j + 1] << 1) | row_gt[j + 2])
                counts[p] += 1
                base = j * M + 1
                v0 = row_obs[base]
                v1 = row_obs[base + 1]
                v2 = row_obs[base + 2]
                v3 = row_obs[base + 3]
                s = sums[p]
                sq = sumsqs[p]
                s[0] += v0
                s[1] += v1
                s[2] += v2
                s[3] += v3
                sq[0] += v0 * v0
                sq[1] += v1 * v1
                sq[2] += v2 * v2
                sq[3] += v3 * v3

    freq_vars = []
    for p in range(32):
        n_p = counts[p]
        if n_p >= 200:
            s = sums[p]
            sq = sumsqs[p]
            for m in range(M):
                mu = s[m] / n_p
                freq_vars.append(max(0.0, sq[m] / n_p - mu * mu))
    base_var = (5.0 / 255.0) ** 2
    if freq_vars:
        freq_vars.sort()
        base_var = max(base_var, freq_vars[len(freq_vars) // 4])

    PRIOR_W = 5.0
    mu_emp = []
    var_emp = []
    for p in range(32):
        n_p = counts[p]
        p1d = pred_1d[p][0]
        if n_p > 0:
            s = sums[p]
            sq = sumsqs[p]
            mu_vec = []
            var_vec = []
            denom = n_p + PRIOR_W
            for m in range(M):
                mu = (s[m] + PRIOR_W * p1d[m]) / denom
                ex2 = sq[m] / n_p
                raw_var = max(0.0, ex2 - 2.0 * mu * (s[m] / n_p) + mu * mu)
                vr = max(base_var, (n_p * raw_var + PRIOR_W * base_var) / denom)
                mu_vec.append(mu)
                var_vec.append(vr)
            mu_emp.append(mu_vec)
            var_emp.append(var_vec)
        else:
            mu_emp.append(list(p1d))
            var_emp.append([base_var * 2.0] * M)
    return mu_emp, var_emp


def refine_cg_with_twins(cg_cons, screen1_bits, res1, mu_emp, var_emp, M=4):
    """Uses cross-bank identical twins and exact-inverse twins ONLY to break genuinely ambiguous low-margin CG-ROM bits."""
    inv_2var = [[0.5 / var_emp[k][mo] for mo in range(M)] for k in range(32)]
    log_det = [0.5 * sum(math.log(var_emp[k][mo]) for mo in range(M)) for k in range(32)]

    def bit_margin(ci, py, px):
        flat = 8 + ci
        r = flat // INNER_COLS
        c = (flat % INNER_COLS) + 1
        ry = r * 8 + py
        j = c * 8 + px
        rb = list(screen1_bits[ry])
        ro = res1[ry]

        def win_nll(bval):
            rb[j] = bval
            tot = 0.0
            for k in range(max(6, j - 2), min(312, j + 3)):
                pat = (rb[k - 2] << 4) | (rb[k - 1] << 3) | (rb[k] << 2) | (rb[k + 1] << 1) | rb[k + 2]
                base = k * M + 1
                mu_v = mu_emp[pat]
                iw_v = inv_2var[pat]
                d0 = ro[base] - mu_v[0]
                d1 = ro[base + 1] - mu_v[1]
                d2 = ro[base + 2] - mu_v[2]
                d3 = ro[base + 3] - mu_v[3]
                tot += log_det[pat] + d0 * d0 * iw_v[0] + d1 * d1 * iw_v[1] + d2 * d2 * iw_v[2] + d3 * d3 * iw_v[3]
            return tot

        cur = rb[j]
        return win_nll(1 - cur) - win_nll(cur), cur

    # Identify any single-bit low-margin candidates (< 12.0 NLL margin)
    fixed = 0
    inv_cg = [bytes(x ^ 0xFF for x in g) for g in cg_cons]
    for ci in range(512):
        g = cg_cons[ci]
        # Check cross-bank twin (ci ^ 256) or exact-inverse twins (hamming == 1)
        twins = []
        cj_bank = ci ^ 256
        if hamming(g, cg_cons[cj_bank]) == 1:
            twins.append((cj_bank, False))
        for cj in range(512):
            if cj != ci and hamming(g, inv_cg[cj]) == 1:
                twins.append((cj, True))
        if not twins:
            continue
        for cj, is_inv in twins:
            other = inv_cg[cj] if is_inv else cg_cons[cj]
            for py in range(8):
                diff_b = g[py] ^ other[py]
                if diff_b:
                    for px in range(8):
                        if (diff_b >> (7 - px)) & 1:
                            m_ci, cur_ci = bit_margin(ci, py, px)
                            m_cj, _ = bit_margin(cj, py, px)
                            if m_ci < 12.0 and m_cj > 30.0:
                                new_row = g[py] ^ (1 << (7 - px))
                                gb = bytearray(g)
                                gb[py] = new_row
                                cg_cons[ci] = bytes(gb)
                                g = cg_cons[ci]
                                inv_cg[ci] = bytes(x ^ 0xFF for x in g)
                                fixed += 1
                    break
    return cg_cons, fixed


def rerank_sysrom(screens, resampled, screen_bits, cg_mapped, init_dists, cur_bv,
                  best_params, t_hr, box, mu_emp=None, var_emp=None, M=4):
    dx_mz, sig_mz, tau_mz, gamma, amp = best_params
    t0_k = t_hr[0]
    dt_k = t_hr[1] - t_hr[0]
    inv_g = 1.0 / gamma
    LUT_N = 1024
    lut = [((i / LUT_N) ** inv_g) for i in range(LUT_N + 1)]
    W_BLK = 48
    M_PAD = 8
    kw_blk = [[interp_linear((m - M_PAD) / M - k, t0_k, dt_k, box) for k in range(8)] for m in range(W_BLK)]
    tpl_bits_256 = [
        [[(pat[py] >> (7 - px)) & 1 for px in range(8)] for py in range(8)]
        for pat in cg_mapped
    ]
    row_lin_cache = []
    for byte_row in range(256):
        bits_r = [(byte_row >> (7 - px)) & 1 for px in range(8)]
        lin_r = [sum(bits_r[k] * kw_blk[m][k] for k in range(8)) for m in range(W_BLK)]
        row_lin_cache.append(lin_r)
    glyph_lin = [[row_lin_cache[pat[py]] for py in range(8)] for pat in cg_mapped]
    kw_left = [[interp_linear((m - M_PAD) / M - k, t0_k, dt_k, box) for k in (-4, -3, -2, -1)] for m in range(W_BLK)]
    kw_right = [[interp_linear((m - M_PAD) / M - k, t0_k, dt_k, box) for k in (8, 9, 10, 11)] for m in range(W_BLK)]

    scr_b = [[list(row) for row in sb] for sb in screen_bits]
    rom_positions = []
    for scr_i in range(len(screens)):
        for g_idx in range(8, 938):
            flat = scr_i * 930 + (g_idx - 8)
            if 512 <= flat < 512 + 4096:
                addr = flat - 512
                r = g_idx // INNER_COLS
                c = (g_idx % INNER_COLS) + 1
                rom_positions.append((addr, scr_i, r, c))
                tb = tpl_bits_256[cur_bv[addr]]
                for py in range(8):
                    scr_b[scr_i][r * 8 + py][c * 8 : (c + 1) * 8] = tb[py]

    rerank_addrs = []
    for addr, scr_i, r, c in rom_positions:
        ds = init_dists[addr]
        ranked = sorted(range(256), key=lambda v: ds[v])
        if ds[ranked[0]] > 0 or (ds[ranked[1]] - ds[ranked[0]]) <= 3:
            rerank_addrs.append((addr, scr_i, r, c, ranked[:16]))

    use_nll = (mu_emp is not None and var_emp is not None)
    if use_nll:
        inv_2var = [[0.5 / var_emp[k][mo] for mo in range(M)] for k in range(32)]
        log_det = [0.5 * sum(math.log(var_emp[k][mo]) for mo in range(M)) for k in range(32)]

    for _ in range(2):
        changed = 0
        for parity in (0, 1):
            for addr, scr_i, r, c, cands in rerank_addrs:
                if (c & 1) != parity:
                    continue
                j0 = c * 8
                m_start = j0 * M - M_PAD
                res_im = resampled[scr_i]
                sb_im = scr_b[scr_i]
                base_lins = []
                obs_slices = []
                nbr_l2 = []
                nbr_r2 = []
                for py in range(8):
                    rb = sb_im[r * 8 + py]
                    l_bits = rb[j0 - 4 : j0]
                    r_bits = rb[j0 + 8 : j0 + 12]
                    bl = [
                        l_bits[0]*kw_left[m][0] + l_bits[1]*kw_left[m][1] + l_bits[2]*kw_left[m][2] + l_bits[3]*kw_left[m][3] +
                        r_bits[0]*kw_right[m][0] + r_bits[1]*kw_right[m][1] + r_bits[2]*kw_right[m][2] + r_bits[3]*kw_right[m][3]
                        for m in range(W_BLK)
                    ]
                    base_lins.append(bl)
                    obs_slices.append(res_im[r * 8 + py][m_start : m_start + W_BLK])
                    nbr_l2.append((rb[j0 - 2], rb[j0 - 1]))
                    nbr_r2.append((rb[j0 + 8], rb[j0 + 9]))

                best_v = cur_bv[addr]
                best_err = 1e18
                for v in cands:
                    err = 0.0
                    if use_nll:
                        tb = tpl_bits_256[v]
                        for py in range(8):
                            ob = obs_slices[py]
                            l2, l1 = nbr_l2[py]
                            r1, r2 = nbr_r2[py]
                            row12 = [l2, l1] + tb[py] + [r1, r2]
                            for px in range(8):
                                pat = ((row12[px] << 4) | (row12[px + 1] << 3) | (row12[px + 2] << 2) |
                                       (row12[px + 3] << 1) | row12[px + 4])
                                mu_v = mu_emp[pat]
                                iw_v = inv_2var[pat]
                                m_off = M_PAD + px * M + 1
                                d0 = ob[m_off] - mu_v[0]
                                d1 = ob[m_off + 1] - mu_v[1]
                                d2 = ob[m_off + 2] - mu_v[2]
                                d3 = ob[m_off + 3] - mu_v[3]
                                err += (log_det[pat] + d0*d0*iw_v[0] + d1*d1*iw_v[1] +
                                        d2*d2*iw_v[2] + d3*d3*iw_v[3])
                            if err >= best_err:
                                break
                    else:
                        gl = glyph_lin[v]
                        for py in range(8):
                            bl = base_lins[py]
                            gl_r = gl[py]
                            ob = obs_slices[py]
                            for m in range(W_BLK):
                                val = amp * (bl[m] + gl_r[m])
                                pv = 0.0 if val <= 0.0 else (1.0 if val >= 1.0 else lut[int(val * LUT_N)])
                                d = pv - ob[m]
                                err += d * d
                            if err >= best_err:
                                break
                    if err < best_err:
                        best_err = err
                        best_v = v
                if best_v != cur_bv[addr]:
                    changed += 1
                    cur_bv[addr] = best_v
                    tb = tpl_bits_256[best_v]
                    for py in range(8):
                        sb_im[r * 8 + py][j0 : j0 + 8] = tb[py]
        if changed == 0:
            break
    return cur_bv, rerank_addrs


def decode_from_bits(screen_bits, screens, resampled, crisp_mode, best_params=None, t_hr=None, box=None,
                     mu_emp=None, var_emp=None, M=4):
    screen_grids = [bits_to_cells(b) for b in screen_bits]
    all_data = [cell for g in screen_grids for cell in g[8:938]]
    cg_cons = list(all_data[:512])

    twin_fixed = 0
    if not crisp_mode and mu_emp is not None and var_emp is not None:
        cg_cons, twin_fixed = refine_cg_with_twins(cg_cons, screen_bits[0], resampled[0], mu_emp, var_emp, M=M)

    cg_mapped = [cg_cons[byte_to_cg_idx(v)] for v in range(256)]

    tag_err = 0
    for scr_num, g in enumerate(screen_grids, 1):
        top_idx_c = [0x68, 256 + 0x0F, 0x20 + scr_num, 0x2E, 256 + 0x10, 256 + 0x0E, 256 + 0x07, 0x69]
        bot_idx_c = [0x68, 0x13, 0x03, 0x12, 0x05, 0x05, 0x0E, 0x00, 0x20 + scr_num, 0x2D, 0x25, 0x69]
        tag_err += sum(hamming(g[i], bytes(x ^ 0xFF for x in cg_cons[c])) for i, c in enumerate(top_idx_c))
        tag_err += sum(hamming(g[938 + i], bytes(x ^ 0xFF for x in cg_cons[c])) for i, c in enumerate(bot_idx_c))

    rom_cells = all_data[512 : 512 + 4096]
    init_dists = []
    cur_bv = []
    near_count = 0
    bit_err_sum = 0
    for gb in rom_cells:
        ds = [hamming(gb, pat) for pat in cg_mapped]
        best_v = min(range(256), key=lambda v: ds[v])
        init_dists.append(ds)
        cur_bv.append(best_v)
        if ds[best_v] > 0:
            near_count += 1
            bit_err_sum += ds[best_v]

    occ_map = {v: [] for v in range(256)}
    for addr, v in enumerate(cur_bv):
        if init_dists[addr][v] <= 2:
            occ_map[v].append(rom_cells[addr])
    cg_refined = 0
    for v in range(256):
        if len(occ_map[v]) >= 3:
            ci = byte_to_cg_idx(v)
            pool = [cg_cons[ci]] + occ_map[v]
            half = len(pool) / 2.0
            maj = bytearray(8)
            for py in range(8):
                bv_row = 0
                for px in range(8):
                    mask = 1 << (7 - px)
                    if sum(1 for bm in pool if (bm[py] & mask)) > half:
                        bv_row |= mask
                maj[py] = bv_row
            maj_b = bytes(maj)
            if maj_b != cg_cons[ci]:
                cg_cons[ci] = maj_b
                cg_refined += 1
    if cg_refined:
        cg_mapped = [cg_cons[byte_to_cg_idx(v)] for v in range(256)]
        for addr, gb in enumerate(rom_cells):
            init_dists[addr] = [hamming(gb, pat) for pat in cg_mapped]
            cur_bv[addr] = min(range(256), key=lambda v: init_dists[addr][v])

    rerank_addrs = []
    if not crisp_mode:
        cur_bv, rerank_addrs = rerank_sysrom(
            screens, resampled, screen_bits, cg_mapped, init_dists, cur_bv,
            best_params, t_hr, box, mu_emp=mu_emp, var_emp=var_emp, M=M
        )

    rom = bytes(cur_bv)
    rom_crc = zlib.crc32(rom) & 0xFFFFFFFF
    hex_chars = {
        **{chr(ord('0') + d): bytes(x ^ 0xFF for x in cg_cons[0x20 + d]) for d in range(10)},
        **{chr(ord('A') + i): bytes(x ^ 0xFF for x in cg_cons[0x01 + i]) for i in range(6)},
    }
    hw_crc_str = ""
    if len(screen_grids) >= 5:
        hw_crc_str = "".join(
            min(hex_chars.items(), key=lambda kv: hamming(screen_grids[4][912 + 14 + i], kv[1]))[0]
            for i in range(8)
        )
    dec_crc_str = f"{rom_crc:08X}"
    return cg_cons, rom, tag_err, near_count, bit_err_sum, len(rerank_addrs), cg_refined + twin_fixed, hw_crc_str, dec_crc_str


def calibrate_and_decode(paths):
    import time
    t_start = time.time()
    print(f"Analyzing {len(paths)} screen(s)...")
    screens = [analyze_screen(p) for p in paths]
    global_sb, scr_sbs = extract_clean_steps(screens)
    for sc, sb in zip(screens, scr_sbs):
        print(f"  {sc['path']}: {sc['w']}x{sc['h']}, y=[{sc['top_y']:.1f}..{sc['bot_y']:.1f}], "
              f"L={sc['fit_l'][100]:.2f}, s_b={sb:.5f}, level=[{sc['black']:.0f}..{sc['white']:.0f}]")

    M = 4
    resampled = [resample_screen(sc, sb, M=M) for sc, sb in zip(screens, scr_sbs)]

    clean_l_rows = []
    clean_r_rows = []
    for res_im in resampled:
        for row in res_im:
            seg_l = row[11 * M : 16 * M]
            if (sum(seg_l) / len(seg_l)) < 0.08 and max(seg_l) < 0.22:
                clean_l_rows.append(row[:13 * M])
            seg_r = row[305 * M : 310 * M]
            if (sum(seg_r) / len(seg_r)) < 0.08 and max(seg_r) < 0.22:
                clean_r_rows.append(row[306 * M : 318 * M])

    n_lp = len(clean_l_rows[0]) if clean_l_rows else 0
    mean_lp = [sum(r[i] for r in clean_l_rows) / len(clean_l_rows) for i in range(n_lp)] if clean_l_rows else []
    n_rp = len(clean_r_rows[0]) if clean_r_rows else 0
    mean_rp = [sum(r[i] for r in clean_r_rows) / len(clean_r_rows) for i in range(n_rp)] if clean_r_rows else []

    def measure_rise_width(prof):
        if not prof:
            return 1.0
        i10 = next((i for i, v in enumerate(prof) if v >= 0.1), 0)
        i90 = next((i for i, v in enumerate(prof) if v >= 0.9), len(prof) - 1)
        return (i90 - i10) / float(M)

    w_rise = measure_rise_width(mean_rp) if mean_rp else 1.0
    print(f"Clean edge stats: L={len(clean_l_rows)}, R={len(clean_r_rows)}, rise_width={w_rise:.2f} MZ px")

    crisp_mode = (scr_sbs[0] <= 1.5) or (w_rise <= 0.40)

    if crisp_mode:
        print("Crisp digital capture detected; using direct pixel-center sampling.")
        screen_bits = [direct_sample_bits(sc, sb) for sc, sb in zip(screens, scr_sbs)]
        cg_cons, rom, tag_err, near_count, bit_err_sum, n_rerank, cg_ref, hw_crc_str, dec_crc_str = \
            decode_from_bits(screen_bits, screens, resampled, True, M=M)
    else:
        sig_est = max(0.15, w_rise / 2.56)

        def step_loss(p):
            dx_mz, sig_mz, tau_mz, gamma, amp = p
            if sig_mz < 0.01 or sig_mz > 1.5 or tau_mz < 0.0 or tau_mz > 1.5 or gamma < 0.8 or gamma > 3.0 or amp < 0.85 or amp > 1.6 or abs(dx_mz) > 0.45:
                return 1e9
            t_hr, box = build_mz_kernel(dx_mz, sig_mz, tau_mz, sub=8)
            t0 = t_hr[0]
            dt = t_hr[1] - t_hr[0]
            inv_g = 1.0 / gamma
            kw = [[interp_linear((mo / M) - dk, t0, dt, box) for dk in range(-3, 4)] for mo in range(M)]
            err = 0.0
            cnt = 0
            if mean_lp:
                for m in range(2, len(mean_lp)):
                    j = m // M
                    mo = m % M
                    lin = sum(kw[mo][idx_d] for idx_d, dk in enumerate(range(-3, 4)) if j + dk < 8)
                    v = amp * lin
                    pv = 0.0 if v <= 0.0 else (1.0 if v >= 1.0 else v ** inv_g)
                    d = pv - mean_lp[m]
                    err += d * d
                    cnt += 1
            if mean_rp:
                for m in range(len(mean_rp) - 2):
                    mm = 2 * M + m
                    j = mm // M
                    mo = mm % M
                    lin = sum(kw[mo][idx_d] for idx_d, dk in enumerate(range(-3, 4)) if j + dk >= 8)
                    v = amp * lin
                    pv = 0.0 if v <= 0.0 else (1.0 if v >= 1.0 else v ** inv_g)
                    d = pv - mean_rp[m]
                    err += d * d
                    cnt += 1
            return err / max(1, cnt)

        seeds = [
            [0.0, sig_est, 0.25, 1.5, 1.15],
            [0.0, sig_est * 0.8, 0.15, 2.0, 1.15],
            [0.0, 0.18, 0.05, 1.2, 1.05],
        ]
        best_s = min(seeds, key=step_loss)
        init_params, step_err = nelder_mead(step_loss, best_s, [0.05, 0.08, 0.08, 0.15, 0.08], max_iter=180)
        print(f"Blind step fit: dx={init_params[0]:.3f}, sig={init_params[1]:.3f}mz, "
              f"tau={init_params[2]:.3f}mz, gamma={init_params[3]:.3f}, amp={init_params[4]:.3f}, "
              f"RMSE={math.sqrt(step_err)*255:.2f}")

        pred_p1, _, _ = build_pred_32(*init_params, M=M)
        bits_s1_p1 = viterbi_screen(resampled[0], pred_p1, M=M)

        def make_scanline_loss(obs_rows, bit_rows):
            def loss_fn(p):
                dx_mz, sig_mz, tau_mz, gamma, amp = p
                if sig_mz < 0.005 or sig_mz > 1.5 or tau_mz < 0.0 or tau_mz > 1.5 or gamma < 0.8 or gamma > 3.2 or amp < 0.85 or amp > 1.6 or abs(dx_mz) > 0.45:
                    return 1e9
                t_hr, box = build_mz_kernel(dx_mz, sig_mz, tau_mz, sub=8)
                t0 = t_hr[0]
                dt = t_hr[1] - t_hr[0]
                inv_g = 1.0 / gamma
                kw = [[interp_linear((mo / M) - dk, t0, dt, box) for dk in range(-3, 4)] for mo in range(M)]
                LUT_N = 512
                lut = [((i / LUT_N) ** inv_g) for i in range(LUT_N + 1)]
                err = 0.0
                cnt = 0
                for row_obs, row_b in zip(obs_rows, bit_rows):
                    for j in range(4, 316):
                        b_win = row_b[j - 3 : j + 4]
                        m_base = j * M
                        for mo in range(M):
                            w_mo = kw[mo]
                            lin = (b_win[0]*w_mo[0] + b_win[1]*w_mo[1] + b_win[2]*w_mo[2] +
                                   b_win[3]*w_mo[3] + b_win[4]*w_mo[4] + b_win[5]*w_mo[5] + b_win[6]*w_mo[6])
                            v = amp * lin
                            pv = 0.0 if v <= 0.0 else (1.0 if v >= 1.0 else lut[int(v * LUT_N)])
                            d = pv - row_obs[m_base + mo]
                            err += d * d
                            cnt += 1
                return err / cnt
            return loss_fn

        trans_scores = sorted(
            ((sum(1 for j in range(8, 312) if row_b[j] != row_b[j - 1]), s_idx)
             for s_idx, row_b in enumerate(bits_s1_p1)),
            reverse=True
        )
        top_idx = [s_idx for _, s_idx in trans_scores[:18]]
        self_loss = make_scanline_loss([resampled[0][s] for s in top_idx], [bits_s1_p1[s] for s in top_idx])

        if init_params[1] > 0.10 or init_params[2] > 0.05:
            best_params, ss_err = nelder_mead(self_loss, init_params, [0.04, 0.06, 0.06, 0.12, 0.08], max_iter=140)
            print(f"Self-supervised fit: dx={best_params[0]:.3f}, sig={best_params[1]:.3f}mz, "
                  f"tau={best_params[2]:.3f}mz, gamma={best_params[3]:.3f}, amp={best_params[4]:.3f}, "
                  f"RMSE={math.sqrt(ss_err)*255:.2f}")
        else:
            best_params = init_params

        pred_p2, t_hr, box = build_pred_32(*best_params, M=M)
        screen_bits = [viterbi_screen(r, pred_p2, M=M) for r in resampled]
        cg_cons, rom, tag_err, near_count, bit_err_sum, n_rerank, cg_ref, hw_crc_str, dec_crc_str = \
            decode_from_bits(screen_bits, screens, resampled, False, best_params, t_hr, box, M=M)

        if hw_crc_str:
            assert hw_crc_str == dec_crc_str, f"CRC32 MISMATCH! Hardware={hw_crc_str} vs Decoded={dec_crc_str}"

        # Phase 2: Confirmed-SYSROM Feedback into Channel Model & Empirical NLL CG-ROM Recovery
        if len(screens) >= 2 and (not hw_crc_str or hw_crc_str == dec_crc_str):
            scr_gt = build_ground_truth_screens(cg_cons, rom, len(screens))
            sys_trans = []
            for scr_i in range(1, len(screens)):
                gt = scr_gt[scr_i]
                for ry in range(8, 192):
                    tr = sum(1 for j in range(8, 312) if gt[ry][j] != gt[ry][j - 1])
                    sys_trans.append((tr, scr_i, ry))
            sys_trans.sort(reverse=True)
            pick = sys_trans[:14]
            sys_loss = make_scanline_loss([resampled[si][ry] for _, si, ry in pick],
                                          [scr_gt[si][ry] for _, si, ry in pick])
            best_params, sys_err = nelder_mead(sys_loss, best_params, [0.03, 0.04, 0.04, 0.08, 0.06], max_iter=90)
            pred_1d, t_hr, box = build_pred_32(*best_params, M=M)
            print(f"SYSROM-locked fit:   dx={best_params[0]:.3f}, sig={best_params[1]:.3f}mz, "
                  f"tau={best_params[2]:.3f}mz, gamma={best_params[3]:.3f}, amp={best_params[4]:.3f}, "
                  f"RMSE={math.sqrt(sys_err)*255:.2f}")

            mu_emp, var_emp = learn_empirical_nll(resampled, scr_gt, pred_1d, M=M)
            screen_bits = [viterbi_screen_nll(r, mu_emp, var_emp, M=M) for r in resampled]
            cg_cons, rom, tag_err, near_count, bit_err_sum, n_rerank, cg_ref, hw_crc_str, dec_crc_str = \
                decode_from_bits(screen_bits, screens, resampled, False, best_params, t_hr, box,
                                 mu_emp=mu_emp, var_emp=var_emp, M=M)

    cg_msb = b''.join(cg_cons)
    cg_lsb = bytes(int(f'{b:08b}'[::-1], 2) for b in cg_msb)
    rom_crc = zlib.crc32(rom) & 0xFFFFFFFF

    print(f"Decode summary: tag_err={tag_err}/6400 | near={near_count}/4096 (bit_err={bit_err_sum}) | "
          f"reranked={n_rerank} | cg_refined={cg_ref} | elapsed={time.time()-t_start:.2f}s")
    if hw_crc_str:
        print(f"Hardware-computed CRC32: {hw_crc_str}")
    print(f"Decoded sysrom.bin CRC32:{dec_crc_str}")
    print(f"cgrom.bin       | CRC32: {zlib.crc32(cg_msb)&0xFFFFFFFF:08X} | SHA1: {hashlib.sha1(cg_msb).hexdigest()}")
    print(f"cgrom_eprom.bin | CRC32: {zlib.crc32(cg_lsb)&0xFFFFFFFF:08X} | SHA1: {hashlib.sha1(cg_lsb).hexdigest()}")
    print(f"sysrom.bin      | CRC32: {rom_crc:08X} | SHA1: {hashlib.sha1(rom).hexdigest()}")
    if hw_crc_str:
        assert hw_crc_str == dec_crc_str, f"CRC32 MISMATCH! Hardware={hw_crc_str} vs Decoded={dec_crc_str}"
    return cg_msb, cg_lsb, rom


def main():
    parser = argparse.ArgumentParser(description="Decode Sharp MZ-700 5-screen CG-ROM + SYSROM screenshots.")
    parser.add_argument("images", nargs="*", help="Input PNG screenshots (default: o1.png .. o5.png)")
    parser.add_argument("-o", "--out-dir", default=".", help="Output directory for cgrom.bin, cgrom_eprom.bin, sysrom.bin")
    args = parser.parse_args()

    paths = args.images if args.images else [f"o{i}.png" for i in range(1, 6)]
    cg_msb, cg_lsb, rom = calibrate_and_decode(paths)

    os.makedirs(args.out_dir, exist_ok=True)
    for name, data in (("cgrom.bin", cg_msb), ("cgrom_eprom.bin", cg_lsb), ("sysrom.bin", rom)):
        with open(os.path.join(args.out_dir, name), "wb") as f:
            f.write(data)


if __name__ == "__main__":
    main()
