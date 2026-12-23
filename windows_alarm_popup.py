import argparse
import ctypes
import json
import os
import subprocess
import threading
import time
import sys
from pathlib import Path
from desktop_updates import mark_ready
from update_ui import updater, manual_update, check_cli
from ctypes import wintypes
from datetime import datetime, timedelta
import tkinter as tk
from tkinter import messagebox, ttk

RESOURCE_DIR = Path(__file__).resolve().parent
ICON_FILE = str(RESOURCE_DIR / "assets/branding/app-icon-v1/icon.ico")
BASE_DIR = str(Path(sys.executable).resolve().parent) if getattr(sys, "frozen", False) else str(RESOURCE_DIR)
CONFIG_FILE = os.path.join(BASE_DIR, "alarm_schedule.json")
PID_FILE = os.path.join(BASE_DIR, "alarm_app.pid")
STOP_FILE = os.path.join(BASE_DIR, "alarm_app.stop")
CHECK_INTERVAL_SECONDS = 15
WINDOW_GEOMETRY = "460x220"
DEFAULT_POSITION = "center"  # center | bottom_right

WM_APP = 0x8000
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_CONTEXTMENU = 0x007B
WM_DESTROY = 0x0002
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
TRAY_CALLBACK_MSG = WM_APP + 1

NIM_ADD = 0x00000000
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IDI_APPLICATION = 32512
MF_STRING = 0x00000000
TPM_LEFTALIGN = 0x0000
TPM_RIGHTBUTTON = 0x0002

MENU_OPEN_CONFIG = 1001
MENU_SHOW_STATUS = 1002
MENU_EXIT_APP = 1003
MENU_UPDATE = 1004

WEEKDAY_MAP = {
    "mon": 0,
    "monday": 0,
    "월": 0,
    "화": 1,
    "tue": 1,
    "tuesday": 1,
    "수": 2,
    "wed": 2,
    "wednesday": 2,
    "목": 3,
    "thu": 3,
    "thursday": 3,
    "금": 4,
    "fri": 4,
    "friday": 4,
    "토": 5,
    "sat": 5,
    "saturday": 5,
    "일": 6,
    "sun": 6,
    "sunday": 6,
}


DEFAULT_CONFIG = {
    "position": "center",
    "alarms": [
        {
            "type": "daily",
            "times": ["09:00", "13:30", "18:00"],
            "title": "매일 알람",
            "message": "확인할 작업이 있어요.",
        },
        {
            "type": "weekday",
            "weekdays": ["mon", "wed", "fri"],
            "times": ["08:40"],
            "title": "운동 알람",
            "message": "운동 갈 시간이에요!",
        },
        {
            "type": "once",
            "date": "2026-03-12",
            "times": ["15:00"],
            "title": "단일 알람",
            "message": "오늘만 울리는 알람",
        },
    ],
}

if os.name == "nt":
    lresult_type = getattr(wintypes, "LRESULT", ctypes.c_ssize_t)
    hmenu_type = getattr(wintypes, "HMENU", wintypes.HANDLE)
    uint_ptr_type = getattr(wintypes, "UINT_PTR", wintypes.WPARAM)
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32
    WNDPROC = ctypes.WINFUNCTYPE(
        lresult_type,
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    )

    user32.CreatePopupMenu.restype = hmenu_type
    user32.CreatePopupMenu.argtypes = []
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.AppendMenuW.argtypes = [hmenu_type, wintypes.UINT, uint_ptr_type, wintypes.LPCWSTR]
    user32.TrackPopupMenu.restype = wintypes.BOOL
    user32.TrackPopupMenu.argtypes = [
        hmenu_type,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        ctypes.c_void_p,
    ]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.DestroyMenu.argtypes = [hmenu_type]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.DefWindowProcW.restype = lresult_type
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


if os.name == "nt":
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


if os.name == "nt":
    # HANDLE-returning APIs must not use ctypes' default 32-bit int conversion.
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.WORD
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, hmenu_type, wintypes.HINSTANCE, ctypes.c_void_p]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = lresult_type
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL


def show_message(kind, title, message):
    root = tk.Tk()
    root.iconbitmap(ICON_FILE)
    root.withdraw()
    try:
        if kind == "error":
            messagebox.showerror(title, message, parent=root)
        else:
            messagebox.showinfo(title, message, parent=root)
    finally:
        root.destroy()


def read_pid():
    if not os.path.exists(PID_FILE):
        return None

    try:
        with open(PID_FILE, "r", encoding="utf-8") as f:
            value = f.read().strip()
    except OSError:
        return None

    if not value.isdigit():
        return None
    return int(value)


def write_pid(pid):
    with open(PID_FILE, "w", encoding="utf-8") as f:
        f.write(str(pid))


def remove_file(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def is_process_running(pid):
    if not pid or pid <= 0:
        return False

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        creationflags=creation_flags,
        check=False,
    )
    return f'"{pid}"' in result.stdout


def ensure_single_instance():
    existing_pid = read_pid()
    current_pid = os.getpid()

    if existing_pid and existing_pid != current_pid and is_process_running(existing_pid):
        raise RuntimeError(f"이미 실행 중입니다. PID: {existing_pid}")

    remove_file(STOP_FILE)
    write_pid(current_pid)


def request_stop():
    with open(STOP_FILE, "w", encoding="utf-8") as f:
        f.write(str(time.time()))


def stop_running_app(timeout_seconds=10):
    pid = read_pid()
    if not pid:
        return False, "실행 중인 알람 앱이 없습니다."

    if not is_process_running(pid):
        remove_file(PID_FILE)
        remove_file(STOP_FILE)
        return False, "이미 종료된 프로세스였습니다. PID 파일만 정리했습니다."

    request_stop()

    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        if not is_process_running(pid):
            remove_file(PID_FILE)
            remove_file(STOP_FILE)
            return True, "알람 앱을 종료했습니다."
        time.sleep(0.2)

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        capture_output=True,
        text=True,
        creationflags=creation_flags,
        check=False,
    )

    remove_file(PID_FILE)
    remove_file(STOP_FILE)

    if not is_process_running(pid):
        return True, "알람 앱을 종료했습니다."
    if result.returncode == 0:
        return True, "알람 앱을 종료했습니다."
    return False, "알람 앱 종료에 실패했습니다. 작업 관리자에서 확인해 주세요."


def get_status_message():
    pid = read_pid()
    if not pid:
        return "알람 앱이 실행 중이 아닙니다."
    if not is_process_running(pid):
        remove_file(PID_FILE)
        remove_file(STOP_FILE)
        return "실행 중이 아닌 이전 PID 파일을 정리했습니다."
    return f"알람 앱이 실행 중입니다. PID: {pid}"


class WinTrayIcon:
    def __init__(self, app):
        self.app = app
        self.thread = None
        self.hwnd = None
        self.icon_handle = None
        self.class_name = f"AlarmTrayWindow_{os.getpid()}"
        self.hinstance = kernel32.GetModuleHandleW(None)
        self._ready = threading.Event()
        self._wndproc = WNDPROC(self._window_proc)

    def start(self):
        self.thread = threading.Thread(target=self._message_loop, daemon=True)
        self.thread.start()
        self._ready.wait(timeout=5)
        if not self.hwnd or not self.icon_handle:
            raise RuntimeError("트레이 아이콘 초기화 실패")

    def stop(self):
        hwnd = self.hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

        if self.thread and self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=5)

    def _message_loop(self):
        window_class = WNDCLASSW()
        window_class.lpfnWndProc = self._wndproc
        window_class.hInstance = self.hinstance
        window_class.lpszClassName = self.class_name
        self.icon_handle = user32.LoadImageW(None, ICON_FILE, 1, 0, 0, 0x10 | 0x40)
        if not self.icon_handle:
            self._ready.set()
            return
        window_class.hIcon = self.icon_handle

        atom = user32.RegisterClassW(ctypes.byref(window_class))
        if not atom:
            user32.DestroyIcon(self.icon_handle)
            self.icon_handle = None
            self._ready.set()
            return

        self.hwnd = user32.CreateWindowExW(
            0,
            self.class_name,
            self.class_name,
            0,
            0,
            0,
            0,
            0,
            None,
            None,
            self.hinstance,
            None,
        )

        if not self.hwnd:
            user32.UnregisterClassW(self.class_name, self.hinstance)
            user32.DestroyIcon(self.icon_handle)
            self.icon_handle = None
            self._ready.set()
            return

        self._add_icon()
        self._ready.set()

        message = MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))

        self.hwnd = None
        user32.UnregisterClassW(self.class_name, self.hinstance)
        user32.DestroyIcon(self.icon_handle)
        self.icon_handle = None

    def _notify_icon_data(self):
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = self.hwnd
        data.uID = 1
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage = TRAY_CALLBACK_MSG
        data.hIcon = self.icon_handle
        data.szTip = "Alarm Popup"
        return data

    def _add_icon(self):
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._notify_icon_data()))

    def _remove_icon(self):
        if self.hwnd:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._notify_icon_data()))

    def _show_menu(self):
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, MF_STRING, MENU_OPEN_CONFIG, "설정 파일 열기")
        user32.AppendMenuW(menu, MF_STRING, MENU_SHOW_STATUS, "상태 보기")
        user32.AppendMenuW(menu, MF_STRING, MENU_UPDATE, "업데이트 확인")
        user32.AppendMenuW(menu, MF_STRING, MENU_EXIT_APP, "종료")

        cursor = POINT()
        user32.GetCursorPos(ctypes.byref(cursor))
        user32.SetForegroundWindow(self.hwnd)
        user32.TrackPopupMenu(
            menu,
            TPM_LEFTALIGN | TPM_RIGHTBUTTON,
            cursor.x,
            cursor.y,
            0,
            self.hwnd,
            None,
        )
        user32.DestroyMenu(menu)

    def _window_proc(self, hwnd, msg, wparam, lparam):
        if msg == TRAY_CALLBACK_MSG:
            if lparam == WM_LBUTTONDBLCLK:
                self.app.root.after(0, self.app.open_config_file)
                return 0
            if lparam in {WM_RBUTTONUP, WM_CONTEXTMENU}:
                self._show_menu()
                return 0

        if msg == WM_COMMAND:
            command_id = wparam & 0xFFFF
            if command_id == MENU_OPEN_CONFIG:
                self.app.root.after(0, self.app.open_config_file)
                return 0
            if command_id == MENU_SHOW_STATUS:
                self.app.root.after(0, self.app.show_status_popup)
                return 0
            if command_id == MENU_UPDATE:
                self.app.root.after(0, lambda: manual_update(self.app.shutdown, args=["start"]))
                return 0
            if command_id == MENU_EXIT_APP:
                self.app.root.after(0, self.app.shutdown)
                return 0

        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0

        if msg == WM_DESTROY:
            self._remove_icon()
            user32.PostQuitMessage(0)
            return 0

        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


class AlarmApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.iconbitmap(ICON_FILE)
        self.root.withdraw()  # 메인창 숨김
        self.triggered = set()
        self.snoozed = []
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.tray_icon = WinTrayIcon(self)
        self.config = self.load_config()
        self.running = True

    def normalize_weekdays(self, raw_weekdays):
        normalized = []
        for day in raw_weekdays:
            if isinstance(day, int) and 0 <= day <= 6:
                normalized.append(day)
                continue

            key = str(day).strip().lower()
            if key not in WEEKDAY_MAP:
                raise ValueError(f"지원하지 않는 요일 값: {day}")
            normalized.append(WEEKDAY_MAP[key])

        return sorted(set(normalized))

    def normalize_times(self, raw_times):
        if not isinstance(raw_times, list) or not raw_times:
            raise ValueError("times는 최소 1개 이상의 HH:MM 문자열 리스트여야 합니다.")

        normalized = []
        for time_value in raw_times:
            candidate = str(time_value).strip().replace(",", ":")
            try:
                t = datetime.strptime(candidate, "%H:%M")
            except ValueError as exc:
                raise ValueError(f"잘못된 시간 형식: {time_value}") from exc
            normalized.append(t.strftime("%H:%M"))

        return sorted(set(normalized))

    def validate_and_normalize_config(self, data):
        if not isinstance(data, dict):
            raise ValueError("설정 루트는 객체(JSON object)여야 합니다.")

        position = data.get("position", DEFAULT_POSITION)
        if position not in {"center", "bottom_right"}:
            raise ValueError("position은 center 또는 bottom_right 만 허용됩니다.")

        alarms = data.get("alarms")
        if not isinstance(alarms, list) or not alarms:
            raise ValueError("alarms는 최소 1개 이상의 리스트여야 합니다.")

        normalized_alarms = []
        for idx, alarm in enumerate(alarms):
            if not isinstance(alarm, dict):
                raise ValueError(f"alarms[{idx}]는 객체여야 합니다.")

            alarm_type = alarm.get("type")
            if alarm_type is None:
                alarm_type = "once" if "date" in alarm else "daily"

            if alarm_type not in {"once", "daily", "weekday"}:
                raise ValueError(f"alarms[{idx}].type은 once/daily/weekday 중 하나여야 합니다.")

            normalized_alarm = {
                "type": alarm_type,
                "times": self.normalize_times(alarm.get("times", [])),
                "title": str(alarm.get("title", "알람")).strip() or "알람",
                "message": str(alarm.get("message", "확인할 작업이 있어요.")).strip() or "확인할 작업이 있어요.",
            }

            if alarm_type == "once":
                date_value = alarm.get("date")
                if not date_value:
                    raise ValueError(f"alarms[{idx}]는 once 타입일 때 date가 필요합니다.")
                try:
                    datetime.strptime(str(date_value), "%Y-%m-%d")
                except ValueError as exc:
                    raise ValueError(f"alarms[{idx}].date 형식은 YYYY-MM-DD 이어야 합니다.") from exc
                normalized_alarm["date"] = str(date_value)

            if alarm_type == "weekday":
                weekdays = alarm.get("weekdays")
                if not isinstance(weekdays, list) or not weekdays:
                    raise ValueError(f"alarms[{idx}]는 weekday 타입일 때 weekdays 리스트가 필요합니다.")
                normalized_alarm["weekdays"] = self.normalize_weekdays(weekdays)

            normalized_alarms.append(normalized_alarm)

        return {"position": position, "alarms": normalized_alarms}

    def load_config(self):
        if not os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
            return self.validate_and_normalize_config(DEFAULT_CONFIG)

        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            return self.validate_and_normalize_config(loaded)
        except Exception as exc:
            messagebox.showerror(
                "설정 파일 오류",
                f"{CONFIG_FILE} 파일을 읽을 수 없거나 형식이 잘못되었습니다.\n\n{exc}",
            )
            return self.validate_and_normalize_config(DEFAULT_CONFIG)

    def reload_config(self):
        with self.lock:
            self.config = self.load_config()

    def is_alarm_due_today(self, alarm, now):
        alarm_type = alarm.get("type")
        if alarm_type == "daily":
            return True
        if alarm_type == "once":
            return alarm.get("date") == now.strftime("%Y-%m-%d")
        if alarm_type == "weekday":
            return now.weekday() in alarm.get("weekdays", [])
        return False

    def get_due_alarms(self, now):
        due = []
        current_minute = now.strftime("%H:%M")
        occurrence_date = now.strftime("%Y-%m-%d")

        alarms = self.config.get("alarms", [])
        for idx, item in enumerate(alarms):
            if not self.is_alarm_due_today(item, now):
                continue

            for t in item.get("times", []):
                alarm_key = f"{occurrence_date}|{idx}|{t}|{item.get('title', '알람')}"
                if t == current_minute and alarm_key not in self.triggered:
                    due.append(
                        {
                            "key": alarm_key,
                            "title": item.get("title", "알람"),
                            "message": item.get("message", "확인할 작업이 있어요."),
                        }
                    )
        return due

    def get_due_snoozed(self, now):
        due = []
        with self.lock:
            remaining = []
            for item in self.snoozed:
                if item["due"] <= now:
                    due.append(item)
                else:
                    remaining.append(item)
            self.snoozed = remaining
        return due

    def schedule_snooze(self, title, message, minutes=5):
        due_at = datetime.now() + timedelta(minutes=minutes)
        with self.lock:
            self.snoozed.append({"due": due_at, "title": title, "message": message})

    def open_config_file(self):
        try:
            os.startfile(CONFIG_FILE)
        except OSError as exc:
            show_message("error", "설정 파일 열기 실패", str(exc))

    def show_status_popup(self):
        show_message("info", "알람 상태", get_status_message())

    def mark_triggered(self, key):
        with self.lock:
            self.triggered.add(key)
            if len(self.triggered) > 5000:
                self.triggered = set(sorted(self.triggered)[-2000:])

    def show_popup(self, title, message):
        popup = tk.Toplevel(self.root)
        popup.title(title)
        popup.attributes("-topmost", True)
        popup.resizable(False, False)
        popup.geometry(WINDOW_GEOMETRY)
        popup.configure(bg="#f7f7f7")

        frame = ttk.Frame(popup, padding=16)
        frame.pack(fill="both", expand=True)

        badge = ttk.Label(frame, text="⏰", font=("Malgun Gothic", 20, "bold"))
        badge.pack(anchor="w")

        title_label = ttk.Label(frame, text=title, font=("Malgun Gothic", 14, "bold"))
        title_label.pack(anchor="w", pady=(2, 8))

        message_label = ttk.Label(
            frame,
            text=message,
            font=("Malgun Gothic", 11),
            wraplength=390,
            justify="left",
        )
        message_label.pack(anchor="w", fill="x")

        help_label = ttk.Label(frame, text="지금 할 일이라면 바로 처리하세요.", font=("Malgun Gothic", 9))
        help_label.pack(anchor="w", pady=(8, 0))

        button_frame = ttk.Frame(frame)
        button_frame.pack(fill="x", pady=(16, 0))

        snooze_button = ttk.Button(
            button_frame,
            text="5분 후 다시",
            command=lambda: (self.schedule_snooze(title, message, 5), popup.destroy()),
        )
        snooze_button.pack(side="left")

        close_button = ttk.Button(button_frame, text="닫기", command=popup.destroy)
        close_button.pack(side="right")

        popup.bind("<Escape>", lambda _event: popup.destroy())

        popup.update_idletasks()
        self.place_popup(popup)
        popup.lift()
        popup.focus_force()

    def place_popup(self, popup):
        popup.update_idletasks()
        width = popup.winfo_width()
        height = popup.winfo_height()
        screen_w = popup.winfo_screenwidth()
        screen_h = popup.winfo_screenheight()

        position = self.config.get("position", DEFAULT_POSITION)

        if position == "bottom_right":
            x = screen_w - width - 30
            y = screen_h - height - 70
        else:
            x = (screen_w // 2) - (width // 2)
            y = (screen_h // 2) - (height // 2)

        popup.geometry(f"{width}x{height}+{x}+{y}")

    def scheduler_loop(self):
        last_checked_minute = None

        while self.running:
            if os.path.exists(STOP_FILE):
                self.root.after(0, self.shutdown)
                break

            self.reload_config()
            now = datetime.now()
            current_minute = now.strftime("%Y-%m-%d %H:%M")

            for snoozed_alarm in self.get_due_snoozed(now):
                self.root.after(0, self.show_popup, snoozed_alarm["title"], snoozed_alarm["message"])

            if current_minute != last_checked_minute:
                due_alarms = self.get_due_alarms(now)
                for alarm in due_alarms:
                    self.mark_triggered(alarm["key"])
                    self.root.after(0, self.show_popup, alarm["title"], alarm["message"])
                last_checked_minute = current_minute

            elapsed = 0.0
            while self.running and elapsed < CHECK_INTERVAL_SECONDS:
                if os.path.exists(STOP_FILE):
                    self.root.after(0, self.shutdown)
                    return
                if self.stop_event.wait(timeout=0.5):
                    return
                elapsed += 0.5

    def shutdown(self):
        if not self.running:
            return
        self.running = False
        self.stop_event.set()
        if self.tray_icon:
            self.tray_icon.stop()
            self.tray_icon = None
        remove_file(STOP_FILE)
        if self.root.winfo_exists():
            self.root.quit()
            self.root.destroy()

    def run(self):
        self.root.protocol("WM_DELETE_WINDOW", self.shutdown)
        self.tray_icon.start()
        thread = threading.Thread(target=self.scheduler_loop, daemon=True)
        thread.start()
        self.root.after(0, mark_ready)
        updater.check_async(lambda found: self.root.after(0, lambda: messagebox.showinfo("업데이트", f"새 안정 버전 {found['version']} 사용 가능. 트레이 메뉴에서 업데이트 확인을 선택하세요.", parent=self.root)))
        self.root.mainloop()
        self.running = False
        remove_file(PID_FILE)
        remove_file(STOP_FILE)


def parse_args():
    parser = argparse.ArgumentParser(description="Windows alarm popup app")
    parser.add_argument(
        "command",
        nargs="?",
        choices=["start", "stop", "status", "check-updates", "update", "version", "smoke-test"],
        default="start",
        help="start: 실행, stop: 종료, status: 상태 확인",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    if args.command == "version":
        from app_version import VERSION
        print(VERSION)
    elif args.command == "smoke-test":
        assert Path(ICON_FILE).is_file()
        assert Path(__file__).with_name("apply-update.ps1").is_file()
        root = tk.Tk(); root.iconbitmap(ICON_FILE); root.update(); root.destroy()
    elif args.command == "check-updates":
        try: check_cli()
        except Exception as exc: print(f"Update check unavailable: {exc}")
    elif args.command == "update":
        manual_update(args=["start"])
    elif args.command == "stop":
        ok, message = stop_running_app()
        print(message)
        show_message("info" if ok else "error", "알람 종료", message)
    elif args.command == "status":
        message = get_status_message()
        print(message)
        show_message("info", "알람 상태", message)
    else:
        try:
            ensure_single_instance()
            app = AlarmApp()
            app.run()
        except RuntimeError as exc:
            message = str(exc)
            print(message)
            show_message("info", "알람 실행", message)
