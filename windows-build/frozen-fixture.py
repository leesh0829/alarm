"""Offline native-only onefile lifecycle fixture using the actual updater."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import sys
import time
from desktop_updates import DesktopUpdater, mark_ready
import desktop_updates
from frozen_diagnostics import HelperCapture

bundle = Path(__file__).resolve().parent
version = (bundle/'fixture-version.txt').read_text().strip()
mode, root_arg, *remaining = sys.argv[1:]
root = Path(root_arg)
if mode == 'begin':
    payload = Path(remaining[0])
    (root/'outgoing.json').write_text(json.dumps({'meipass': sys._MEIPASS, 'executable': sys.executable}))
    class OfflineUpdater(DesktopUpdater):
        def download(self, manifest, directory):
            target = Path(directory)/'payload.exe'
            shutil.copyfile(payload, target)
            return target
    updater = OfflineUpdater('fixture', 'leesh0829/alarm', '0.1.0')
    manifest = {'applicationId':'fixture', 'version':'0.2.0', 'format':'exe', 'size':payload.stat().st_size,
        'sha256':hashlib.sha256(payload.read_bytes()).hexdigest(),
        'assetUrl':'https://github.com/leesh0829/alarm/releases/download/v0.2.0/Fixture.exe',
        'releaseUrl':'https://github.com/leesh0829/alarm/releases/tag/v0.2.0'}
    # Wrap only the fixture's process capture; actual spawn env/DLL/reset logic runs.
    native_popen = desktop_updates.subprocess.Popen
    capture = HelperCapture(root, native_popen)
    desktop_updates.subprocess.Popen = capture.popen
    try:
        prepared = updater.prepare(manifest, ['resumed', str(root), 'config with spaces.json'])
    except Exception as error:
        capture.record('prepare-failed', error)
        raise
    finally:
        desktop_updates.subprocess.Popen = native_popen
    capture.record('prepared')
    (root/'transaction.json').write_text(json.dumps({'stage':str(prepared.stage), 'helperPid':prepared.process.pid}))
    prepared.commit(lambda: None, lambda: None)
elif mode == 'resumed':
    if (root/'scenario.txt').read_text() == 'rollback' and version == 'new':
        sys.exit(17)  # A real frozen incoming program fails before readiness.
    old = json.loads((root/'outgoing.json').read_text())
    until = time.monotonic() + 45
    while Path(old['meipass']).exists():
        if time.monotonic() > until: raise RuntimeError('Outgoing extraction was not cleaned')
        time.sleep(.1)
    assert sys._MEIPASS != old['meipass'], 'Outgoing extraction reused'
    # Delay resource/DLL/Python-module use until the previous extraction is gone.
    import decimal
    assert decimal.Decimal('1.25') + decimal.Decimal('2.5') == decimal.Decimal('3.75')
    assert (bundle/'fixture-late.txt').read_text() == 'independent runtime'
    assert remaining == ['config with spaces.json']
    assert Path.cwd().resolve() == root.resolve()
    assert (root/'settings.json').read_bytes() == b'user-data'
    (root/'resumed.json').write_text(json.dumps({'version':version,'meipass':sys._MEIPASS,'executable':sys.executable,'oldRemoved':True}))
    mark_ready()
else:
    raise RuntimeError('Unexpected fixture mode')
