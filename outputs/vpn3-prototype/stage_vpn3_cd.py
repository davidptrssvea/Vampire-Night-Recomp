import argparse
import ctypes
import os
from pathlib import Path
import re
import struct


CHD_MAGIC = b"MComprHD"
REQUIRED_GAME_FILES = ("0CFLIST.DIR", "FS/ST1.AFS", "FS/SND_SE.BIN")


class ChdTrack:
    def __init__(self, path, dll):
        with path.open("rb") as stream:
            header = stream.read(64)
        if len(header) != 64 or header[:8] != CHD_MAGIC or int.from_bytes(header[12:16], "big") != 5:
            raise ValueError("Expected a CHD version 5 image")
        self.hunk_size, self.unit_size = struct.unpack_from(">II", header, 56)
        if self.unit_size not in (2048, 2448) or not self.hunk_size or self.hunk_size % self.unit_size:
            raise ValueError("Unsupported CD sector layout")
        self.sectors = struct.unpack_from(">Q", header, 32)[0] // self.unit_size
        self.dll = ctypes.CDLL(str(dll.resolve()))
        self.dll.chd_read.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
        self.dll.chd_close.argtypes = [ctypes.c_void_p]
        self.dll.chd_close.restype = None
        self.handle = ctypes.c_void_p()
        self.file = None
        if os.name == "nt":
            # The bundled libchdr shares the Universal CRT. Open the path as UTF-16.
            self.crt = ctypes.CDLL("ucrtbase", use_errno=True)
            self.crt._wfopen.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
            self.crt._wfopen.restype = ctypes.c_void_p
            self.crt.fclose.argtypes = [ctypes.c_void_p]
            self.dll.chd_open_file.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
                                               ctypes.POINTER(ctypes.c_void_p)]
            self.file = self.crt._wfopen(str(path), "rb")
            if not self.file:
                error = ctypes.get_errno()
                raise OSError(error, os.strerror(error), str(path))
            result = self.dll.chd_open_file(self.file, 1, None, ctypes.byref(self.handle))
            if result:
                self.crt.fclose(self.file)
                self._check(result)
        else:
            self.dll.chd_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p,
                                         ctypes.POINTER(ctypes.c_void_p)]
            self._check(self.dll.chd_open(os.fsencode(path), 1, None, ctypes.byref(self.handle)))
        try:
            self.buffer = ctypes.create_string_buffer(self.hunk_size)
        except BaseException:
            self.__exit__()
            raise
        self.cached = -1

    @staticmethod
    def _check(error):
        if error:
            raise OSError(f"libchdr error {error}")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.dll.chd_close(self.handle)
        if self.file:
            self.crt.fclose(self.file)

    def raw_sector(self, sector):
        if not 0 <= sector < self.sectors:
            raise ValueError(f"Sector {sector} outside track")
        index, offset = divmod(sector * self.unit_size, self.hunk_size)
        if index != self.cached:
            self._check(self.dll.chd_read(self.handle, index, self.buffer))
            self.cached = index
        return self.buffer[offset:offset + self.unit_size]


def directory_entry(data):
    length = data[0]
    return (struct.unpack_from("<I", data, 2)[0], struct.unpack_from("<I", data, 10)[0],
            data[25] & 2, data[33:33 + data[32]], length)


class Iso9660:
    def __init__(self, disc):
        self.disc = disc
        for sector in range(16, min(200, disc.sectors)):
            raw = disc.raw_sector(sector)
            for offset in (0, 16, 24):
                if raw[offset:offset + 7] == b"\x01CD001\x01":
                    self.offset = offset
                    self.track_offset = sector - 16
                    self.root_lbn, self.root_length, *_ = directory_entry(raw[offset + 156:])
                    return
        raise ValueError("ISO 9660 volume descriptor not found")

    def extent(self, lbn, size):
        return b"".join(self.disc.raw_sector(self.track_offset + sector)[self.offset:self.offset + 2048]
                        for sector in range(lbn, lbn + (size + 2047) // 2048))[:size]

    def entries(self, recursive=False):
        seen = set()

        def walk(directory, lbn, length):
            if lbn in seen or length > 16 * 1024 * 1024:
                raise ValueError(f"Invalid ISO 9660 directory at sector {lbn}")
            seen.add(lbn)
            data = self.extent(lbn, length)
            cursor = 0
            while cursor < len(data):
                stride = data[cursor]
                if stride == 0:
                    cursor = (cursor // 2048 + 1) * 2048
                    continue
                record = data[cursor:cursor + stride]
                if len(record) < 34 or record[32] > len(record) - 33:
                    raise ValueError(f"Invalid ISO 9660 directory entry at sector {lbn}")
                start, size, is_directory, name, _ = directory_entry(record)
                cursor += stride
                if name in (b"\x00", b"\x01"):
                    continue
                name = name.decode("ascii").split(";", 1)[0].rstrip(".")
                if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
                    raise ValueError(f"Unsafe ISO 9660 file name {name!r}")
                path = directory / name
                yield path, start, size, is_directory
                if is_directory and recursive:
                    yield from walk(path, start, size)

        yield from walk(Path(), self.root_lbn, self.root_length)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("chd", type=Path)
    parser.add_argument("dll", type=Path)
    parser.add_argument("job", type=Path)
    parser.add_argument("--file", default="0CFLIST.DIR")
    parser.add_argument("--list-all", action="store_true")
    parser.add_argument("--extract-all", action="store_true")
    args = parser.parse_args()
    with ChdTrack(args.chd, args.dll) as disc:
        iso = Iso9660(disc)
        for path, start, size, is_directory in iso.entries(args.list_all or args.extract_all):
            print(path, start, size)
            if not is_directory and (args.extract_all or path.as_posix().casefold() == args.file.casefold()):
                destination = args.job / path
                destination.parent.mkdir(exist_ok=True, parents=True)
                with destination.open("wb") as file:
                    for sector in range(start, start + (size + 2047) // 2048, 256):
                        file.write(iso.extent(sector, min(256 * 2048, size - (sector - start) * 2048)))


if __name__ == "__main__":
    main()
