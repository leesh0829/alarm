"""Portable checks for fixture-only failure evidence and spawn argument preservation."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('frozen_diagnostics', Path(__file__).resolve().parents[1]/'windows-build/frozen_diagnostics.py')
diag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diag)


class FixtureDiagnosticsTests(unittest.TestCase):
    def test_capture_preserves_spawn_environment_flags_and_numeric_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); stage = root/'stage'; stage.mkdir()
            class Process:
                pid = 42
                def poll(self): return 7
            observed = {}
            def spawn(command, **kwargs):
                observed.update(kwargs)
                kwargs['stderr'].write(b'concrete helper error')
                return Process()
            capture = diag.HelperCapture(root, spawn)
            process = capture.popen(['powershell.exe', '-RequestFile', str(stage/'request.json')], env={'RESET':'1'}, creationflags=123)
            capture.record('prepare-failed', RuntimeError('prepare failed'))
            self.assertIs(process, capture.process)
            self.assertEqual(observed['env'], {'RESET':'1'})
            self.assertEqual(observed['creationflags'], 123)
            self.assertEqual(json.loads((root/'helper-status.json').read_text())['helperExitCode'], 7)
            self.assertEqual((root/'helper.stderr.txt').read_bytes(), b'concrete helper error')

    def test_failure_export_bounds_known_logs_and_preserves_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory); root = work/'install with spaces success'; root.mkdir()
            stage = work/'stage'; stage.mkdir()
            (stage/'result.txt').write_text('helper exact result')
            (stage/'payload.exe').write_bytes(b'never export binary')
            (root/'helper-status.json').write_text(json.dumps({'stage':str(stage), 'helperExitCode':1}))
            (root/'helper.stderr.txt').write_text('e' * (diag.LIMIT * 2))
            evidence = work/'evidence'
            diag.collect_failure(work, evidence, RuntimeError('failure'))
            saved = evidence/root.name
            self.assertEqual(len((saved/'helper.stderr.txt').read_text()), diag.LIMIT)
            self.assertEqual((saved/'stage-result.txt').read_text(), 'helper exact result')
            self.assertTrue((stage/'payload.exe').exists())
            self.assertFalse(any(p.name == 'payload.exe' for p in evidence.rglob('*')))
            self.assertIn('payload.exe', (saved/'stage-inventory.json').read_text())

    def test_failed_spawn_still_records_isolated_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def spawn(*args, **kwargs): raise OSError('spawn error')
            capture = diag.HelperCapture(root, spawn)
            with self.assertRaises(OSError):
                capture.popen(['powershell.exe','-RequestFile',str(root/'stage/request.json')])
            status = json.loads((root/'helper-status.json').read_text())
            self.assertEqual(status['stage'], str(root/'stage'))
            self.assertIsNone(status['helperPid'])
