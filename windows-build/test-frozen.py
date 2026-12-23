"""Build and execute real onefile restart/rollback fixtures. Windows only."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from frozen_diagnostics import collect_failure

ROOT = Path(__file__).resolve().parent.parent

def wait_for(path, timeout=180):
    until = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() > until: raise RuntimeError(f'Timed out waiting for {path}')
        time.sleep(.1)
    return path

def main():
    if os.name != 'nt': raise SystemExit('Native Windows Python required')
    work = Path(tempfile.mkdtemp(prefix='python-onefile-fixture-'))
    try:
        fixture = ROOT/'windows-build/frozen-fixture.py'
        late = work/'fixture-late.txt'; late.write_text('independent runtime')
        builds = {}
        for version in ('old', 'new'):
            marker = work/'fixture-version.txt'; marker.write_text(version)
            output = work/version
            subprocess.run([sys.executable,'-m','PyInstaller','--noconfirm','--clean','--onefile',
                '--name','Fixture','--distpath',str(output),'--workpath',str(work/('build-'+version)),
                '--specpath',str(work),'--paths',str(ROOT),
                '--add-data',str(marker)+':.', '--add-data',str(late)+':.',
                '--add-data',str(ROOT/'apply-update.ps1')+':.',
                '--add-data',str(ROOT/'runtime-root-files.json')+':.', str(fixture)], check=True, cwd=ROOT)
            builds[version] = output/'Fixture.exe'
        for scenario in ('success', 'rollback'):
            target_root = work/('install with spaces '+scenario); target_root.mkdir()
            target = target_root/'Fixture.exe'; shutil.copyfile(builds['old'], target)
            (target_root/'settings.json').write_bytes(b'user-data')
            (target_root/'scenario.txt').write_text(scenario)
            original = hashlib.sha256(target.read_bytes()).hexdigest()
            subprocess.run([str(target),'begin',str(target_root),str(builds['new'])], check=True, cwd=target_root, timeout=90)
            transaction = json.loads(wait_for(target_root/'transaction.json').read_text())
            stage = Path(transaction['stage'])
            scenario_ok = False
            try:
                wait_for(stage/'result.txt')
                # Wait for helper finally/bootloader exit; cleanup cannot race a live helper.
                until = time.monotonic()+30
                while (stage/'active').exists():
                    if time.monotonic()>until: raise RuntimeError('Helper remains active')
                    time.sleep(.1)
                result = json.loads(wait_for(target_root/'resumed.json').read_text())
                assert result['version'] == ('new' if scenario == 'success' else 'old'), result
                assert Path(result['executable']).resolve() == target.resolve()
                assert result['oldRemoved']
                assert (target_root/'settings.json').read_bytes() == b'user-data'
                assert hashlib.sha256(target.read_bytes()).hexdigest() == (hashlib.sha256(builds['new'].read_bytes()).hexdigest() if scenario == 'success' else original)
                scenario_ok = True
                print(f'Real PyInstaller onefile {scenario}: same path, fresh extraction, old cleanup, late imports/resources, args/CWD/data PASS')
            finally:
                # Result exists only after transactional work; children may still be exiting.
                if scenario_ok:
                    time.sleep(1)
                    shutil.rmtree(stage, ignore_errors=True)
    except Exception as error:
        try:
            collect_failure(work, ROOT/'.update-test-diagnostics/frozen-failure', error)
        except Exception as diagnostic_error:
            print(f'Failure snapshot unavailable: {diagnostic_error}; fixture retained: {work}', flush=True)
        raise
    else:
        shutil.rmtree(work)

if __name__ == '__main__': main()
