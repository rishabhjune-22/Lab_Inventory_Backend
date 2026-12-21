#!/usr/bin/env python3
"""Minimal pure-Python QR Code SVG generator (ISO/IEC 18004, byte mode, ECC M, V1-V3)."""

from __future__ import annotations

# Version configs for Error Correction Level M:
# version -> (size, data_codewords, ec_codewords, alignment_centers)
_VERSIONS = {
    1: (21, 16, 10, ()),
    2: (25, 28, 16, (6, 18)),
    3: (29, 44, 26, (6, 22)),
}

# GF(256) with primitive polynomial 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        factor = [1, _EXP[i]]
        nxt = [0] * (len(poly) + 1)
        for j, a in enumerate(poly):
            for k, b in enumerate(factor):
                nxt[j + k] ^= _gf_mul(a, b)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ec_count: int) -> list[int]:
    gen = _rs_generator(ec_count)
    buf = list(data) + [0] * ec_count
    for i in range(len(data)):
        coef = buf[i]
        if coef != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], coef)
    return buf[len(data):]


def _encode_data(payload: bytes) -> tuple[int, list[int]]:
    length = len(payload)
    for version in (1, 2, 3):
        _, data_cw, ec_cw, _ = _VERSIONS[version]
        # Byte mode indicator (4 bits) + count (8 bits for V1-V9) + data + terminator (<=4)
        max_bytes = data_cw - 2
        if length <= max_bytes:
            bits: list[int] = []

            def append_bits(value: int, count: int) -> None:
                for shift in range(count - 1, -1, -1):
                    bits.append((value >> shift) & 1)

            append_bits(0b0100, 4)  # Byte mode
            append_bits(length, 8)
            for byte in payload:
                append_bits(byte, 8)
            remaining = data_cw * 8 - len(bits)
            append_bits(0, min(4, remaining))
            while len(bits) % 8 != 0:
                bits.append(0)
            codewords = [
                int("".join(str(b) for b in bits[i : i + 8]), 2)
                for i in range(0, len(bits), 8)
            ]
            pad_bytes = (0xEC, 0x11)
            idx = 0
            while len(codewords) < data_cw:
                codewords.append(pad_bytes[idx % 2])
                idx += 1
            ec = _rs_remainder(codewords, ec_cw)
            return version, codewords + ec
    raise ValueError("QR payload too long (max 42 bytes).")


def _place_finder(grid: list[list[int | None]], reserved: list[list[bool]], r: int, c: int) -> None:
    size = len(grid)
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            rr, cc = r + dr, c + dc
            if not (0 <= rr < size and 0 <= cc < size):
                continue
            if 0 <= dr <= 6 and 0 <= dc <= 6:
                is_border = dr in (0, 6) or dc in (0, 6)
                is_center = 2 <= dr <= 4 and 2 <= dc <= 4
                grid[rr][cc] = 1 if (is_border or is_center) else 0
            else:
                grid[rr][cc] = 0
            reserved[rr][cc] = True


def _place_alignment(grid: list[list[int | None]], reserved: list[list[bool]], r: int, c: int) -> None:
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            is_dark = max(abs(dr), abs(dc)) in (0, 2)
            grid[r + dr][c + dc] = 1 if is_dark else 0
            reserved[r + dr][c + dc] = True


def _build_base_matrix(version: int) -> tuple[list[list[int | None]], list[list[bool]]]:
    size, _, _, align = _VERSIONS[version]
    grid: list[list[int | None]] = [[None] * size for _ in range(size)]
    reserved: list[list[bool]] = [[False] * size for _ in range(size)]

    _place_finder(grid, reserved, 0, 0)
    _place_finder(grid, reserved, 0, size - 7)
    _place_finder(grid, reserved, size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        bit = 1 if i % 2 == 0 else 0
        grid[6][i] = bit
        grid[i][6] = bit
        reserved[6][i] = True
        reserved[i][6] = True

    # Alignment patterns (skip corners overlapping finder patterns)
    for r in align:
        for c in align:
            if not reserved[r][c]:
                _place_alignment(grid, reserved, r, c)

    # Dark module
    grid[4 * version + 9][8] = 1
    reserved[4 * version + 9][8] = True

    # Reserve format info areas
    for i in range(9):
        reserved[8][i] = True
        reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    return grid, reserved


def _place_data(grid: list[list[int | None]], reserved: list[list[bool]], codewords: list[int]) -> None:
    size = len(grid)
    bit_iter = ((cw >> shift) & 1 for cw in codewords for shift in range(7, -1, -1))
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[row][c]:
                    grid[row][c] = next(bit_iter, 0)
        col -= 2
        upward = not upward


def _format_bits(mask: int) -> int:
    # ECC level M = 0b00
    data = (0b00 << 3) | mask
    rem = data << 10
    poly = 0b10100110111
    for shift in range(14, 9, -1):
        if rem & (1 << shift):
            rem ^= poly << (shift - 10)
    return ((data << 10) | rem) ^ 0b101010000010010


def _apply_mask_and_format(
    base: list[list[int | None]],
    reserved: list[list[bool]],
    mask: int,
) -> list[list[int]]:
    size = len(base)
    matrix = [[0 if v is None else v for v in row] for row in base]
    for r in range(size):
        for c in range(size):
            if reserved[r][c]:
                continue
            invert = (
                (r + c) % 2 == 0 if mask == 0
                else r % 2 == 0 if mask == 1
                else c % 3 == 0 if mask == 2
                else (r + c) % 3 == 0 if mask == 3
                else (r // 2 + c // 3) % 2 == 0 if mask == 4
                else ((r * c) % 2 + (r * c) % 3) == 0 if mask == 5
                else (((r * c) % 2 + (r * c) % 3) % 2) == 0 if mask == 6
                else (((r + c) % 2 + (r * c) % 3) % 2) == 0
            )
            if invert:
                matrix[r][c] ^= 1

    fmt = _format_bits(mask)
    # Place 15 format bits (MSB index 14 down to LSB index 0)
    # Copy 1: around top-left finder
    tl_positions = (
        [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8)]
        + [(7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    )
    # Copy 2: bottom-left column and top-right row
    other_positions = (
        [(size - 1 - i, 8) for i in range(7)]
        + [(8, size - 8 + i) for i in range(8)]
    )
    for idx in range(15):
        bit = (fmt >> (14 - idx)) & 1
        r1, c1 = tl_positions[idx]
        r2, c2 = other_positions[idx]
        matrix[r1][c1] = bit
        matrix[r2][c2] = bit
    return matrix


def _penalty(matrix: list[list[int]]) -> int:
    size = len(matrix)
    score = 0
    # Rule 1: runs of 5+ same color
    for line in matrix + [[matrix[r][c] for r in range(size)] for c in range(size)]:
        run = 1
        for i in range(1, size):
            if line[i] == line[i - 1]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2
    # Rule 2: 2x2 blocks
    for r in range(size - 1):
        for c in range(size - 1):
            v = matrix[r][c]
            if v == matrix[r][c + 1] == matrix[r + 1][c] == matrix[r + 1][c + 1]:
                score += 3
    # Rule 3: finder-like patterns
    pat1 = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0]
    pat2 = [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1]
    for line in matrix + [[matrix[r][c] for r in range(size)] for c in range(size)]:
        for i in range(size - 10):
            seg = line[i : i + 11]
            if seg == pat1 or seg == pat2:
                score += 40
    # Rule 4: dark ratio
    dark = sum(sum(row) for row in matrix)
    pct = dark * 100 // (size * size)
    prev_5 = (pct // 5) * 5
    next_5 = prev_5 + 5
    score += min(abs(prev_5 - 50), abs(next_5 - 50)) * 2
    return score


def qr_matrix(text: str) -> list[list[int]]:
    version, codewords = _encode_data(text.encode("utf-8"))
    base, reserved = _build_base_matrix(version)
    _place_data(base, reserved, codewords)
    candidates = [_apply_mask_and_format(base, reserved, m) for m in range(8)]
    return min(candidates, key=_penalty)


def qr_svg(text: str, module_size: int = 6, quiet_zone: int = 4) -> str:
    matrix = qr_matrix(text)
    size = len(matrix)
    total = (size + quiet_zone * 2) * module_size
    rects = []
    for r, row in enumerate(matrix):
        for c, bit in enumerate(row):
            if bit:
                x = (c + quiet_zone) * module_size
                y = (r + quiet_zone) * module_size
                rects.append(f'<rect x="{x}" y="{y}" width="{module_size}" height="{module_size}"/>')
    body = "".join(rects)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'width="{total}" height="{total}" role="img" aria-label="QR code">'
        f'<rect width="100%" height="100%" fill="#ffffff"/>'
        f'<g fill="#111111">{body}</g></svg>'
    )
