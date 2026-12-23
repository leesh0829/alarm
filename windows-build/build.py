"""Run with native Windows Python; never executes source data/config."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app_version import VERSION, APPLICATION_ID, REPOSITORY, EXE_NAME


def main():
    if os.name != 'nt':
        raise SystemExit('Native Windows Python is required for PE resources and Tk/Win32 packaging.')
    os.chdir(ROOT)
    assert re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', VERSION)
    tag = os.environ.get('GITHUB_REF', '')
    if tag.startswith('refs/tags/') and tag != 'refs/tags/v' + VERSION:
        raise SystemExit('Stable tag must match application metadata.')
    pass
    version = tuple(map(int, VERSION.split('.'))) + (0,)
    product = 'TUKOREA Announce Watcher' if APPLICATION_ID == 'tukorea-watcher' else 'Alarm'
    resource = f"VSVersionInfo(ffi=FixedFileInfo(filevers={version!r},prodvers={version!r},mask=0x3f,flags=0,OS=0x40004,fileType=1,subtype=0,date=(0,0)),kids=[StringFileInfo([StringTable('040904B0',[StringStruct('ProductName',{product!r}),StringStruct('FileDescription',{product!r}),StringStruct('ProductVersion',{VERSION!r}),StringStruct('FileVersion',{VERSION!r}),StringStruct('OriginalFilename',{EXE_NAME!r})])]),VarFileInfo([VarStruct('Translation',[1033,1200])])])"
    version_file = ROOT / 'windows-build/version-resource.txt'
    version_file.write_text(resource, encoding='utf-8')
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--name', EXE_NAME[:-4], '--icon', 'assets/branding/app-icon-v1/icon.ico', '--version-file', str(version_file), '--add-data', 'assets/branding/app-icon-v1:assets/branding/app-icon-v1', '--add-data', 'apply-update.ps1:.', '--add-data', 'runtime-root-files.json:.']
    command += ['--windowed']
    command += ['windows_alarm_popup.py']
    subprocess.run(command, check=True)
    exe = ROOT / 'dist' / EXE_NAME
    subprocess.run([str(exe), 'smoke-test'], check=True, timeout=60)
    data = {'applicationId': APPLICATION_ID, 'version': VERSION, 'format': 'exe', 'size': exe.stat().st_size, 'sha256': hashlib.sha256(exe.read_bytes()).hexdigest(), 'assetUrl': f'https://github.com/{REPOSITORY}/releases/download/v{VERSION}/{EXE_NAME}', 'releaseUrl': f'https://github.com/{REPOSITORY}/releases/tag/v{VERSION}'}
    (ROOT/'dist/update-windows.json').write_text(json.dumps(data, indent=2), encoding='utf-8')

if __name__ == '__main__':
    main()
