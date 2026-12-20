"""Build from a clean checkout and the private, preassembled runtime packages."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

NAMES = ['Core','ZED','LiveAI','ComfyUI','SD15']


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(8<<20),b''):
            h.update(chunk)
    return h.hexdigest()


def build(out):
    root = out/'P8-build/OrbitP8'
    if os.name == "nt":
        root = Path("\\\\?\\"+str(root.resolve()))
    paths = [out/('Orbit-P8-%02d-%s.zip'%(i,name)) for i,name in enumerate(NAMES,1)]
    files = subprocess.check_output(['git','ls-files','-z']).decode().strip('\0').split('\0')
    with tempfile.TemporaryDirectory(dir=out) as work:
        stage = Path(work)
        core = stage/paths[0].name
        with zipfile.ZipFile(core,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
            for name in files:
                if name.split('/')[0] in ('captures','.deps','weights','runtime','ComfyUI'):
                    raise ValueError(name)
                z.write(name,'OrbitP8/'+name)
            for part in ('core','media'):
                for p in (root/'runtime'/part).rglob('*'):
                    if p.is_file() and '__pycache__' not in p.parts:
                        z.write(p,'OrbitP8/'+p.relative_to(root).as_posix())
        with zipfile.ZipFile(core) as z:
            for name in ('runtime/core/python.exe','runtime/media/ffmpeg.exe','P8-START.md'):
                z.getinfo('OrbitP8/'+name)
            for module in ("_multiarray_umath","_imaging.","_tkinter."):
                if not any("/"+module in n and n.endswith(".pyd") for n in z.namelist()):
                    raise ValueError("Missing runtime module "+module)
            if z.testzip():
                raise ValueError('Core CRC')
        hashes = '\n'.join("'"+p.name+"'='"+digest(p)+"'" for p in [core]+paths[1:])
        install = stage/'Install-Orbit-P8.cmd'
        install.write_bytes(Path('setup/install_p8.in').read_text().replace('@HASHES@',hashes)
                            .replace('\n','\r\n').encode('ascii'))
        guide = stage/'P8-START.md'
        guide.write_bytes(Path('P8-START.md').read_bytes())
        for p in (core,guide,install):
            p.replace(out/p.name)


if __name__=='__main__':
    build(Path.cwd().parent)
