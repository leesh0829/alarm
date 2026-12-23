"""Bounded public-release updates for Windows standalone Python applications."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_JSON = 1024 * 1024
MAX_ASSET = 512 * 1024 * 1024


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value):
        raise ValueError('안정 버전 정보가 올바르지 않습니다.')
    return tuple(map(int, value.split('.')))


def release_url(value, repository, download=True):
    if not isinstance(value, str):
        raise ValueError('업데이트 주소가 올바르지 않습니다.')
    u = urlsplit(value)
    prefix = f'/{repository}/releases/' + ('download/' if download else 'tag/')
    if u.scheme != 'https' or u.netloc != 'github.com' or u.query or u.fragment or not u.path.startswith(prefix):
        raise ValueError('다른 저장소의 업데이트 주소입니다.')
    parts = u.path[len(prefix):].split('/')
    if len(parts) != (2 if download else 1) or any(not re.fullmatch(r'[A-Za-z0-9._~+-]+', part) or part in ('.', '..') for part in parts):
        raise ValueError('업데이트 경로가 올바르지 않습니다.')
    return value


class _Redirects(HTTPRedirectHandler):
    def __init__(self, repository):
        self.repository = repository
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urlsplit(newurl)
        if u.scheme != 'https' or u.username or u.password or u.port or u.fragment or u.hostname not in ('github.com', 'objects.githubusercontent.com', 'release-assets.githubusercontent.com'):
            raise ValueError('허용되지 않은 다운로드 이동입니다.')
        if u.hostname == 'github.com':
            release_url(newurl, self.repository)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def helper_environment():
    """The external helper must not retain an outgoing onefile runtime dependency."""
    env = dict(os.environ)
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    extraction = getattr(sys, '_MEIPASS', None)
    if extraction:
        extraction = os.path.normcase(os.path.abspath(extraction))
        env['PATH'] = os.pathsep.join(part for part in env.get('PATH', '').split(os.pathsep)
            if not (os.path.normcase(os.path.abspath(part)) == extraction or
                    os.path.normcase(os.path.abspath(part)).startswith(extraction + os.sep)))
    return env


def spawn_helper(command):
    # PyInstaller 6.17 Windows external-program guidance: reset inherited DLL
    # search state during CreateProcess, then restore the still-running app.
    import ctypes
    setter = ctypes.windll.kernel32.SetDllDirectoryW
    setter.argtypes = [ctypes.c_wchar_p]
    setter.restype = ctypes.c_int
    if not setter(None):
        raise OSError('Cannot reset DLL search path for update helper.')
    try:
        return subprocess.Popen(command, env=helper_environment(), creationflags=subprocess.CREATE_NO_WINDOW)
    finally:
        setter(getattr(sys, '_MEIPASS', None))


class DesktopUpdater:
    def __init__(self, application_id, repository, current_version, *, asset_name=None, opener=None):
        self.application_id = application_id
        self.asset_name = asset_name
        self.repository = repository
        self.current_version = current_version
        version(current_version)
        self.opener = opener or build_opener(_Redirects(repository))
        self._lock = threading.Lock()

    def _response(self, url):
        return self.opener.open(Request(url, headers={'User-Agent': self.application_id + '-Windows-Updater', 'Accept-Encoding': 'identity'}), timeout=15)

    def _json(self, url):
        with self._response(url) as response:
            declared = response.headers.get('Content-Length')
            if declared is not None and int(declared) > MAX_JSON:
                raise ValueError('업데이트 정보가 너무 큽니다.')
            body = response.read(MAX_JSON + 1)
            if len(body) > MAX_JSON:
                raise ValueError('업데이트 정보가 너무 큽니다.')
            result = json.loads(body.decode('utf-8-sig'))
            if not isinstance(result, dict):
                raise ValueError('업데이트 정보가 올바르지 않습니다.')
            return result

    def manifest(self, data):
        if not isinstance(data, dict) or data.get('applicationId') != self.application_id or data.get('format') != 'exe':
            raise ValueError('다른 앱의 설치 파일입니다.')
        if version(data.get('version')) <= version(self.current_version):
            raise ValueError('새로운 버전이 아닙니다.')
        size = data.get('size')
        if type(size) is not int or not 0 < size <= MAX_ASSET:
            raise ValueError('설치 파일 크기가 올바르지 않습니다.')
        if not isinstance(data.get('sha256'), str) or not re.fullmatch('[a-fA-F0-9]{64}', data['sha256']):
            raise ValueError('파일 검증 정보가 올바르지 않습니다.')
        release_url(data.get('assetUrl'), self.repository)
        release_url(data.get('releaseUrl'), self.repository, False)
        if not data['assetUrl'].endswith('.exe') or f'/v{data["version"]}/' not in data['assetUrl'] or not data['releaseUrl'].endswith('/v' + data['version']):
            raise ValueError('설치 파일 버전이 일치하지 않습니다.')
        if self.asset_name and data['assetUrl'].rsplit('/', 1)[-1] != self.asset_name:
            raise ValueError('Wrong executable identity.')
        return dict(data)

    def check(self):
        release = self._json(f'https://api.github.com/repos/{self.repository}/releases/latest')
        if release.get('draft') is not False or release.get('prerelease') is not False or not release.get('published_at'):
            return None
        assets = release.get('assets', [])
        metadata = [a for a in assets if a.get('name') == 'update-windows.json' and a.get('state', 'uploaded') == 'uploaded']
        if not metadata:
            return None
        if len(metadata) != 1:
            raise ValueError('중복된 업데이트 정보입니다.')
        address = release_url(metadata[0].get('browser_download_url'), self.repository)
        if address != f'https://github.com/{self.repository}/releases/download/{release.get("tag_name")}/update-windows.json':
            raise ValueError('업데이트 정보 파일이 올바르지 않습니다.')
        data = self._json(address)
        if version(data.get('version')) <= version(self.current_version):
            return None
        data = self.manifest(data)
        if release.get('tag_name') != 'v' + data['version']:
            raise ValueError('배포 태그와 버전이 다릅니다.')
        if not any(a.get('browser_download_url') == data['assetUrl'] and a.get('size') == data['size'] and a.get('state', 'uploaded') == 'uploaded' for a in assets):
            raise ValueError('배포 파일 정보가 일치하지 않습니다.')
        return data

    def check_async(self, available):
        def work():
            try:
                found = self.check()
                if found:
                    available(found)
            except Exception:
                pass  # Optional startup check never prevents normal use.
        threading.Thread(target=work, name='desktop-update-check', daemon=True).start()

    def download(self, manifest, directory):
        data = self.manifest(manifest)
        target = Path(directory) / 'payload.exe'
        try:
            digest = hashlib.sha256()
            total = 0
            with self._response(data['assetUrl']) as response, target.open('xb') as output:
                length = response.headers.get('Content-Length')
                if length is not None and int(length) != data['size']:
                    raise ValueError('설치 파일 크기가 일치하지 않습니다.')
                while True:
                    chunk = response.read(min(32768, data['size'] - total + 1))
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > data['size']:
                        raise ValueError('다운로드 크기 제한을 초과했습니다.')
                    output.write(chunk)
                    digest.update(chunk)
            if total != data['size'] or digest.hexdigest().lower() != data['sha256'].lower():
                raise ValueError('설치 파일 검증에 실패했습니다.')
            return target
        except Exception:
            target.unlink(missing_ok=True)
            raise

    def prepare(self, manifest, restart_args=()):
        if os.name != 'nt' or not getattr(sys, 'frozen', False):
            raise RuntimeError('자동 설치는 새 Windows 실행 파일에서 지원됩니다. 배포된 실행 파일로 먼저 실행해 주세요.')
        if not self._lock.acquire(blocking=False):
            raise RuntimeError('업데이트가 이미 진행 중입니다.')
        stage = Path(tempfile.mkdtemp(prefix='desktop-update-python-' + self.application_id + '-'))
        try:
            payload = self.download(manifest, stage)
            helper = stage / 'apply-update.ps1'
            shutil.copyfile(Path(__file__).with_name('apply-update.ps1'), helper)
            shutil.copyfile(Path(__file__).with_name('runtime-root-files.json'), stage / 'runtime-root-files.json')
            request = {'restartArguments': subprocess.list2cmdline(list(restart_args)), 'workingDirectory': os.getcwd(), 'target': sys.executable, 'payload': str(payload), 'parentPid': os.getpid(), 'format': 'exe', 'size': manifest['size'], 'sha256': manifest['sha256'], 'ready': str(stage/'ready'), 'proceed': str(stage/'proceed'), 'applicationId': self.application_id}
            (stage/'request.json').write_text(json.dumps(request), encoding='utf-8')
            process = spawn_helper(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(helper), '-RequestFile', str(stage/'request.json')])
            until = time.monotonic() + 30
            while not (stage/'ready').exists():
                if process.poll() is not None or time.monotonic() > until:
                    raise RuntimeError('업데이트 준비를 완료하지 못했습니다. 현재 앱은 계속 사용할 수 있습니다.')
                time.sleep(.1)
            return PreparedUpdate(stage, process, self._lock)
        except Exception:
            (stage/'cancel').write_text('cancel', encoding='ascii')
            self._lock.release()
            raise


class PreparedUpdate:
    def __init__(self, stage, process, lock):
        self.stage, self.process, self.lock = stage, process, lock
    def commit(self, before_install, shutdown):
        try:
            before_install()
            if self.process.poll() is not None or not (self.stage/'ready').exists():
                raise RuntimeError('업데이트 준비 시간이 만료됐습니다.')
            (self.stage/'proceed').write_text('go', encoding='ascii')
            shutdown()
        except Exception:
            (self.stage/'cancel').write_text('cancel', encoding='ascii')
            (self.stage/'proceed').unlink(missing_ok=True)
            raise
        finally:
            self.lock.release()


def mark_ready():
    ready = os.environ.pop('DESKTOP_UPDATE_READY_FILE', '')
    if not ready:
        return
    path = Path(ready)
    temp = Path(tempfile.gettempdir()).resolve()
    if path.name != 'startup-ready' or path.parent.parent.resolve() != temp or not path.parent.name.startswith('desktop-update-python-'):
        return
    try:
        with path.open('x', encoding='ascii') as output:
            output.write('ready')
    except FileExistsError:
        pass
