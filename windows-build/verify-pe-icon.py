"""Compare every embedded icon frame with the generated ICO; no shell fallback."""
from pathlib import Path
import ctypes
import os
import struct
import sys


def verify(executable, icon_path):
    if os.name != 'nt': raise SystemExit('Native Windows resource loader required')
    api = ctypes.windll.kernel32
    api.LoadLibraryExW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_uint32]
    api.LoadLibraryExW.restype = ctypes.c_void_p
    api.FindResourceW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    api.FindResourceW.restype = ctypes.c_void_p
    api.SizeofResource.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    api.SizeofResource.restype = ctypes.c_uint32
    api.LoadResource.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    api.LoadResource.restype = ctypes.c_void_p
    api.LockResource.argtypes = [ctypes.c_void_p]
    api.LockResource.restype = ctypes.c_void_p
    api.FreeLibrary.argtypes = [ctypes.c_void_p]
    api.FreeLibrary.restype = ctypes.c_int
    module = api.LoadLibraryExW(str(Path(executable).resolve()), None, 2)
    if not module: raise OSError('Cannot map PE resources')
    def resource(kind, identifier):
        entry = api.FindResourceW(module, identifier, kind)
        if not entry: raise ValueError(f'Missing icon resource {kind}/{identifier}')
        size = api.SizeofResource(module, entry)
        pointer = api.LockResource(api.LoadResource(module, entry))
        if not pointer or not size: raise ValueError('Empty PE icon resource')
        return ctypes.string_at(pointer, size)
    try:
        ico = Path(icon_path).read_bytes()
        group = resource(14, 1)  # PyInstaller's app icon group.
        assert group[:6] == ico[:6], 'Wrong icon frame count/type'
        reserved, kind, count = struct.unpack_from('<HHH', ico)
        assert reserved == 0 and kind == 1 and count > 0
        assert len(group) == 6 + count * 14
        for index in range(count):
            source_entry = struct.unpack_from('<BBBBHHII', ico, 6+index*16)
            pe_entry = struct.unpack_from('<BBBBHHIH', group, 6+index*14)
            assert source_entry[:7] == pe_entry[:7], f'Wrong icon frame metadata {index}'
            size, offset = source_entry[6:]
            assert resource(3, pe_entry[7]) == ico[offset:offset+size], f'Wrong custom image frame {index}'
        print(f'Exact embedded ICO identity: {count} generated frames PASS')
    finally:
        api.FreeLibrary(module)

if __name__ == '__main__': verify(*sys.argv[1:])
