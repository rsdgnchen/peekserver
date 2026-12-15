"""QR 编解码与参考矩阵测试。"""

import unittest

import peekserver as ds


def _qr_ref_func_map(ver, size):
    """测试用：按标准重建功能图形掩码（与编码器独立书写，便于回归）。"""
    f = [[False] * size for _ in range(size)]

    def mark(r, c):
        if 0 <= r < size and 0 <= c < size:
            f[r][c] = True
    for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                mark(r0 + dr, c0 + dc)
    for i in range(8, size - 8):
        mark(6, i)
        mark(i, 6)
    if ver >= 2:
        for r in ds._QR_ALIGN[ver]:
            for c in ds._QR_ALIGN[ver]:
                if (r <= 7 and c <= 7) or (r <= 7 and c >= size - 8) or \
                        (r >= size - 8 and c <= 7):
                    continue
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        mark(r + dr, c + dc)
    mark(size - 8, 8)
    for i in range(6):
        mark(i, 8)
    mark(7, 8)
    mark(8, 8)
    mark(8, 7)
    for i in range(9, 15):
        mark(8, 14 - i)
    for i in range(8):
        mark(8, size - 1 - i)
    for i in range(8, 15):
        mark(size - 15 + i, 8)
    if ver >= 7:
        for i in range(18):
            a = size - 11 + i % 3
            b = i // 3
            mark(b, a)
            mark(a, b)
    return f


def _qr_decode_matrix(mod):
    """测试用解码器：反掩码 → 之字形读码 → 解交织 → RS 校验 → 段解析。"""
    size = len(mod)
    ver = (size - 17) // 4
    bits = 0
    for i in range(6):
        bits |= (1 if mod[i][8] else 0) << i
    bits |= (1 if mod[7][8] else 0) << 6
    bits |= (1 if mod[8][8] else 0) << 7
    bits |= (1 if mod[8][7] else 0) << 8
    for i in range(9, 15):
        bits |= (1 if mod[8][14 - i] else 0) << i
    data5 = (bits ^ 0x5412) >> 10
    if (data5 >> 3) != 0:
        raise AssertionError("ECC level is not M")
    mask = data5 & 7
    func = _qr_ref_func_map(ver, size)
    raw = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                upward = ((right + 1) & 2) == 0
                y = size - 1 - vert if upward else vert
                if not func[y][x]:
                    raw.append(1 if (mod[y][x] ^ ds._qr_mask(mask, y, x)) else 0)
        right -= 2
    ecc_len, groups = ds._QR_BLOCKS[ver]
    lens = []
    for n, d in groups:
        lens.extend([d] * n)
    total = sum(lens) + ecc_len * len(lens)
    cw = []
    for i in range(total):
        v = 0
        for b in raw[i * 8:(i + 1) * 8]:
            v = (v << 1) | b
        cw.append(v)
    nb = len(lens)
    blocks = [[] for _ in range(nb)]
    idx = 0
    for i in range(max(lens)):
        for b in range(nb):
            if i < lens[b]:
                blocks[b].append(cw[idx])
                idx += 1
    eccs = [[] for _ in range(nb)]
    for _i in range(ecc_len):
        for b in range(nb):
            eccs[b].append(cw[idx])
            idx += 1
    div = ds._qr_rs_divisor(ecc_len)
    stream = []
    for b in range(nb):
        if any(ds._qr_rs_remainder(blocks[b] + eccs[b], div)):
            raise AssertionError("bad ecc block")
        stream.extend(blocks[b])
    bits = []
    for byte in stream:
        for k in range(7, -1, -1):
            bits.append((byte >> k) & 1)
    pos = 0

    def take(n):
        nonlocal pos
        v = 0
        for _ in range(n):
            v = (v << 1) | bits[pos]
            pos += 1
        return v

    alnum = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
    out = []
    while pos + 4 <= len(bits):
        mode = take(4)
        if mode == 0:
            break
        if mode == 1:
            cnt = take(10 if ver <= 9 else 12 if ver <= 26 else 14)
            while cnt >= 3:
                out.append("%03d" % take(10))
                cnt -= 3
            if cnt == 2:
                out.append("%02d" % take(7))
            elif cnt == 1:
                out.append("%d" % take(4))
        elif mode == 2:
            cnt = take(9 if ver <= 9 else 11 if ver <= 26 else 13)
            while cnt >= 2:
                v = take(11)
                out.append(alnum[v // 45] + alnum[v % 45])
                cnt -= 2
            if cnt:
                out.append(alnum[take(6)])
        elif mode == 4:
            cnt = take(8 if ver <= 9 else 16)
            out.append(bytes(take(8) for _ in range(cnt)).decode("utf-8"))
        elif mode == 7:
            take(8)
        else:
            raise AssertionError("unsupported mode %d" % mode)
    return "".join(out)


# 外部参考实现（quickchart，ECC M、margin 0）生成的矩阵；它会把大写/数字段
# 切成 alphanumeric 多段，因此与我们的单段 byte 编码矩阵不同，但内容必须一致。
_QR_REF_P2 = (
    "1111111010111101001101000110101111111",
    "1000001001000011101101100110101000001",
    "1011101001011100011101010001101011101",
    "1011101011000001011000010101001011101",
    "1011101011100101001100111101001011101",
    "1000001011010001000100001110101000001",
    "1111111010101010101010101010101111111",
    "0000000010011110010001010011100000000",
    "1000101110001011001110101100011111001",
    "0101110110001010101100000110101010010",
    "0110011011110000110000111001011100100",
    "0000110111001100011101010001100000110",
    "1000001100001101000111000010101000011",
    "0100100101111000111100011111010111001",
    "0101101100010101001011110001110101100",
    "1100100100111011100001010010000000100",
    "1010111010011100100110111101011111101",
    "0111100000000100001101000010101010010",
    "0001101100101111010010011111011100100",
    "1100000111010101111001010001110000110",
    "1001111000100110000110100010001000000",
    "0001010111101010101100011101000110001",
    "1100101110001001010011110001010111100",
    "0101000011110101111001010011100111100",
    "1000101010000000001111001100011111101",
    "1100100100001110100100000010101010000",
    "0010111001010010110011111001001100100",
    "0010110100101010011011010011111000100",
    "1110101011110111000010100010111110010",
    "0000000010011000111100011101100010101",
    "1111111011100011001010110000101011000",
    "1000001001011101100001010011100011100",
    "1011101011101100100101111100111110101",
    "1011101000110010001010000011001100001",
    "1011101000111011010011111100101000100",
    "1000001000101101111101010001110110110",
    "1111111011100110000110100011011000011",
)


class TestQrCode(unittest.TestCase):
    """自写 QR 编码器。"""

    def test_reference_matrix_decodes(self):
        mod = [[c == "1" for c in row] for row in _QR_REF_P2]
        payload = "http://198.51.100.9:8080/s/" + "A" * 43 + "#c=ABCD"
        self.assertEqual(_qr_decode_matrix(mod), payload)

    def test_roundtrip_across_versions(self):
        seen = set()
        for size in (10, 20, 30, 50, 80, 110, 150, 200):
            payload = ("abcdefghij" * 40)[:size] + "#c=ABCD"
            ver, _mask, mod = ds._qr_matrix(payload)
            seen.add(ver)
            self.assertEqual(_qr_decode_matrix(mod), payload, payload[:20])
        self.assertGreaterEqual(len(seen), 5, "payload 长度应覆盖多个版本")

    def test_version_info_bits(self):
        payload = "https://example.com/" + "x" * 130 + "#c=ABCD"
        ver, _mask, mod = ds._qr_matrix(payload)
        self.assertGreaterEqual(ver, 7)
        expected = ds._qr_version_bits(ver)
        size = len(mod)
        for i in range(18):
            a = size - 11 + i % 3
            b = i // 3
            self.assertEqual(bool(mod[b][a]), bool((expected >> i) & 1))
            self.assertEqual(bool(mod[a][b]), bool((expected >> i) & 1))

    def test_svg_shape(self):
        payload = "https://example.com/s/AAAA#c=ABCD"
        ver, _mask, mod = ds._qr_matrix(payload)
        dim = len(mod) + 8
        svg = ds._qr_svg(payload)
        self.assertIn('xmlns="http://www.w3.org/2000/svg"', svg)
        self.assertIn('viewBox="0 0 %d %d"' % (dim, dim), svg)
        self.assertIn('shape-rendering="crispEdges"', svg)
        self.assertIn('<rect width="100%', svg)
        self.assertTrue(svg.split("<path")[1].startswith(' d="M'))

    def test_payload_too_long_raises(self):
        with self.assertRaises(ValueError):
            ds._qr_matrix("x" * 300)
