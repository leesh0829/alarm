import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from desktop_updates import DesktopUpdater, PreparedUpdate, MAX_ASSET, MAX_JSON, release_url, version

REPO = 'leesh0829/alarm'
APK = 'https://github.com/'+REPO+'/releases/download/v1.0.2/Alarm.exe'
def manifest(**changes):
    value = dict(applicationId='alarm', version='1.0.2', format='exe', assetUrl=APK, sha256=hashlib.sha256(b'abc').hexdigest(), size=3, releaseUrl='https://github.com/'+REPO+'/releases/tag/v1.0.2')
    return value | changes
class Response(io.BytesIO):
    def __init__(self, body, length=None):
        super().__init__(body); self.headers = {} if length is None else {'Content-Length': str(length)}
class Opener:
    def __init__(self, replies): self.replies = iter(replies)
    def open(self, request, timeout):
        url, response = next(self.replies)
        assert request.full_url == url
        assert timeout == 15
        return response
class Tests(unittest.TestCase):
    def client(self, opener=None): return DesktopUpdater('alarm', REPO, '1.0.1', opener=opener)
    def test_numeric_stable_versions(self):
        self.assertGreater(version('1.10.0'), version('1.9.9'))
        for bad in ['1.0', '01.0.0', '1.0.0-beta', None]:
            with self.assertRaises(ValueError): version(bad)
    def test_foreign_ambiguous_urls_rejected(self):
        for bad in [APK.replace('https:', 'http:'), APK.replace('github.com', 'user@github.com'), APK+'?token=x', APK.replace('/v1.0.2/', '/%2e%2e/'), APK.replace(REPO, 'someone/other')]:
            with self.assertRaises(ValueError): release_url(bad, REPO)
    def test_wrong_identity_old_version_bad_digest_and_size_rejected(self):
        for field, bad in [('applicationId', 'other'), ('version', '1.0.1'), ('sha256', 'x'), ('size', True), ('size', MAX_ASSET+1), ('format', 'zip')]:
            with self.assertRaises(ValueError): self.client().manifest(manifest(**{field:bad}))
    def test_successful_release_requires_actual_asset(self):
        meta='https://github.com/'+REPO+'/releases/download/v1.0.2/update-windows.json'
        release={'draft':False,'prerelease':False,'published_at':'2026-12-23','tag_name':'v1.0.2','assets':[{'name':'update-windows.json','browser_download_url':meta},{'name':'Alarm.exe','browser_download_url':APK,'size':3}]}
        opener=Opener([('https://api.github.com/repos/'+REPO+'/releases/latest',Response(json.dumps(release).encode())),(meta,Response(json.dumps(manifest()).encode()))])
        self.assertEqual(self.client(opener).check()['version'], '1.0.2')
    def test_oversized_json_is_bounded(self):
        for response in [Response(b'{}', MAX_JSON+1),Response(b' '* (MAX_JSON+1))]:
            with self.assertRaises(ValueError): self.client(Opener([('https://test.invalid',response)]))._json('https://test.invalid')
    def test_exact_download_and_integrity(self):
        with tempfile.TemporaryDirectory() as directory:
            file=self.client(Opener([(APK,Response(b'abc',3))])).download(manifest(),directory)
            self.assertEqual(file.read_bytes(),b'abc')
    def test_unknown_length_overflow_short_and_corrupt_are_removed(self):
        for payload in [b'abcd',b'ab',b'xyz']:
            with tempfile.TemporaryDirectory() as directory:
                with self.assertRaises(ValueError): self.client(Opener([(APK,Response(payload))])).download(manifest(),directory)
                self.assertFalse((Path(directory)/'payload.exe').exists())
    def test_declared_oversize_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError): self.client(Opener([(APK,Response(b'',MAX_ASSET+1))])).download(manifest(),directory)
    def test_failed_save_never_authorizes_or_shuts_down(self):
        with tempfile.TemporaryDirectory() as directory:
            lock=threading.Lock();lock.acquire();events=[]
            prepared=PreparedUpdate(Path(directory), type('Process',(),{'poll':lambda _:None})(),lock)
            def failed():raise RuntimeError('save failed')
            with self.assertRaises(RuntimeError):prepared.commit(failed,lambda:events.append('quit'))
            self.assertFalse((Path(directory)/'proceed').exists());self.assertEqual(events,[])
    def test_shutdown_is_after_save_and_helper_readiness(self):
        with tempfile.TemporaryDirectory() as directory:
            stage=Path(directory);(stage/'ready').write_text('ready');lock=threading.Lock();lock.acquire();events=[]
            prepared=PreparedUpdate(stage,type('Process',(),{'poll':lambda _:None})(),lock)
            def save():self.assertFalse((stage/'proceed').exists());events.append('saved')
            def quit():self.assertTrue((stage/'proceed').exists());events.append('quit')
            prepared.commit(save,quit);self.assertEqual(events,['saved','quit'])
    def test_exited_helper_never_authorizes(self):
        with tempfile.TemporaryDirectory() as directory:
            stage=Path(directory);(stage/'ready').write_text('ready');lock=threading.Lock();lock.acquire()
            prepared=PreparedUpdate(stage,type('Process',(),{'poll':lambda _:1})(),lock)
            with self.assertRaises(RuntimeError):prepared.commit(lambda:None,lambda:self.fail('should remain open'))
            self.assertFalse((stage/'proceed').exists())

class LifecycleTests(unittest.TestCase):
    def test_shutdown_failure_signals_cancel_after_authorization(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory); (stage/'ready').touch()
            lock = threading.Lock(); lock.acquire()
            prepared = PreparedUpdate(stage, type('Process', (), {'poll': lambda _: None})(), lock)
            def fail():
                self.assertTrue((stage/'proceed').exists())
                raise RuntimeError('cannot quit')
            with self.assertRaises(RuntimeError): prepared.commit(lambda: None, fail)
            self.assertTrue((stage/'cancel').exists())
            self.assertFalse((stage/'proceed').exists())
            self.assertFalse(lock.locked())

    def test_source_launch_never_replaces_python_or_data(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)/'settings.json'; data.write_bytes(b'unchanged')
            with patch('desktop_updates.sys.frozen', False, create=True):
                with self.assertRaises(RuntimeError): DesktopUpdater('alarm', REPO, '1.0.1').prepare(manifest())
            self.assertEqual(data.read_bytes(), b'unchanged')

    def test_arguments_preserve_config_and_remove_manual_flag(self):
        from update_ui import restart_arguments
        self.assertEqual(restart_arguments(['--update', '--tray', '--config', 'my config.json', '--db-path', 'update']), ['--tray', '--config', 'my config.json', '--db-path', 'update'])

    def test_other_executable_in_same_repo_rejected(self):
        client = DesktopUpdater('alarm', REPO, '1.0.1', asset_name='Alarm.exe')
        with self.assertRaises(ValueError): client.manifest(manifest(assetUrl=APK.replace('Alarm.exe', 'Other.exe')))

    def test_all_task_python_compiles(self):
        root = Path(__file__).resolve().parent.parent
        paths = [root/'desktop_updates.py', root/'update_ui.py', *list((root/'windows-build').glob('*.py'))]
        paths += list((root/'announce_watcher').glob('*.py')) if (root/'announce_watcher').exists() else [root/'windows_alarm_popup.py']
        for path in paths: compile(path.read_bytes(), str(path), 'exec')


class HelperEnvironmentTests(unittest.TestCase):
    def test_helper_environment_resets_onefile_and_filters_only_extraction_paths(self):
        import os
        from unittest.mock import patch
        from desktop_updates import helper_environment
        with tempfile.TemporaryDirectory() as directory:
            bundle = str(Path(directory)/'bundle')
            keep = str(Path(directory)/'bundle-other')
            incoming = {'PATH':os.pathsep.join([bundle, str(Path(bundle)/'dlls'),keep]), '_PYI_ARCHIVE_FILE':'app.exe'}
            with patch.dict(os.environ, incoming, clear=True), patch('sys._MEIPASS', bundle, create=True):
                result = helper_environment()
                self.assertEqual(result['PYINSTALLER_RESET_ENVIRONMENT'], '1')
                self.assertEqual(result['PATH'],keep)
                self.assertNotIn('PYINSTALLER_RESET_ENVIRONMENT', os.environ)

    def test_helper_spawn_resets_and_restores_dll_search_and_passes_environment(self):
        from unittest.mock import patch, Mock
        from desktop_updates import spawn_helper
        setter = Mock(return_value=1)
        windll = Mock(); windll.kernel32.SetDllDirectoryW = setter
        with patch('ctypes.windll',windll,create=True), patch('sys._MEIPASS','old-runtime',create=True), patch('subprocess.CREATE_NO_WINDOW',0,create=True), patch('subprocess.Popen') as launch:
            spawn_helper(['powershell.exe','owned-helper.ps1'])
            self.assertEqual([c.args for c in setter.call_args_list],[(None,),('old-runtime',)])
            self.assertEqual(launch.call_args.kwargs['env']['PYINSTALLER_RESET_ENVIRONMENT'],'1')

    def test_failed_helper_spawn_restores_live_app_runtime(self):
        from unittest.mock import patch, Mock
        from desktop_updates import spawn_helper
        setter=Mock(return_value=1); windll=Mock();windll.kernel32.SetDllDirectoryW=setter
        with patch('ctypes.windll',windll,create=True), patch('sys._MEIPASS','old-runtime',create=True), patch('subprocess.CREATE_NO_WINDOW',0,create=True), patch('subprocess.Popen',side_effect=OSError('launch failed')):
            with self.assertRaises(OSError): spawn_helper(['owned-helper.ps1'])
        self.assertEqual(setter.call_args.args,('old-runtime',))

if __name__ == '__main__': unittest.main()

