"""App-owned update UI. Only a confirmed prompt can start a transfer."""
from pathlib import Path
import sys
from desktop_updates import DesktopUpdater
from app_version import VERSION, APPLICATION_ID, REPOSITORY, EXE_NAME

updater = DesktopUpdater(APPLICATION_ID, REPOSITORY, VERSION, asset_name=EXE_NAME)

def restart_arguments(args):
    return [arg for arg in args if arg not in ('--check-updates', '--update')]

def manual_update(shutdown=lambda: None, before_install=lambda: None, args=None):
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    try:
        found = updater.check()
        if not found:
            messagebox.showinfo('업데이트', '최신 안정 버전을 사용하고 있습니다.', parent=root)
            return
        if not getattr(sys, 'frozen', False):
            messagebox.showinfo('독립 실행 파일 설치', f"새 버전 {found['version']} 사용 가능.\n{found['releaseUrl']}\nWINDOWS-UPDATES.md의 최초 설치 절차를 따라 주세요. 소스 파일은 교체하지 않습니다.", parent=root)
            return
        if not messagebox.askyesno('업데이트', f"버전 {found['version']} 다운로드 후 종료하고 설치할까요?", parent=root):
            return
        prepared = updater.prepare(found, restart_arguments(sys.argv[1:] if args is None else args))
        prepared.commit(before_install, shutdown)
    except Exception as exc:
        messagebox.showerror('업데이트', str(exc), parent=root)
    finally:
        root.destroy()

def check_cli():
    found = updater.check()
    print(f"Available: {found['version']} {found['releaseUrl']}" if found else 'No newer stable release.')
