#!/usr/bin/env python3
import wave
import struct

SAMPLE_RATE = 44100

def make_pulse(high_us, low_us):
    n_high = round(SAMPLE_RATE * high_us / 1_000_000)
    n_low = round(SAMPLE_RATE * low_us / 1_000_000)
    return struct.pack(f'<{n_high + n_low}h', *([28000]*n_high + [-28000]*n_low))

SHORT = make_pulse(240, 264)
LONG  = make_pulse(464, 494)

def encode_byte(b):
    bits = [LONG]
    for i in range(7, -1, -1):
        bits.append(LONG if (b >> i) & 1 else SHORT)
    return b''.join(bits)

def encode_block(data_bytes):
    checksum = sum(bin(b).count('1') for b in data_bytes) & 0xFFFF
    chk_bytes = struct.pack('>H', checksum)
    payload = b''.join(encode_byte(b) for b in data_bytes) + b''.join(encode_byte(b) for b in chk_bytes)
    gap = SHORT * 256
    return payload + gap + payload + LONG

ORG = 0x1200
code = bytearray()
labels = {}
fixups = []

def emit(*bs):
    code.extend(bs)

def label(name):
    labels[name] = ORG + len(code)

def jr(op, target):
    emit(op, 0x00)
    fixups.append((len(code) - 1, 'rel', target))

def call(target):
    emit(0xCD, 0x00, 0x00)
    fixups.append((len(code) - 2, 'abs', target))

emit(0x31, 0x00, 0x12)                         # LD SP,$1200
emit(0x21, 0xFF, 0xFF, 0x22, 0x02, 0x16, 0x22, 0x04, 0x16) # CRC = $FFFFFFFF
emit(0x21, 0x00, 0x00)                         # LD HL,$0000
emit(0x3E, 0x21, 0x32, 0x00, 0x16)             # LD A,$21 ('1'); LD ($1600),A

label('SCREEN_LOOP')
emit(0x11, 0x00, 0xD0, 0x0E, 0x19)             # LD DE,$D000; LD C,25

label('ROW_LOOP')
call('PUT_INV_DE')
emit(0x13, 0x79, 0xFE, 0x19)                   # INC DE; LD A,C; CP 25 (Row 0?)
jr(0x20, 'NOT_ROW0')
call('DRAW_TOP_TAG')                           # Draws "(oN.png)" at Cols 1..8
emit(0x06, 0x1E)                               # LD B,30
jr(0x18, 'COL_LOOP')

label('NOT_ROW0')
emit(0xFE, 0x01)                               # CP 1 (Row 24?)
emit(0x06, 0x26)                               # LD B,38
jr(0x20, 'COL_LOOP')
emit(0x06, 0x1A)                               # LD B,26

label('COL_LOOP')
emit(0x7C, 0xFE, 0x02)                         # LD A,H; CP 2
jr(0x30, 'ROM_PHASE')

emit(0x7D, 0x12, 0xCB, 0x44, 0x3E, 0x70)       # CG-ROM phase
jr(0x28, 'WRITE_COL')
emit(0x3E, 0xF0)
jr(0x18, 'WRITE_COL')

label('ROM_PHASE')
emit(0x7C, 0xFE, 0x12)                         # LD A,H; CP $12
jr(0x30, 'BLANK_CELL')
emit(0xE5, 0x25, 0x25, 0x7E, 0xE1)             # PUSH HL; DEC H; DEC H; LD A,(HL); POP HL
call('CRC_ADD')
emit(0xCB, 0x7F)
jr(0x20, 'UPPER_HALF')
emit(0x12, 0x3E, 0x70)                         # $00..$7F -> Bank 0 ($70)
jr(0x18, 'WRITE_COL')

label('UPPER_HALF')
emit(0xFE, 0xEF)
jr(0x38, 'BANK1_KEEP')
emit(0xD6, 0xEE)                               # $EF..$FF -> $01..$11 in Bank 1
label('BANK1_KEEP')
emit(0x12, 0x3E, 0xF0)                         # $80..$FF -> Bank 1 ($F0)
jr(0x18, 'WRITE_COL')

label('BLANK_CELL')
emit(0xAF, 0x12, 0x3E, 0x70)

label('WRITE_COL')
emit(0xD5, 0xCB, 0xDA, 0x12, 0xD1)
emit(0x23, 0x13, 0x10, 0x00)
fixups.append((len(code) - 1, 'rel', 'COL_LOOP'))

emit(0x79, 0xFE, 0x01)
jr(0x20, 'ROW_END')
call('DRAW_TAG')                               # Draw "(SCREEN N/5)"
emit(0x3A, 0x00, 0x16, 0xFE, 0x25)             # Screen 5?
jr(0x20, 'ROW_END')
call('DRAW_CRC')                               # Draw "(SYSROM CRC32=XXXXXXXX)"

label('ROW_END')
call('PUT_INV_DE')
emit(0x13, 0x0D)
emit(0xC2, 0x00, 0x00)                         # JP NZ,ROW_LOOP
fixups.append((len(code) - 2, 'abs', 'ROW_LOOP'))

call('WAITKEY')
emit(0x3A, 0x00, 0x16, 0x3C, 0x32, 0x00, 0x16)
emit(0x7C, 0xFE, 0x12)
emit(0xDA, 0x00, 0x00)                         # JP C,SCREEN_LOOP
fixups.append((len(code) - 2, 'abs', 'SCREEN_LOOP'))
emit(0xC3, 0xAD, 0x00)

label('CRC_ADD')
emit(0xF5, 0xC5, 0xE5)
emit(0x21, 0x02, 0x16, 0xAE, 0x77, 0x06, 0x08)
label('CRC_BIT')
emit(0x21, 0x05, 0x16, 0xCB, 0x3E, 0x2B, 0xCB, 0x1E, 0x2B, 0xCB, 0x1E, 0x2B, 0xCB, 0x1E)
jr(0x30, 'CRC_NEXT')
for off_c, poly in ((0x02, 0x20), (0x03, 0x83), (0x04, 0xB8), (0x05, 0xED)):
    emit(0x3A, off_c, 0x16, 0xEE, poly, 0x32, off_c, 0x16)
label('CRC_NEXT')
emit(0x10, 0x00)
fixups.append((len(code) - 1, 'rel', 'CRC_BIT'))
emit(0xE1, 0xC1, 0xF1, 0xC9)

label('DRAW_TOP_TAG')
emit(0xE5, 0x21, 0x00, 0x00)
fixups.append((len(code) - 2, 'abs', 'TOP_PAIRS'))
emit(0x06, 0x08)
label('TOP_LOOP')
emit(0x7E, 0xFE, 0xFF)
jr(0x20, 'TOP_CHAR')
emit(0x3A, 0x00, 0x16)
label('TOP_CHAR')
emit(0x12, 0x23)
emit(0x7E)
emit(0xD5, 0xCB, 0xDA, 0x12, 0xD1)
emit(0x23, 0x13, 0x10, 0x00)
fixups.append((len(code) - 1, 'rel', 'TOP_LOOP'))
emit(0xE1, 0xC9)

label('DRAW_TAG')
emit(0xE5, 0x21, 0x00, 0x00)
fixups.append((len(code) - 2, 'abs', 'TAG_STR'))
emit(0x06, 0x0C)
label('TAG_LOOP')
emit(0x7E, 0xFE, 0xFF)
jr(0x20, 'TAG_CHAR')
emit(0x3A, 0x00, 0x16)
label('TAG_CHAR')
call('PUT_INV_CHAR')
emit(0x23, 0x13, 0x10, 0x00)
fixups.append((len(code) - 1, 'rel', 'TAG_LOOP'))
emit(0xE1, 0xC9)

label('DRAW_CRC')
emit(0xE5, 0xD5, 0x11, 0xC1, 0xD3, 0x21, 0x00, 0x00)
fixups.append((len(code) - 2, 'abs', 'CRC_PRE'))
emit(0x06, 0x0E)
label('PRE_LOOP')
emit(0x7E)
call('PUT_INV_CHAR')
emit(0x23, 0x13, 0x10, 0x00)
fixups.append((len(code) - 1, 'rel', 'PRE_LOOP'))
emit(0x21, 0x05, 0x16, 0x06, 0x04)
label('HEX_LOOP')
emit(0x7E, 0x2F, 0x0F, 0x0F, 0x0F, 0x0F)
call('PUT_NIB')
emit(0x13, 0x7E, 0x2F)
call('PUT_NIB')
emit(0x13, 0x2B, 0x10, 0x00)
fixups.append((len(code) - 1, 'rel', 'HEX_LOOP'))
emit(0x3E, 0x69)                               # ')' ($69)
call('PUT_INV_CHAR')
emit(0xD1, 0xE1, 0xC9)

label('PUT_NIB')
emit(0xE6, 0x0F, 0xFE, 0x0A)
jr(0x38, 'IS_DIG')
emit(0xD6, 0x09)
jr(0x18, 'PUT_INV_CHAR')
label('IS_DIG')
emit(0xC6, 0x20)
label('PUT_INV_CHAR')
emit(0x12, 0xD5, 0xCB, 0xDA, 0x3E, 0x07, 0x12, 0xD1, 0xC9)

# "(oN.png)" -> '('=($68,$07), 'o'=($0F,$87), N=($FF,$07), '.'=($2E,$07), 'p'=($10,$87), 'n'=($0E,$87), 'g'=($07,$87), ')'=($69,$07)
label('TOP_PAIRS')
emit(0x68, 0x07, 0x0F, 0x87, 0xFF, 0x07, 0x2E, 0x07, 0x10, 0x87, 0x0E, 0x87, 0x07, 0x87, 0x69, 0x07)
# "(SCREEN N/5)" -> '('=$68, '/'=$2D, ')'=$69
label('TAG_STR')
emit(0x68, 0x13, 0x03, 0x12, 0x05, 0x05, 0x0E, 0x00, 0xFF, 0x2D, 0x25, 0x69)
# "(SYSROM CRC32=" -> '('=$68, '='=$2B
label('CRC_PRE')
emit(0x68, 0x13, 0x19, 0x13, 0x12, 0x0F, 0x0D, 0x00, 0x03, 0x12, 0x03, 0x23, 0x22, 0x2B)

label('PUT_INV_DE')
emit(0xAF, 0x12, 0xCB, 0xDA, 0x3E, 0x07, 0x12, 0xCB, 0x9A, 0xC9)

label('WAITKEY')
emit(0xE5)
emit(0xCD, 0x1B, 0x00, 0xB7, 0x20, 0xFA)
emit(0xCD, 0x1B, 0x00, 0xB7, 0x28, 0xFA)
emit(0xE1, 0xC9)

for off, kind, target in fixups:
    addr = labels[target]
    if kind == 'abs':
        struct.pack_into('<H', code, off, addr)
    else:
        rel = addr - (ORG + off + 1)
        assert -128 <= rel <= 127, f"Relative jump out of range: {rel}"
        code[off] = rel & 0xFF

z80_code = bytes(code)

header = bytearray(128)
header[0] = 0x01
header[1:18] = (b'DUMP5CRC\x0D' + b' ' * 8)[:17]
struct.pack_into('<HHH', header, 0x12, len(z80_code), ORG, ORG)

audio = bytearray()
audio += SHORT * 10000 + LONG * 40 + SHORT * 40 + LONG + encode_block(header)
audio += SHORT * 10000 + LONG * 20 + SHORT * 20 + LONG + encode_block(z80_code)

with wave.open('mz700_5side_dump.wav', 'wb') as wf:
    wf.setnchannels(1)
    wf.setsampwidth(2)
    wf.setframerate(SAMPLE_RATE)
    wf.writeframes(audio)

print(f"Generated standalone mz700_5side_dump.wav ({len(z80_code)} bytes) successfully!")
