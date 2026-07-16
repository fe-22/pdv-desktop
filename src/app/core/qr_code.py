from __future__ import annotations


_LOW_ECC_FORMAT_BITS = 0b01
_FORMAT_GENERATOR = 0x537
_FORMAT_MASK = 0x5412

# Version: (data codewords, error correction codewords, alignment pattern centers)
# Low error correction is enough for short internal sale identifiers and keeps
# the printed symbol compact on thermal receipts.
_VERSION_INFO: dict[int, tuple[int, int, list[int]]] = {
    1: (19, 7, []),
    2: (34, 10, [6, 18]),
    3: (55, 15, [6, 22]),
    4: (80, 20, [6, 26]),
}

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256


def make_qr_matrix(payload: str) -> list[list[bool]]:
    """Return a QR Code matrix for a short UTF-8 payload.

    This intentionally supports QR versions 1-4 with low error correction,
    which is more than enough for values like ``VENDA-123`` used by receipts.
    The returned matrix does not include the quiet-zone border.
    """
    data = str(payload or "").encode("utf-8")
    version = _pick_version(len(data))
    data_codewords, ec_codewords, alignment_centers = _VERSION_INFO[version]
    codewords = _encode_data(data, data_codewords)
    codewords.extend(_reed_solomon_remainder(codewords, ec_codewords))

    base, reserved = _function_patterns(version, alignment_centers)
    data_bits = _codewords_to_bits(codewords)
    best_matrix: list[list[bool]] | None = None
    best_penalty: int | None = None

    for mask in range(8):
        matrix = [row[:] for row in base]
        _draw_data_bits(matrix, reserved, data_bits, mask)
        _draw_format_bits(matrix, mask)
        penalty = _penalty_score(matrix)
        if best_penalty is None or penalty < best_penalty:
            best_penalty = penalty
            best_matrix = matrix

    if best_matrix is None:
        raise ValueError("Nao foi possivel gerar QR Code.")
    return [[bool(cell) for cell in row] for row in best_matrix]


def _pick_version(byte_count: int) -> int:
    for version, (data_codewords, _, _) in _VERSION_INFO.items():
        # Byte mode uses 4 mode bits, 8 count bits for versions 1-9, then data.
        if 4 + 8 + byte_count * 8 <= data_codewords * 8:
            return version
    raise ValueError("Payload muito grande para QR Code de cupom.")


def _encode_data(data: bytes, data_codewords: int) -> list[int]:
    bits: list[int] = []
    _append_bits(bits, 0b0100, 4)  # byte mode
    _append_bits(bits, len(data), 8)
    for byte in data:
        _append_bits(bits, byte, 8)

    capacity = data_codewords * 8
    bits.extend([0] * min(4, capacity - len(bits)))
    while len(bits) % 8:
        bits.append(0)

    codewords = [_bits_to_int(bits[i : i + 8]) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(codewords) < data_codewords:
        codewords.append(pad)
        pad = 0x11 if pad == 0xEC else 0xEC
    return codewords


def _append_bits(out: list[int], value: int, count: int) -> None:
    for i in range(count - 1, -1, -1):
        out.append((value >> i) & 1)


def _bits_to_int(bits: list[int]) -> int:
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def _codewords_to_bits(codewords: list[int]) -> list[int]:
    bits: list[int] = []
    for codeword in codewords:
        _append_bits(bits, codeword, 8)
    return bits


def _init_galois_field() -> None:
    if _GF_EXP[0]:
        return
    value = 1
    for i in range(255):
        _GF_EXP[i] = value
        _GF_LOG[value] = i
        value <<= 1
        if value & 0x100:
            value ^= 0x11D
    for i in range(255, len(_GF_EXP)):
        _GF_EXP[i] = _GF_EXP[i - 255]


def _gf_multiply(a: int, b: int) -> int:
    if not a or not b:
        return 0
    _init_galois_field()
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _reed_solomon_divisor(degree: int) -> list[int]:
    _init_galois_field()
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_multiply(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_multiply(root, 0x02)
    return result


def _reed_solomon_remainder(data: list[int], degree: int) -> list[int]:
    divisor = _reed_solomon_divisor(degree)
    result = [0] * degree
    for byte in data:
        factor = byte ^ result.pop(0)
        result.append(0)
        for i, coefficient in enumerate(divisor):
            result[i] ^= _gf_multiply(coefficient, factor)
    return result


def _function_patterns(
    version: int,
    alignment_centers: list[int],
) -> tuple[list[list[bool | None]], list[list[bool]]]:
    size = 17 + version * 4
    matrix: list[list[bool | None]] = [[None] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def set_function(x: int, y: int, dark: bool) -> None:
        if 0 <= x < size and 0 <= y < size:
            matrix[y][x] = bool(dark)
            reserved[y][x] = True

    def draw_finder(left: int, top: int) -> None:
        for dy in range(-1, 8):
            for dx in range(-1, 8):
                x = left + dx
                y = top + dy
                if not (0 <= x < size and 0 <= y < size):
                    continue
                dark = (
                    0 <= dx <= 6
                    and 0 <= dy <= 6
                    and (dx in (0, 6) or dy in (0, 6) or (2 <= dx <= 4 and 2 <= dy <= 4))
                )
                set_function(x, y, dark)

    def draw_alignment(cx: int, cy: int) -> None:
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                set_function(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)

    draw_finder(0, 0)
    draw_finder(size - 7, 0)
    draw_finder(0, size - 7)

    for i in range(8, size - 8):
        set_function(i, 6, i % 2 == 0)
        set_function(6, i, i % 2 == 0)

    for cy in alignment_centers:
        for cx in alignment_centers:
            if matrix[cy][cx] is None:
                draw_alignment(cx, cy)

    _reserve_format_bits(set_function, size)
    set_function(8, size - 8, True)
    return matrix, reserved


def _reserve_format_bits(set_function, size: int) -> None:
    for i in range(15):
        for x, y in _format_bit_positions(i, size):
            set_function(x, y, False)


def _format_bit_positions(i: int, size: int) -> list[tuple[int, int]]:
    positions: list[tuple[int, int]] = []

    if i < 6:
        positions.append((8, i))
    elif i < 8:
        positions.append((8, i + 1))
    else:
        positions.append((8, size - 15 + i))

    if i < 8:
        positions.append((size - 1 - i, 8))
    elif i == 8:
        positions.append((7, 8))
    else:
        positions.append((14 - i, 8))

    return positions


def _draw_format_bits(matrix: list[list[bool | None]], mask: int) -> None:
    size = len(matrix)
    bits = _format_bits(mask)
    for i in range(15):
        dark = ((bits >> i) & 1) != 0
        for x, y in _format_bit_positions(i, size):
            matrix[y][x] = dark


def _format_bits(mask: int) -> int:
    data = (_LOW_ECC_FORMAT_BITS << 3) | int(mask)
    remainder = data << 10
    while remainder.bit_length() >= 11:
        remainder ^= _FORMAT_GENERATOR << (remainder.bit_length() - 11)
    return ((data << 10) | remainder) ^ _FORMAT_MASK


def _draw_data_bits(
    matrix: list[list[bool | None]],
    reserved: list[list[bool]],
    data_bits: list[int],
    mask: int,
) -> None:
    size = len(matrix)
    bit_index = 0
    upward = True
    x = size - 1

    while x > 0:
        if x == 6:
            x -= 1

        for offset in range(size):
            y = size - 1 - offset if upward else offset
            for xx in (x, x - 1):
                if reserved[y][xx]:
                    continue
                dark = bit_index < len(data_bits) and data_bits[bit_index] == 1
                bit_index += 1
                if _mask_condition(mask, xx, y):
                    dark = not dark
                matrix[y][xx] = dark

        upward = not upward
        x -= 2


def _mask_condition(mask: int, x: int, y: int) -> bool:
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (x // 3 + y // 2) % 2 == 0
    if mask == 5:
        return (x * y) % 2 + (x * y) % 3 == 0
    if mask == 6:
        return ((x * y) % 2 + (x * y) % 3) % 2 == 0
    if mask == 7:
        return ((x + y) % 2 + (x * y) % 3) % 2 == 0
    raise ValueError("Mascara QR invalida.")


def _penalty_score(matrix: list[list[bool | None]]) -> int:
    solid = [[bool(cell) for cell in row] for row in matrix]
    size = len(solid)
    score = 0

    for row in solid:
        score += _line_penalty(row)
    for x in range(size):
        score += _line_penalty([solid[y][x] for y in range(size)])

    for y in range(size - 1):
        for x in range(size - 1):
            color = solid[y][x]
            if solid[y][x + 1] == color and solid[y + 1][x] == color and solid[y + 1][x + 1] == color:
                score += 3

    finder = [True, False, True, True, True, False, True, False, False, False, False]
    reverse_finder = list(reversed(finder))
    for row in solid:
        score += _finder_penalty(row, finder, reverse_finder)
    for x in range(size):
        score += _finder_penalty([solid[y][x] for y in range(size)], finder, reverse_finder)

    dark = sum(1 for row in solid for cell in row if cell)
    total = size * size
    score += (abs(dark * 20 - total * 10) // total) * 10
    return score


def _line_penalty(line: list[bool]) -> int:
    score = 0
    run_color = line[0]
    run_len = 1
    for color in line[1:]:
        if color == run_color:
            run_len += 1
            continue
        if run_len >= 5:
            score += 3 + (run_len - 5)
        run_color = color
        run_len = 1
    if run_len >= 5:
        score += 3 + (run_len - 5)
    return score


def _finder_penalty(line: list[bool], finder: list[bool], reverse_finder: list[bool]) -> int:
    score = 0
    width = len(finder)
    for i in range(len(line) - width + 1):
        segment = line[i : i + width]
        if segment == finder or segment == reverse_finder:
            score += 40
    return score
