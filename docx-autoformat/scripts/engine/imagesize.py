# -*- coding: utf-8 -*-
"""纯 Python 读取图片的像素尺寸与 DPI —— 不依赖 Pillow。

排版只需要知道图片"多宽多高、每英寸多少点"，好按比例缩到版心以内。这点
信息全都在文件头里，读几十个字节就够了，没必要为此要求用户装 Pillow
（它带 C 扩展，在受限环境里经常装不上）。

Pillow 装了就用 Pillow（格式支持更全，比如 WebP、TIFF）；没装就走这里。
结果是：**必需依赖只剩 python-docx 一个。**

支持 PNG / JPEG / GIF / BMP —— 覆盖 Word 文档里实际会用的格式。
"""

import struct

DEFAULT_DPI = 96.0


def _png(f):
    # 8 字节签名 + 4 长度 + 'IHDR' + 宽(4) 高(4)
    head = f.read(24)
    if len(head) < 24 or head[:8] != b'\x89PNG\r\n\x1a\n':
        return None
    w, h = struct.unpack('>II', head[16:24])
    dpi_x = dpi_y = DEFAULT_DPI
    # pHYs 块存的是"每米多少像素"，遍历块表找它
    f.seek(8)
    while True:
        chunk = f.read(8)
        if len(chunk) < 8:
            break
        length, kind = struct.unpack('>I4s', chunk)
        if kind == b'pHYs':
            data = f.read(9)
            if len(data) == 9:
                ppu_x, ppu_y, unit = struct.unpack('>IIB', data)
                if unit == 1 and ppu_x and ppu_y:      # 1 = 米
                    dpi_x = ppu_x * 0.0254
                    dpi_y = ppu_y * 0.0254
            break
        if kind == b'IDAT':          # 图像数据开始，后面不会再有 pHYs
            break
        f.seek(length + 4, 1)        # 跳过数据和 CRC
    return w, h, dpi_x, dpi_y


def _jpeg(f):
    f.seek(0)
    if f.read(2) != b'\xff\xd8':
        return None
    dpi_x = dpi_y = DEFAULT_DPI
    while True:
        b = f.read(1)
        if not b:
            return None
        if b != b'\xff':
            continue
        # 连续的 0xFF 是填充，跳过
        marker = f.read(1)
        while marker == b'\xff':
            marker = f.read(1)
        if not marker:
            return None
        m = marker[0]
        if m in (0xd8, 0xd9) or 0xd0 <= m <= 0xd7:
            continue                                   # 无长度字段的标记
        raw = f.read(2)
        if len(raw) < 2:
            return None
        seglen = struct.unpack('>H', raw)[0]
        if m == 0xe0:                                  # APP0 / JFIF，取密度
            data = f.read(seglen - 2)
            if len(data) >= 12 and data[:5] == b'JFIF\x00':
                unit, dx, dy = data[7], struct.unpack('>H', data[8:10])[0], \
                    struct.unpack('>H', data[10:12])[0]
                if dx and dy:
                    if unit == 1:                      # 每英寸
                        dpi_x, dpi_y = float(dx), float(dy)
                    elif unit == 2:                    # 每厘米
                        dpi_x, dpi_y = dx * 2.54, dy * 2.54
            continue
        # SOF0..SOF15（跳过 DHT/JPG/DAC 这几个非 SOF 的）
        if 0xc0 <= m <= 0xcf and m not in (0xc4, 0xc8, 0xcc):
            data = f.read(seglen - 2)
            if len(data) < 5:
                return None
            h, w = struct.unpack('>HH', data[1:5])
            return w, h, dpi_x, dpi_y
        f.seek(seglen - 2, 1)


def _gif(f):
    f.seek(0)
    head = f.read(10)
    if len(head) < 10 or head[:3] != b'GIF':
        return None
    w, h = struct.unpack('<HH', head[6:10])
    return w, h, DEFAULT_DPI, DEFAULT_DPI


def _bmp(f):
    f.seek(0)
    head = f.read(30)
    if len(head) < 26 or head[:2] != b'BM':
        return None
    w, h = struct.unpack('<ii', head[18:26])
    dpi_x = dpi_y = DEFAULT_DPI
    if len(head) >= 30:
        f.seek(38)
        raw = f.read(8)
        if len(raw) == 8:
            ppm_x, ppm_y = struct.unpack('<ii', raw)
            if ppm_x > 0 and ppm_y > 0:
                dpi_x, dpi_y = ppm_x * 0.0254, ppm_y * 0.0254
    return w, abs(h), dpi_x, dpi_y


READERS = (_png, _jpeg, _gif, _bmp)


def get_size(path):
    """-> (宽px, 高px, dpi_x, dpi_y)；读不出来返回 None。

    优先用 Pillow（格式更全），没装就用内置解析器。"""
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
            dpi = im.info.get('dpi') or (DEFAULT_DPI, DEFAULT_DPI)
            dx = float(dpi[0] or DEFAULT_DPI)
            dy = float(dpi[1] if len(dpi) > 1 else dpi[0]) or DEFAULT_DPI
            return w, h, dx, dy
    except ImportError:
        pass
    except Exception:
        return None

    try:
        with open(path, 'rb') as f:
            for reader in READERS:
                try:
                    f.seek(0)
                    r = reader(f)
                except Exception:      # noqa: BLE001
                    r = None
                if r:
                    w, h, dx, dy = r
                    return w, h, dx or DEFAULT_DPI, dy or DEFAULT_DPI
    except OSError:
        return None
    return None


def size_cm(path):
    """-> (宽cm, 高cm)；读不出来返回 None。"""
    r = get_size(path)
    if not r:
        return None
    w, h, dx, dy = r
    return w / dx * 2.54, h / dy * 2.54
