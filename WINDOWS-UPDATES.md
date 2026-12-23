# Windows standalone icons and updates

The public stable release feed is pinned in app_version.py. Source launch can check
and recommend a release, but only a frozen Windows EXE can download/install after
explicit confirmation. Offline/rate-limit failures leave normal startup working.

Updates replace only the current app EXE at its detected path. Config, credentials,
database, schedule, logs and Python environments are never package contents or
replacement targets. Keep the EXE in a writable directory. The local helper checks
size/digest and permissions, snapshots the original EXE, signals ready, then waits
for authorization and ordinary process exit. Save/shutdown failures create cancel.
No elevation or process termination is used. Restart preserves working directory
and configured arguments; manual update flags are removed to prevent a loop.
The new process reports readiness after its event loop starts. Startup failure
restores the backup; a still-open new process leaves a backup for manual recovery.
Successful transactions clean payload/backup; failures retain temp diagnostics in
`%TEMP%/desktop-update-python-*` (remove only after all app/helper processes exit).

## First standalone installation (native Windows only)

1. Run the native workflow from the reviewed task branch (workflow_dispatch). Its
   artifact contains the EXE and update-windows.json. Stable matching `v0.1.0` tags
   can publish via the repository GITHUB_TOKEN; no publication has been performed.
2. Download the artifact to a temporary folder. Compare EXE size and SHA256 to the
   artifact manifest. Stop the existing source application using its existing stop
   launcher before copying. Keep its existing working directory and all data.
3. Copy `Alarm.exe` beside windows_alarm_popup.py and the existing alarm_schedule.json. Do not copy any JSON from a build. Existing Startup VBS can remain: start_alarm.bat now prefers adjacent Alarm.exe start, with the existing Python fallback. stop_alarm.bat likewise prefers the EXE. Frozen Alarm stores schedule/PID/stop state beside sys.executable, never the temporary bundle directory.
4. Keep the existing source tree, venv and startup scripts for fallback. Test the
   normal startup launcher and confirm existing data is loaded before signing out.
   Updating an EXE from a different folder creates a distinct install; always use
   the established EXE path. Never rename or replace python.exe/pythonw.exe.

## Native build / validation

Run in this repository, with native Windows Python 3.11:

```powershell
py -3.11 -m venv .venv-windows-build
.\.venv-windows-build\Scripts\python.exe -m pip install -r windows-build/requirements.txt 
.\.venv-windows-build\Scripts\python.exe -m unittest discover -s tests -p "test_desktop*.py" -v
.\.venv-windows-build\Scripts\python.exe windows-build/build.py
powershell -NoProfile -File windows-build/test-helper.ps1
.\.venv-windows-build\Scripts\python.exe windows-build/test-frozen.py
```

CI additionally verifies PE product/version/original filename/icon and the actual
asset hash/size against the generated manifest. It uploads only dist/*.exe and
update-windows.json; no source config, database, logs or credentials are artifacts.
Native icon/tray/GUI and actual user install checks require Windows; WSL portable
tests do not establish native packaging success.

The helper normalizes rooted ready/proceed paths and pins them to canonical stage
children, checking reparse points. Native fixtures require real NTFS 8.3 aliases;
they fail explicitly if the environment cannot exercise equivalent short/long names.
Independent replacement and rollback launches set PYINSTALLER_RESET_ENVIRONMENT=1.
The outgoing app also resets DLL search state while spawning the staged helper,
restores its own DLL path afterward, and removes extraction-anchored PATH entries
only from the helper environment. Helper resources live outside _MEIPASS before
shutdown. Native test-frozen.py builds real old/new onefile fixtures and tests both
success and failed-start rollback after the old extraction directory is deleted.
