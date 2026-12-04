"""Select the available performance CPU sets for a Windows child process."""

import ctypes
from ctypes import wintypes
import struct


def select_performance_cores(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.GetSystemCpuSetInformation.argtypes = (ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG),
                                                  wintypes.HANDLE, wintypes.ULONG)
    kernel.SetProcessDefaultCpuSets.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG), wintypes.ULONG)

    query_process = 0x1000
    set_process = 0x2000
    target = kernel.OpenProcess(query_process | set_process, False, pid)
    if not target:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        length = wintypes.ULONG()
        kernel.GetSystemCpuSetInformation(None, 0, ctypes.byref(length), target, 0)
        if not length.value:
            raise ctypes.WinError(ctypes.get_last_error())
        buffer = ctypes.create_string_buffer(length.value)
        if not kernel.GetSystemCpuSetInformation(buffer, length, ctypes.byref(length), target, 0):
            raise ctypes.WinError(ctypes.get_last_error())

        # Windows returns variable-length records. The prefix establishes each
        # record's bounds before we read the CpuSetInformation fields.
        prefix = struct.Struct("<II")
        info = struct.Struct("<IIIHBBBBBB")
        classes = {}
        offset = 0
        while offset < length.value:
            if length.value - offset < prefix.size:
                raise ValueError("Incomplete CPU set record header")
            size, kind = prefix.unpack_from(buffer, offset)
            if size < prefix.size or offset + size > length.value:
                raise ValueError("Invalid CPU set record size")
            if kind == 0:
                if size < info.size:
                    raise ValueError("Incomplete CPU set record")
                _, _, identifier, _, _, _, _, _, efficiency, state = info.unpack_from(buffer, offset)
                allocated = bool(state & 2)
                allocated_to_target = bool(state & 4)
                if not allocated or allocated_to_target:
                    classes.setdefault(efficiency, []).append(identifier)
            offset += size

        if len(classes) < 2:
            return 0
        selected = classes[max(classes)]
        identifiers = (wintypes.ULONG * len(selected))(*selected)
        if not kernel.SetProcessDefaultCpuSets(target, identifiers, len(selected)):
            raise ctypes.WinError(ctypes.get_last_error())
        return len(selected)
    finally:
        kernel.CloseHandle(target)
