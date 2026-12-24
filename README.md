# mz700_dumper
Pure-Python (3.8+ stdlib only, zero `pip` deps) tools for dumping the 4 KiB CGROM and 4 KiB SYSROM from a Sharp MZ-700 (NTSC or PAL) via composite, YPbPr, RGB, HDMI upscaler, or emulator screenshots.

## What's included

- **Saver WAV generator** (`build_mz700_dumper.py` / saver script): generates `mz700_5side_dump.wav`, a 44.1 kHz cassette audio file containing a 410-byte Z80 dumper (`DUMP5CRC`, org `$1200`).
- **`decode_mz700_screenshots.py`**: reads the 5 captured screenshots (`o1.png`–`o5.png`), auto-calibrates geometry and video blur/gamma, recovers `cgrom.bin` (bit-reversed character generator patterns, format used by some emulators), `cgrom_eprom.bin` (character generator patterns in EPROM order, format used by most newer emulators), and `sysrom.bin`, and verifies the hardware-computed CRC32.

---

## How to use

### 1. Generate the tape WAV and run it on the MZ-700

```bash
python3 build_mz700_dumper.py   # creates mz700_5side_dump.wav
```

Play/load `mz700_5side_dump.wav` from the MZ-700 Monitor (`L` / `LOAD`). It displays 5 screens (`(o1.png)` .. `(o5.png)`), pauses for a keypress between pages, prints the hardware-computed `(SYSROM CRC32=XXXXXXXX)` on screen 5, and returns to the Monitor (`$00AD`).

Screenshot each screen as `o1.png` through `o5.png`.
- **Composite tip:** Turning the MZ-700 color switch off (or capturing Y of YPbPr) avoids rainbow chroma artifacts, though the decoder uses Rec.601 luma `Y` so color composite works too.
- Any resolution/crop/upscaler works (native 320×200, RetroTINK/OSSC, OBS preview, limited-range 16–235, etc.).

### 2. Decode the screenshots

Run in the folder containing `o1.png`–`o5.png`:

```bash
python3 decode_mz700_screenshots.py
```

Or specify paths / output folder:

```bash
python3 decode_mz700_screenshots.py path/o1.png ... path/o5.png -o out_dir
```

---

## Outputs & how to read the results

### Output files (4,096 bytes each)

- **`sysrom.bin`**: Monitor/IPL ROM (`$0000–$0FFF`).
- **`cgrom.bin`**: All 512 8×8 CG-ROM glyphs (Bank 0 `0x00–0xFF`, then Bank 1 `0x00–0xFF`), MSB = leftmost pixel.
- **`cgrom_eprom.bin`**: Same 512 glyphs bit-reversed per byte (LSB = leftmost pixel), matching the physical MZ-700 CG-ROM EPROM layout.

### Terminal output

Example from a real MZ-721 composite → RetroTINK 5x → USB capture:
<img width="2560" height="1600" alt="o1" src="https://github.com/user-attachments/assets/6381765b-d80a-4951-aa3c-061d609182cc" />
<img width="2560" height="1600" alt="o2" src="https://github.com/user-attachments/assets/fe501416-570a-4b41-a18a-4c45c34364b9" />
<img width="2560" height="1600" alt="o2" src="https://github.com/user-attachments/assets/b86e80c8-55b9-49c3-a5ba-477fb5667de2" />
<img width="2560" height="1600" alt="o4" src="https://github.com/user-attachments/assets/6254f493-4685-4707-910a-be2c8227906b" />
<img width="2560" height="1600" alt="o5" src="https://github.com/user-attachments/assets/6c2d188f-c9ff-4e70-a19b-05149288489e" />

Same but from a second instance with a slightly lower serial number (and identical ROM contents)
<img width="2560" height="1600" alt="o1" src="https://github.com/user-attachments/assets/54b2ee87-d16e-43b4-bdf7-2c3391852100" />
<img width="2560" height="1600" alt="o2" src="https://github.com/user-attachments/assets/b6a9c13e-564b-4203-a7c0-270e833bbe6d" />
<img width="2560" height="1600" alt="o3" src="https://github.com/user-attachments/assets/19a3b3d0-22eb-4949-8523-f94e180eaf43" />
<img width="2560" height="1600" alt="o4" src="https://github.com/user-attachments/assets/57cf0fbd-5f47-41a4-b414-043d6e2fff9f" />
<img width="2560" height="1600" alt="o5" src="https://github.com/user-attachments/assets/9ca4fffe-d7b5-4ac6-968c-3ea9fa9f4128" />

I dumped the system ROM and character generator ROM from two different instances of Japanese Sharp MZ-700 computer model MZ-721; this is the baseline version of MZ-700 with only a cassette deck installed (there was also an even more barebones MZ-711 model with no integrated tape deck.) The character generator ROM matches both flavors known to MAME (which one depends on whether you bit-reverse all the bytes compared to EPROM order), and the system ROM contains Monitor 1Z-009A which is older than the version known to MAME.

Only place I found that system ROM version and CRC32 mentioned was https://blawat2015.no-ip.com/~mieki256/diary/201906071.html (archived https://web.archive.org/web/20250418192914/https://blawat2015.no-ip.com/~mieki256/diary/201906071.html )

The exact differences between 1Z-009A and 1Z-009B versions of the Sharp MZ-700 System Monitor ROM (a.k.a. IPL ROM since it contains the Initial Program Loader) are shown and described here: http://www.maroon.dti.ne.jp/youkan/mz700/1z009ab.html

ROM fingerprint information:
```
4.0K MZ-700 Character Generator ROM (Model MZ-721) (Sharp) (Japan) [SN 2901746Y] [BIT-REVERSED].bin crc32:697ec121 md5:e3affd9437d6c899cb702357af828147 sha1:5eb1d42d273b1fd2cab120486279ab8ff6c85dc7 sha256:77148bcc9515cee2ab5e1e70461ca67ccf8798c3fa44edeff9f62e490111b093 size:4096

4.0K MZ-700 Character Generator ROM (Model MZ-721) (Sharp) (Japan) [SN 2901746Y].bin crc32:425eedf5 md5:4806e624721148bd341974fd18bb8093 sha1:bd2cc750f2d2f63e50a59786668509e81a276e32 sha256:a26464d7e1b9c0c3765e9dacc1ee1c3b466e890747c8c93ce3a856dabdbbb293 size:4096

4.0K Monitor 1Z-009A - MZ-700 System ROM (Model MZ-721) (Sharp) (Japan) [SN 2901746Y].bin crc32:255c5074 md5:7d367a071777b65ecce4daca534c1748 sha1:bdd0a5f5958ae36cf70b3354e8ed5c79f674e051 sha256:b0d16889ac3e2a80cc3bc9445bc95bc9988df7b6115124f284850667cf45ff9f size:4096

4.0K MZ-700 Character Generator ROM (Model MZ-721) (Sharp) (Japan) [SN 2904164X] [BIT-REVERSED].bin crc32:697ec121 md5:e3affd9437d6c899cb702357af828147 sha1:5eb1d42d273b1fd2cab120486279ab8ff6c85dc7 sha256:77148bcc9515cee2ab5e1e70461ca67ccf8798c3fa44edeff9f62e490111b093 size:4096

4.0K MZ-700 Character Generator ROM (Model MZ-721) (Sharp) (Japan) [SN 2904164X].bin crc32:425eedf5 md5:4806e624721148bd341974fd18bb8093 sha1:bd2cc750f2d2f63e50a59786668509e81a276e32 sha256:a26464d7e1b9c0c3765e9dacc1ee1c3b466e890747c8c93ce3a856dabdbbb293 size:4096

4.0K Monitor 1Z-009A - MZ-700 System ROM (Model MZ-721) (Sharp) (Japan) [SN 2904164X].bin crc32:255c5074 md5:7d367a071777b65ecce4daca534c1748 sha1:bdd0a5f5958ae36cf70b3354e8ed5c79f674e051 sha256:b0d16889ac3e2a80cc3bc9445bc95bc9988df7b6115124f284850667cf45ff9f size:4096


```

Decoder terminal output:
```text
Analyzing 5 screen(s)...
  o1.png: 2560x1600, y=[211.0..1411.6], L=392.33, s_b=5.12662, level=[0..255]
  o2.png: 2560x1600, y=[211.0..1411.6], L=392.35, s_b=5.12662, level=[0..255]
  o3.png: 2560x1600, y=[211.0..1411.6], L=392.33, s_b=5.12662, level=[0..255]
  o4.png: 2560x1600, y=[211.0..1411.6], L=392.33, s_b=5.12662, level=[0..255]
  o5.png: 2560x1600, y=[211.0..1411.6], L=392.34, s_b=5.12662, level=[0..255]
Clean edge stats: L=236, R=237, rise_width=1.75 MZ px
Blind step fit: dx=0.049, sig=0.531mz, tau=0.305mz, gamma=1.655, amp=1.067, RMSE=6.65
Self-supervised fit: dx=0.088, sig=0.597mz, tau=0.377mz, gamma=1.197, amp=1.341, RMSE=12.46
SYSROM-locked fit:   dx=0.082, sig=0.611mz, tau=0.394mz, gamma=1.216, amp=1.341, RMSE=12.66
Decode summary: tag_err=0/6400 | near=1/4096 (bit_err=2) | reranked=1009 | cg_refined=0 | elapsed=569.94s
Hardware-computed CRC32: 255C5074
Decoded sysrom.bin CRC32:255C5074
cgrom.bin       | CRC32: 697EC121 | SHA1: 5eb1d42d273b1fd2cab120486279ab8ff6c85dc7
cgrom_eprom.bin | CRC32: 425EEDF5 | SHA1: bd2cc750f2d2f63e50a59786668509e81a276e32
sysrom.bin      | CRC32: 255C5074 | SHA1: bdd0a5f5958ae36cf70b3354e8ed5c79f674e051
```

- **`tag_err=0/6400`**: Mismatched bits across the 100 inverted header/footer tag cells (`(oN.png)`, `(SCREEN N/5)`). Should be `0` or very close.
- **`near=X/4096 (bit_err=Y)`**: SYSROM cells from the raw scanline pass that didn't match a CG-ROM glyph at Hamming distance `0` (before template reranking). Low numbers mean strong lock-on.
- **`reranked`**: Near-miss / low-margin SYSROM cells re-scored by exact continuous pixel fit with neighbor context.
- **`cg_refined`**: CG-ROM cells corrected via SYSROM consensus or cross-bank / inverse twin checks.
- **CRC32 check**: `Hardware-computed CRC32` (read off screen 5) must equal `Decoded sysrom.bin CRC32`. If they don't match, the script aborts with `AssertionError` instead of silently outputting bad ROMs.

---

## How it works

### Screen format (saver)

- Columns `0` and `39` are solid inverted white bars across all 25 rows (`320×200` MZ pixels total, `38×25` inner cells, `930` data cells/screen after subtracting tags).
- Screen 1 starts with all 512 raw CG-ROM glyphs (Bank 0 `$70`, Bank 1 `$F0`), followed by 4,096 SYSROM bytes mapped into 256 visually distinct glyphs (`$00–$7F` → Bank 0; `$80–$EE` → Bank 1; `$EF–$FF` → Bank 1 `$01–$11` via `SUB $EE`), while computing IEEE CRC-32 on the Z80 (`$FFFFFFFF` init, reflected poly `0xEDB88320`).

### Why simple thresholding fails on analog/upscaled captures

Composite video + upscaling + display gamma blurs adjacent pixels across ~3 MZ pixels (`10101010` stays around `140–245`, an isolated `1` peaks near `186`, and an isolated `0` next to white blocks can stall around `189–230`). Also, several MZ-700 CG-ROM pairs differ by **1 bit** out of 64 (e.g., `0x00`/`0xB9`, `0x09`/`0xFA`, `0x2C`/`0x2F`, `0xF1`/`0xFD`).

### Decoder pipeline (`decode_mz700_screenshots.py`)

1. **Lazy PNG + Rec.601 luma**: Pure-Python PNG reader (`0/2/3/4/6` color types, `1/2/4/8/16`-bit, standard + Adam7) converts only active scanlines using `Y = (77·R + 150·G + 29·B) >> 8` to reject composite chroma fringing.
2. **Auto-geometry & range**: Normalizes `[black..white]` → `[0..1]`, finds top/bottom edges & tilt, avoids fake CRT scanline gaps, tracks per-line HSYNC jitter if > 0.25 px, and gets exact horizontal pixel pitch from rising-to-rising pillar edges: `s_b = (R_rise − L_rise) / 312` (immune to pulse-width bias).
3. **Crisp vs. analog/filtered path**:
   - Crisp digital RGB (`s_b ≤ 1.5` or rise width `≤ 0.40` MZ px) samples pixel centers directly.
   - Filtered captures resample scanlines to `4×` MZ-pixel resolution and fit a 1D forward channel `clip(amp · (box * exp(−t/τ) * gauss(σ)), 0, 1)^(1/γ)` with pure-Python Nelder–Mead—first blindly from clean `Col 0` / `Col 39` step edges, then self-supervised on Screen 1's busiest scanlines.
4. **16-state Viterbi + neighbor-aware reranking**: Finds the global minimum-error 320-bit scanlines across a 5-bit sliding window (`16` states × `2` transitions), then reranks uncertain SYSROM cells using exact continuous pixel error including left/right neighbor bits.
5. **Confirmed-SYSROM feedback**: Once `sysrom.bin` passes hardware CRC32, its 262,144 known bits across Screens 2–5 are fed back to lock `(dx, σ, τ, γ, amp)` and measure empirical mean and variance `(μ, σ²)` for all 32 5-bit patterns. Re-running heteroscedastic Gaussian NLL Viterbi (`½·[(x − μ)² / σ² + ln σ²]`) catches nonlinear edge-bleed cases (e.g., `1111110` next to `Col 39`'s `11111111`, where `111[1]111` stays ≥ 254 while `111[0]111` dips ≤ 230), and a conservative twin check resolves any remaining low-margin (`< 12`) CG-ROM bit if its cross-bank (`ci ⊕ 256`) or exact-inverse (`~cj`) twin strongly agrees (`margin > 30`).

## Tool origin
These tools were developed using LLM assistance. The goal was to be able to dump the ROM contents without using a soldering iron or a screwdriver.
