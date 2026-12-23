"""Evidence capture for isolated native fixtures only; never imported by the app."""
from pathlib import Path
import json
import shutil

LIMIT = 16384


def bounded_text(path):
    try:
        with Path(path).open('rb') as stream:
            return stream.read(LIMIT).decode('utf-8', errors='replace')
    except OSError as error:
        return f'<unavailable: {type(error).__name__}>'


class HelperCapture:
    def __init__(self, root, native_popen):
        self.root, self.native_popen = Path(root), native_popen
        self.process = None
        self.stage = None

    def popen(self, command, *args, **kwargs):
        request = Path(command[command.index('-RequestFile') + 1])
        self.stage = request.parent
        self.record('launch')  # Preserve stage even if process creation fails.
        with (self.root/'helper.stdout.txt').open('wb') as stdout, (self.root/'helper.stderr.txt').open('wb') as stderr:
            self.process = self.native_popen(command, *args, stdout=stdout, stderr=stderr, **kwargs)
        self.record('spawned')
        return self.process

    def record(self, event, error=None):
        status = {'event': event, 'stage': str(self.stage),
                  'helperPid': self.process.pid if self.process else None,
                  'helperExitCode': self.process.poll() if self.process else None,
                  'error': str(error)[:4096] if error else None}
        (self.root/'helper-status.json').write_text(json.dumps(status), encoding='utf-8')
        if error:
            print('Frozen helper failure: ' + json.dumps(status), flush=True)
            for name, path in [('stderr', self.root/'helper.stderr.txt'), ('stdout', self.root/'helper.stdout.txt'), ('result', self.stage/'result.txt' if self.stage else self.root/'missing-result')]:
                print(f'{name} (bounded): {bounded_text(path)[:4096]}', flush=True)


def collect_failure(work, evidence, error):
    """Retain only known fixture metadata/logs; no bundles, payloads or user data."""
    work, evidence = Path(work), Path(evidence)
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence/'failure.txt').write_text(f'{type(error).__name__}: {str(error)[:4096]}\nRetained fixture: {work}\n', encoding='utf-8')
    for root in work.glob('install with spaces *'):
        destination = evidence/root.name
        destination.mkdir(exist_ok=True)
        for name in ('helper-status.json', 'helper.stdout.txt', 'helper.stderr.txt', 'outgoing.json', 'transaction.json'):
            if (root/name).is_file():
                (destination/name).write_text(bounded_text(root/name), encoding='utf-8')
        if not (root/'helper-status.json').is_file():
            continue
        status = json.loads((root/'helper-status.json').read_text(encoding='utf-8'))
        stage = Path(status['stage'])
        for name in ('request.json', 'result.txt', 'active', 'cancel', 'ready', 'proceed'):
            if (stage/name).is_file():
                (destination/('stage-'+name)).write_text(bounded_text(stage/name), encoding='utf-8')
        inventory = [{'name': p.name, 'size': p.stat().st_size} for p in list(stage.iterdir())[:100]] if stage.is_dir() else []
        (destination/'stage-inventory.json').write_text(json.dumps(inventory), encoding='utf-8')
    print(f'Frozen failure evidence: {evidence}; isolated fixture retained: {work}', flush=True)
