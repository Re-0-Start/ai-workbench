"""Check PNG containers written by local exporters without decoding a second raster."""
import struct
import zlib


def png_size(path):
    """Return dimensions after checking framing and CRCs. Does not inflate the pixels."""
    with path.open("rb") as f:
        def read(n):
            data = f.read(n)
            if len(data) != n:
                raise ValueError("PNG 数据截断")
            return data

        if read(16) != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR":
            raise ValueError("PNG 文件头无效")
        header = read(13)
        width, height = struct.unpack(">II", header[:8])
        if (not 0 < width <= 0x7fffffff or not 0 < height <= 0x7fffffff
                or zlib.crc32(b"IHDR" + header) != int.from_bytes(read(4), "big")):
            raise ValueError("PNG 文件头损坏")
        has_data = ended = False
        while True:
            size, kind = struct.unpack(">I4s", read(8))
            if size > 0x7fffffff or not kind.isalpha() or kind == b"IHDR":
                raise ValueError("PNG 数据块无效")
            if kind == b"IEND":
                if size or not has_data or read(4) != b"\xaeB\x60\x82" or f.read(1):
                    raise ValueError("PNG 数据不完整或尾部异常")
                return width, height
            if kind == b"IDAT":
                if ended:
                    raise ValueError("PNG 图像数据块不连续")
                has_data |= size > 0
            elif has_data:
                ended = True
            crc = zlib.crc32(kind)
            while size:
                block = read(min(size, 65536))
                crc = zlib.crc32(block, crc)
                size -= len(block)
            if crc != int.from_bytes(read(4), "big"):
                raise ValueError("PNG 数据块校验失败")
