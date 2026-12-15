"""Pure-Python ISO/IEC 18004 QR Code encoder (Byte mode, ECC Level M, Versions 1-20).

Zero third-party dependencies so FlowBench works identically from source and in
PyInstaller bundles. Renders crisp integer-scaled QR codes to Qt QImage/QPixmap.
"""
from __future__ import annotations

from typing import List, Tuple

# (ec_cw_per_block, g1_blocks, g1_data_cw, g2_blocks, g2_data_cw) for ECC Level M
_ECC_M_TABLE = {
    1:  (10, 1, 16, 0, 0),
    2:  (16, 1, 28, 0, 0),
    3:  (26, 1, 44, 0, 0),
    4:  (18, 2, 32, 0, 0),
    5:  (24, 2, 43, 0, 0),
    6:  (16, 4, 27, 0, 0),
    7:  (18, 4, 31, 0, 0),
    8:  (22, 2, 38, 2, 39),
    9:  (22, 3, 36, 2, 37),
    10: (26, 4, 43, 1, 44),
    11: (30, 1, 50, 4, 51),
    12: (22, 6, 36, 2, 37),
    13: (22, 8, 37, 1, 38),
    14: (24, 4, 40, 5, 41),
    15: (24, 5, 41, 5, 42),
    16: (28, 7, 45, 3, 46),
    17: (28, 10, 46, 1, 47),
    18: (26, 9, 43, 4, 44),
    19: (26, 3, 44, 11, 45),
    20: (26, 3, 41, 13, 42),
}

_ALIGNMENT_COORDS = {
    1:  (),
    2:  (6, 18),
    3:  (6, 22),
    4:  (6, 26),
    5:  (6, 30),
    6:  (6, 34),
    7:  (6, 22, 38),
    8:  (6, 24, 42),
    9:  (6, 26, 46),
    10: (6, 28, 50),
    11: (6, 30, 54),
    12: (6, 32, 58),
    13: (6, 34, 62),
    14: (6, 26, 46, 66),
    15: (6, 26, 48, 70),
    16: (6, 26, 50, 74),
    17: (6, 30, 54, 78),
    18: (6, 30, 56, 82),
    19: (6, 30, 58, 86),
    20: (6, 34, 62, 90),
}

# GF(256) with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11d)
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_remainder(data: List[int], ec_count: int) -> List[int]:
    gen = _rs_generator(ec_count)
    rem = list(data) + [0] * ec_count
    for i in range(len(data)):
        factor = rem[i]
        if factor != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], factor)
    return rem[len(data):]


def _select_version(byte_len: int) -> int:
    for version in range(1, 21):
        _ec, g1_b, g1_d, g2_b, g2_d = _ECC_M_TABLE[version]
        data_cw = g1_b * g1_d + g2_b * g2_d
        count_bits = 8 if version <= 9 else 16
        # 4-bit mode indicator + count_bits + payload bits
        needed_bits = 4 + count_bits + byte_len * 8
        if needed_bits <= data_cw * 8:
            return version
    raise ValueError(f"QR payload too large ({byte_len} bytes; max 666 bytes for Version 20 ECC-M)")


def _encode_data_codewords(payload: bytes, version: int) -> List[int]:
    _ec, g1_b, g1_d, g2_b, g2_d = _ECC_M_TABLE[version]
    total_data_cw = g1_b * g1_d + g2_b * g2_d
    capacity_bits = total_data_cw * 8
    count_bits = 8 if version <= 9 else 16

    bits: List[int] = []

    def append_bits(val: int, length: int) -> None:
        for shift in range(length - 1, -1, -1):
            bits.append((val >> shift) & 1)

    append_bits(0b0100, 4)  # Byte mode
    append_bits(len(payload), count_bits)
    for b in payload:
        append_bits(b, 8)

    # Terminator (up to 4 zero bits)
    term = min(4, capacity_bits - len(bits))
    append_bits(0, term)
    # Pad to byte boundary
    while len(bits) % 8 != 0:
        bits.append(0)

    codewords = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i:i + 8]:
            val = (val << 1) | b
        codewords.append(val)

    # Pad codewords alternating 0xEC, 0x11
    pad = (0xEC, 0x11)
    idx = 0
    while len(codewords) < total_data_cw:
        codewords.append(pad[idx & 1])
        idx += 1
    return codewords


def _interleave_blocks(data_cw: List[int], version: int) -> List[int]:
    ec_per_block, g1_b, g1_d, g2_b, g2_d = _ECC_M_TABLE[version]
    data_blocks: List[List[int]] = []
    ec_blocks: List[List[int]] = []
    pos = 0
    for _ in range(g1_b):
        blk = data_cw[pos:pos + g1_d]
        pos += g1_d
        data_blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_per_block))
    for _ in range(g2_b):
        blk = data_cw[pos:pos + g2_d]
        pos += g2_d
        data_blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_per_block))

    out: List[int] = []
    max_data = max(len(b) for b in data_blocks)
    for i in range(max_data):
        for blk in data_blocks:
            if i < len(blk):
                out.append(blk[i])
    for i in range(ec_per_block):
        for blk in ec_blocks:
            out.append(blk[i])
    return out


def _format_bits_ecc_m(mask: int) -> int:
    # ECC Level M indicator is 00 (2 bits), followed by 3-bit mask ID
    data = (0b00 << 3) | (mask & 0x7)
    rem = data << 10
    gen = 0b10100110111
    for bit in range(14, 9, -1):
        if rem & (1 << bit):
            rem ^= gen << (bit - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _version_bits(version: int) -> int:
    rem = version << 12
    gen = 0b1111100100101
    for bit in range(17, 11, -1):
        if rem & (1 << bit):
            rem ^= gen << (bit - 12)
    return (version << 12) | rem


def _build_base_matrix(version: int) -> Tuple[List[List[int]], List[List[bool]]]:
    size = 17 + 4 * version
    mat = [[0] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_fn(r: int, c: int, dark: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            mat[r][c] = 1 if dark else 0
            is_func[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_center = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_fn(r, c, in_outer and (on_border or in_center))

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Alignment patterns
    coords = _ALIGNMENT_COORDS[version]
    for r0 in coords:
        for c0 in coords:
            if is_func[r0][c0]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) != 1
                    set_fn(r0 + dr, c0 + dc, dark)

    # Timing patterns
    for i in range(8, size - 8):
        dark = (i % 2 == 0)
        if not is_func[6][i]:
            set_fn(6, i, dark)
        if not is_func[i][6]:
            set_fn(i, 6, dark)

    # Dark module
    set_fn(size - 8, 8, True)

    # Reserve format info areas
    for i in range(9):
        if not is_func[8][i]:
            set_fn(8, i, False)
        if not is_func[i][8]:
            set_fn(i, 8, False)
    for i in range(size - 8, size):
        set_fn(8, i, False)
    for i in range(size - 7, size):
        set_fn(i, 8, False)

    # Version info (versions >= 7)
    if version >= 7:
        vbits = _version_bits(version)
        for i in range(18):
            dark = bool((vbits >> i) & 1)
            r = i // 3
            c = size - 11 + (i % 3)
            set_fn(r, c, dark)
            set_fn(c, r, dark)

    return mat, is_func


def _place_codewords(mat: List[List[int]], is_func: List[List[bool]], codewords: List[int]) -> None:
    size = len(mat)
    bits: List[int] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bits.append((cw >> shift) & 1)

    bit_idx = 0
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for dc in (0, -1):
                c = col + dc
                if not is_func[row][c]:
                    mat[row][c] = bits[bit_idx] if bit_idx < len(bits) else 0
                    bit_idx += 1
        upward = not upward
        col -= 2


def _mask_condition(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2 + (r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2 + (r * c) % 3) % 2) == 0
    return (((r + c) % 2 + (r * c) % 3) % 2) == 0


def _apply_format(mat: List[List[int]], mask: int) -> None:
    size = len(mat)
    fbits = _format_bits_ecc_m(mask)
    # Bit 14 is MSB placed at (8, 0) / (size-1, 8)
    coords_a = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    coords_b = [
        (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
        (size - 5, 8), (size - 6, 8), (size - 7, 8),
        (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
        (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
    ]
    for i in range(15):
        bit = (fbits >> (14 - i)) & 1
        ra, ca = coords_a[i]
        rb, cb = coords_b[i]
        mat[ra][ca] = bit
        mat[rb][cb] = bit


def _penalty_score(mat: List[List[int]]) -> int:
    size = len(mat)
    score = 0

    # Rule 1: 5+ consecutive same-color modules in rows/cols
    for r in range(size):
        run_color = mat[r][0]
        run_len = 1
        for c in range(1, size):
            if mat[r][c] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    score += 3 + (run_len - 5)
                run_color = mat[r][c]
                run_len = 1
        if run_len >= 5:
            score += 3 + (run_len - 5)

    for c in range(size):
        run_color = mat[0][c]
        run_len = 1
        for r in range(1, size):
            if mat[r][c] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    score += 3 + (run_len - 5)
                run_color = mat[r][c]
                run_len = 1
        if run_len >= 5:
            score += 3 + (run_len - 5)

    # Rule 2: 2x2 blocks of same color
    for r in range(size - 1):
        row0 = mat[r]
        row1 = mat[r + 1]
        for c in range(size - 1):
            v = row0[c]
            if v == row0[c + 1] == row1[c] == row1[c + 1]:
                score += 3

    # Rule 3: finder-like pattern 1011101 with 4 zeros on either side
    pat1 = (1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0)
    pat2 = (0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1)
    for r in range(size):
        row = mat[r]
        for c in range(size - 10):
            seg = tuple(row[c:c + 11])
            if seg == pat1 or seg == pat2:
                score += 40
    for c in range(size):
        for r in range(size - 10):
            seg = tuple(mat[r + k][c] for k in range(11))
            if seg == pat1 or seg == pat2:
                score += 40

    # Rule 4: dark module balance
    dark = sum(sum(row) for row in mat)
    total = size * size
    pct = dark * 100.0 / total
    score += int(abs(pct - 50.0) // 5) * 10
    return score


def encode_qr(text: str) -> List[List[bool]]:
    """Encode ``text`` as UTF-8 bytes into a square boolean QR matrix (True = dark)."""
    payload = str(text or "").encode("utf-8")
    version = _select_version(len(payload))
    data_cw = _encode_data_codewords(payload, version)
    final_cw = _interleave_blocks(data_cw, version)
    base, is_func = _build_base_matrix(version)
    _place_codewords(base, is_func, final_cw)

    size = len(base)
    best_mat = None
    best_score = None
    for mask in range(8):
        cand = [row[:] for row in base]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and _mask_condition(mask, r, c):
                    cand[r][c] ^= 1
        _apply_format(cand, mask)
        sc = _penalty_score(cand)
        if best_score is None or sc < best_score:
            best_score = sc
            best_mat = cand

    return [[bool(cell) for cell in row] for row in best_mat]  # type: ignore[union-attr]


def render_qr_matrix_qimage(matrix: List[List[bool]], pixel_size: int = 260, quiet_zone: int = 4,
                            dark_color: str = "#111111", light_color: str = "#FFFFFF"):
    """Render a precomputed boolean QR matrix into a crisp integer-scaled Qt QImage."""
    from PySide6.QtGui import QColor, QImage, QPainter

    modules = len(matrix)
    total_modules = modules + quiet_zone * 2
    scale = max(2, int(pixel_size) // total_modules)
    img_size = total_modules * scale

    img = QImage(img_size, img_size, QImage.Format.Format_ARGB32)
    img.fill(QColor(light_color))
    painter = QPainter(img)
    painter.setPen(QColor(0, 0, 0, 0))
    painter.setBrush(QColor(dark_color))
    for r, row in enumerate(matrix):
        y = (r + quiet_zone) * scale
        for c, dark in enumerate(row):
            if dark:
                painter.fillRect((c + quiet_zone) * scale, y, scale, scale, QColor(dark_color))
    painter.end()
    return img


def render_qr_qimage(text: str, pixel_size: int = 260, quiet_zone: int = 4,
                     dark_color: str = "#111111", light_color: str = "#FFFFFF"):
    """Render ``text`` into a crisp integer-scaled Qt QImage with white quiet zone."""
    return render_qr_matrix_qimage(
        encode_qr(text),
        pixel_size=pixel_size,
        quiet_zone=quiet_zone,
        dark_color=dark_color,
        light_color=light_color,
    )
