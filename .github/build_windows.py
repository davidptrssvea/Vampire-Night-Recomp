"""Build the offline package from this checkout and the pinned portable toolchain."""
import hashlib
import io
import os
from pathlib import Path
import struct
import subprocess
from zipfile import ZipFile, ZIP_DEFLATED

prototype = Path('outputs/vpn3-prototype')
portable = prototype / 'portable'
framework = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319'
build = Path('build-ci')
build.mkdir(exist_ok=True)
for name, symbols in [('bootstrap.exe', ''), ('installed-launcher.exe', 'INSTALLED_GAME'),
                      ('direct-play.exe', 'INSTALLED_GAME;DIRECT_PLAY')]:
    subprocess.run([framework/'csc.exe', '/nologo', '/target:winexe', '/platform:x64', '/optimize+',
                    '/reference:' + str(framework/'System.IO.Compression.dll'), '/reference:System.Windows.Forms.dll',
                    '/win32icon:' + str(prototype/'vampire-night-icon.ico'), '/out:' + str(build/name),
                    *(['/define:' + symbols] if symbols else []), portable/'bootstrap.cs'], check=True)

with ZipFile('toolchain.exe') as reference:
    sources = io.BytesIO()
    with ZipFile(io.BytesIO(reference.read('Source.zip'))) as old, ZipFile(sources, 'w', ZIP_DEFLATED) as new:
        for name in old.namelist():
            data = Path(name).read_bytes()
            if name.startswith('patches/') and data.replace(b'\r\n', b'\n') != old.read(name).replace(b'\r\n', b'\n'):
                raise ValueError('Refresh the pinned runtime before changing native patches')
            new.writestr(name, data)
    payload = io.BytesIO()
    with ZipFile(payload, 'w', ZIP_DEFLATED, compresslevel=5) as out:
        for name in reference.namelist():
            if name.startswith(('tools/', 'python/')):
                data = reference.read(name)
            elif name == 'Source.zip':
                data = sources.getvalue()
            elif name in ('installed-launcher.exe', 'direct-play.exe'):
                data = (build/name).read_bytes()
            elif name in ('setup.pyw', 'README.md'):
                data = (portable/name).read_bytes()
            else:
                data = Path(name).read_bytes()
            out.writestr(name, data)

stub = (build/'bootstrap.exe').read_bytes()
data = payload.getvalue()
trailer = struct.pack('<8sQ16s', b'VPN3ZIP1', len(stub), hashlib.sha256(data).hexdigest()[:16].encode())
target = Path('verified/Vampire-Night-Recomp-Windows.exe')
target.write_bytes(stub + data + trailer)
with ZipFile(target) as package:
    if package.testzip() or package.read('Source.zip') != sources.getvalue():
        raise ValueError('Package verification failed')
Path('verified/Vampire-Night-Source.zip').write_bytes(sources.getvalue())
