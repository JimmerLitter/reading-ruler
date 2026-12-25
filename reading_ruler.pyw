"""Reading Ruler: dims the whole screen except one horizontal band.

Ctrl+Alt+R toggles it. Drag the yellow handle on the left edge to move the band,
scroll the wheel over the handle to resize it. Everything else is click-through.

Windows only, standard library only.
"""

import ctypes
import json
import os
import subprocess
import sys
import winreg
from ctypes import wintypes as w
from dataclasses import asdict, dataclass
from pathlib import Path

APP_NAME = "Reading Ruler"
HOTKEY_LABEL = "Ctrl+Alt+R"
HOTKEY_VK = ord("R")
OPACITY_CHOICES = (40, 55, 70, 85, 95)

# Logical pixels (scaled by the monitor's DPI).
MIN_HEIGHT = 20
WHEEL_STEP = 8
HANDLE_W = 16
HANDLE_H = 44

CONFIG_PATH = Path(os.environ.get("APPDATA", Path.home())) / "reading-ruler" / "config.json"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


# --- Band geometry and settings (no Win32 in here, so it can be unit tested) ---


@dataclass
class Config:
    center: float = 0.42  # band centre, as a fraction of the monitor's height
    height: float = 78  # logical pixels, about 3 lines of body text
    opacity: int = 70  # percent


def load_config(path=CONFIG_PATH):
    """Read saved settings, falling back to the default for anything missing or bad."""
    cfg = Config()
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        limits = {"center": (0, 1), "height": (MIN_HEIGHT, 10_000), "opacity": (10, 100)}
        for key, (low, high) in limits.items():
            value = data.get(key)
            if type(value) in (int, float) and low <= value <= high:
                setattr(cfg, key, value)
    except (OSError, ValueError, AttributeError):
        pass
    cfg.opacity = int(cfg.opacity)
    return cfg


def save_config(cfg, path=CONFIG_PATH):
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
    except OSError:
        pass  # losing the saved position is not worth crashing over


def band_edges(cfg, monitor_height, scale):
    """Return (top, bottom) of the band in physical pixels, always fully on screen."""
    height = round(max(MIN_HEIGHT * scale, min(cfg.height * scale, monitor_height * 0.8)))
    top = round(cfg.center * monitor_height - height / 2)
    top = max(0, min(top, monitor_height - height))
    return top, top + height


# --- Win32 plumbing ---

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
shcore = ctypes.WinDLL("shcore", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
UINT_PTR = ctypes.c_size_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TRANSPARENT = 0x8, 0x20
WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x80, 0x80000, 0x8000000
OVERLAY_STYLE = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE

WM_DESTROY, WM_PAINT, WM_CLOSE, WM_ENDSESSION = 0x02, 0x0F, 0x10, 0x16
WM_DISPLAYCHANGE, WM_HOTKEY, WM_APP = 0x7E, 0x312, 0x8000
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x200, 0x201, 0x202
WM_RBUTTONUP, WM_MOUSEWHEEL, WM_CAPTURECHANGED = 0x205, 0x20A, 0x215
WM_TRAY, WM_TOGGLE = WM_APP + 1, WM_APP + 2

SW_HIDE = 0
HWND_TOPMOST = w.HWND(-1)
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x10, 0x40
LWA_ALPHA = 2
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 1, 2, 0x4000
MONITOR_DEFAULTTONEAREST = 2
IDC_ARROW, IDC_SIZENS = 32512, 32645
MF_CHECKED, MF_POPUP, MF_SEPARATOR = 0x8, 0x10, 0x800
TPM_RIGHTBUTTON, TPM_NONOTIFY, TPM_RETURNCMD = 0x2, 0x80, 0x100
NIM_ADD, NIM_DELETE = 0, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MB_ICONWARNING = 0x30

HANDLE_COLOR = 0x33C4FF  # COLORREF is 0x00BBGGRR, so this is amber
GRIP_COLOR = 0x1A4A66


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HICON),
        ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH),
        ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", w.HDC), ("fErase", w.BOOL), ("rcPaint", w.RECT),
        ("fRestore", w.BOOL), ("fIncUpdate", w.BOOL), ("rgbReserved", ctypes.c_byte * 32),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
        ("uCallbackMessage", w.UINT), ("hIcon", w.HICON), ("szTip", w.WCHAR * 128),
        ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256),
        ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HICON),
    ]


def declare(dll, name, restype, *argtypes):
    func = getattr(dll, name)
    func.restype = restype
    func.argtypes = argtypes


# Handles are 64-bit, so every signature is spelled out: ctypes would truncate them to int.
declare(kernel32, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)
declare(user32, "RegisterClassW", w.ATOM, ctypes.POINTER(WNDCLASSW))
declare(user32, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
declare(user32, "DefWindowProcW", LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
declare(user32, "DestroyWindow", w.BOOL, w.HWND)
declare(user32, "FindWindowW", w.HWND, w.LPCWSTR, w.LPCWSTR)
declare(user32, "GetMessageW", ctypes.c_int, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
declare(user32, "DispatchMessageW", LRESULT, ctypes.POINTER(w.MSG))
declare(user32, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
declare(user32, "PostQuitMessage", None, ctypes.c_int)
declare(user32, "RegisterWindowMessageW", w.UINT, w.LPCWSTR)
declare(user32, "RegisterHotKey", w.BOOL, w.HWND, ctypes.c_int, w.UINT, w.UINT)
declare(user32, "SetWindowPos", w.BOOL, w.HWND, w.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, w.UINT)
declare(user32, "ShowWindow", w.BOOL, w.HWND, ctypes.c_int)
declare(user32, "SetLayeredWindowAttributes", w.BOOL, w.HWND, w.COLORREF, w.BYTE, w.DWORD)
declare(user32, "SetForegroundWindow", w.BOOL, w.HWND)
declare(user32, "SetCapture", w.HWND, w.HWND)
declare(user32, "ReleaseCapture", w.BOOL)
declare(user32, "GetCursorPos", w.BOOL, ctypes.POINTER(w.POINT))
declare(user32, "MonitorFromPoint", w.HMONITOR, w.POINT, w.DWORD)
declare(user32, "GetMonitorInfoW", w.BOOL, w.HMONITOR, ctypes.POINTER(MONITORINFO))
declare(shcore, "GetDpiForMonitor", ctypes.c_long, w.HMONITOR, ctypes.c_int,
        ctypes.POINTER(w.UINT), ctypes.POINTER(w.UINT))
declare(user32, "SetProcessDpiAwarenessContext", w.BOOL, w.HANDLE)
declare(user32, "LoadCursorW", w.HANDLE, w.HINSTANCE, w.LPVOID)
declare(user32, "CreateIcon", w.HICON, w.HINSTANCE, ctypes.c_int, ctypes.c_int,
        w.BYTE, w.BYTE, ctypes.c_char_p, ctypes.c_char_p)
declare(user32, "GetClientRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT))
declare(user32, "BeginPaint", w.HDC, w.HWND, ctypes.POINTER(PAINTSTRUCT))
declare(user32, "EndPaint", w.BOOL, w.HWND, ctypes.POINTER(PAINTSTRUCT))
declare(user32, "FillRect", ctypes.c_int, w.HDC, ctypes.POINTER(w.RECT), w.HBRUSH)
declare(user32, "CreatePopupMenu", w.HMENU)
declare(user32, "AppendMenuW", w.BOOL, w.HMENU, w.UINT, UINT_PTR, w.LPCWSTR)
declare(user32, "TrackPopupMenu", w.BOOL, w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, w.HWND, w.LPVOID)
declare(user32, "DestroyMenu", w.BOOL, w.HMENU)
declare(user32, "MessageBoxW", ctypes.c_int, w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT)
declare(gdi32, "CreateSolidBrush", w.HBRUSH, w.COLORREF)
declare(shell32, "Shell_NotifyIconW", w.BOOL, w.DWORD, ctypes.POINTER(NOTIFYICONDATAW))


def cursor_pos():
    point = w.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point


def monitor_at(point):
    """Return (RECT, dpi scale) of the monitor nearest to a point."""
    handle = user32.MonitorFromPoint(point, MONITOR_DEFAULTTONEAREST)
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(handle, ctypes.byref(info))
    dpi_x, dpi_y = w.UINT(96), w.UINT(96)
    shcore.GetDpiForMonitor(handle, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
    return info.rcMonitor, dpi_y.value / 96


def make_icon(size=32):
    """Dark tile with an amber band across it."""
    rows = []
    for y in range(size):
        in_band = size * 3 // 8 <= y < size * 5 // 8
        pixel = b"\x33\xc4\xff\xff" if in_band else b"\x40\x38\x34\xff"  # BGRA
        edge = y < 3 or y >= size - 3
        rows.append((b"\0\0\0\0" if edge else pixel) * size)
    and_mask = b"\0" * (size * size // 8)
    return user32.CreateIcon(None, size, size, 1, 32, and_mask, b"".join(rows))


# --- Start at login (per-user registry entry, toggled from the tray menu) ---


def login_command():
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return subprocess.list2cmdline([str(pythonw), str(Path(__file__).resolve()), "--hidden"])


def starts_at_login():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, APP_NAME)[0] == login_command()
    except OSError:
        return False


def set_start_at_login(enabled):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, login_command())
        else:
            winreg.DeleteValue(key, APP_NAME)


# --- The app ---


class Ruler:
    MAIN_CLASS = "ReadingRulerMain"
    DIM_CLASS = "ReadingRulerDim"
    HANDLE_CLASS = "ReadingRulerHandle"

    def __init__(self):
        self.cfg = load_config()
        self.visible = False
        self.drag_offset = None  # cursor-to-centre distance while dragging
        self.monitor, self.scale = monitor_at(cursor_pos())
        self.grip_brush = gdi32.CreateSolidBrush(GRIP_COLOR)

        self._procs = []  # keeps the ctypes callbacks alive
        self._register(self.MAIN_CLASS, self._main_proc, IDC_ARROW, 0)
        self._register(self.DIM_CLASS, user32.DefWindowProcW, IDC_ARROW, 0x000000)
        self._register(self.HANDLE_CLASS, self._handle_proc, IDC_SIZENS, HANDLE_COLOR)

        self.taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self.main = self._window(self.MAIN_CLASS, 0)
        self.dims = [self._window(self.DIM_CLASS, OVERLAY_STYLE | WS_EX_TRANSPARENT) for _ in range(2)]
        self.handle = self._window(self.HANDLE_CLASS, OVERLAY_STYLE)
        user32.SetLayeredWindowAttributes(self.handle, 0, 230, LWA_ALPHA)
        self._apply_opacity()

        self.icon = make_icon()
        self._add_tray_icon()
        self.hotkey_ok = bool(user32.RegisterHotKey(
            self.main, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, HOTKEY_VK))

    def _register(self, name, proc, cursor, color):
        callback = WNDPROC(proc)
        self._procs.append(callback)
        cls = WNDCLASSW(
            lpfnWndProc=callback, hInstance=kernel32.GetModuleHandleW(None), lpszClassName=name,
            hCursor=user32.LoadCursorW(None, cursor), hbrBackground=gdi32.CreateSolidBrush(color))
        if not user32.RegisterClassW(ctypes.byref(cls)):
            raise ctypes.WinError(ctypes.get_last_error())

    def _window(self, cls, ex_style):
        hwnd = user32.CreateWindowExW(ex_style, cls, APP_NAME, WS_POPUP, 0, 0, 0, 0,
                                      None, None, kernel32.GetModuleHandleW(None), None)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        return hwnd

    # Showing, hiding, laying out

    def toggle(self):
        self.hide() if self.visible else self.show()

    def show(self):
        self.monitor, self.scale = monitor_at(cursor_pos())
        self.visible = True
        self.layout()

    def hide(self):
        self.visible = False
        for hwnd in (*self.dims, self.handle):
            user32.ShowWindow(hwnd, SW_HIDE)

    def layout(self):
        if not self.visible:
            return
        m = self.monitor
        width, height = m.right - m.left, m.bottom - m.top
        top, bottom = band_edges(self.cfg, height, self.scale)
        handle_w, handle_h = round(HANDLE_W * self.scale), round(HANDLE_H * self.scale)
        handle_y = max(0, min((top + bottom - handle_h) // 2, height - handle_h))
        self._place(self.dims[0], m.left, m.top, width, top)
        self._place(self.dims[1], m.left, m.top + bottom, width, height - bottom)
        self._place(self.handle, m.left, m.top + handle_y, handle_w, handle_h)

    @staticmethod
    def _place(hwnd, x, y, width, height):
        user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, width, height, SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def _apply_opacity(self):
        for hwnd in self.dims:
            user32.SetLayeredWindowAttributes(hwnd, 0, round(self.cfg.opacity * 2.55), LWA_ALPHA)

    # Moving and resizing

    def _band(self):
        return band_edges(self.cfg, self.monitor.bottom - self.monitor.top, self.scale)

    def move_center(self, y):
        """Centre the band on y (pixels from the monitor's top), stopping at the edges."""
        height = self.monitor.bottom - self.monitor.top
        top, bottom = self._band()
        half = (bottom - top) / 2
        self.cfg.center = max(half, min(y, height - half)) / height
        self.layout()

    def resize(self, notches):
        height = self.monitor.bottom - self.monitor.top
        limit = height * 0.8 / self.scale
        self.cfg.height = max(MIN_HEIGHT, min(self.cfg.height + notches * WHEEL_STEP, limit))
        self.layout()

    def _handle_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_LBUTTONDOWN:
            top, bottom = self._band()
            self.drag_offset = cursor_pos().y - self.monitor.top - (top + bottom) / 2
            user32.SetCapture(hwnd)
        elif msg == WM_MOUSEMOVE and self.drag_offset is not None:
            self.move_center(cursor_pos().y - self.monitor.top - self.drag_offset)
        elif msg == WM_LBUTTONUP:
            user32.ReleaseCapture()
        elif msg == WM_CAPTURECHANGED:
            self.drag_offset = None
            save_config(self.cfg)
        elif msg == WM_MOUSEWHEEL:
            self.resize(ctypes.c_short(wparam >> 16 & 0xFFFF).value / 120)
            save_config(self.cfg)
        elif msg == WM_RBUTTONUP:
            self.show_menu()
        elif msg == WM_PAINT:
            self._paint_grip(hwnd)
        else:
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        return 0

    def _paint_grip(self, hwnd):
        paint, rect = PAINTSTRUCT(), w.RECT()
        hdc = user32.BeginPaint(hwnd, ctypes.byref(paint))
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        line, gap, inset = round(2 * self.scale), round(6 * self.scale), round(4 * self.scale)
        for i in (-1, 0, 1):
            y = rect.bottom // 2 + i * gap - line // 2
            bar = w.RECT(inset, y, rect.right - inset, y + line)
            user32.FillRect(hdc, ctypes.byref(bar), self.grip_brush)
        user32.EndPaint(hwnd, ctypes.byref(paint))

    # Hotkey, tray icon, menu

    def _main_proc(self, hwnd, msg, wparam, lparam):
        if msg in (WM_HOTKEY, WM_TOGGLE):
            self.toggle()
        elif msg == WM_TRAY and lparam == WM_LBUTTONUP:
            self.toggle()
        elif msg == WM_TRAY and lparam == WM_RBUTTONUP:
            self.show_menu()
        elif msg == WM_DISPLAYCHANGE:
            middle = w.POINT((self.monitor.left + self.monitor.right) // 2,
                             (self.monitor.top + self.monitor.bottom) // 2)
            self.monitor, self.scale = monitor_at(middle)
            self.layout()
        elif msg == self.taskbar_created:  # Explorer restarted and forgot our icon
            self._add_tray_icon()
        elif msg == WM_ENDSESSION:
            save_config(self.cfg)
        elif msg == WM_DESTROY:
            save_config(self.cfg)
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._tray_data()))
            user32.PostQuitMessage(0)
        else:
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        return 0

    def _tray_data(self):
        data = NOTIFYICONDATAW(cbSize=ctypes.sizeof(NOTIFYICONDATAW), hWnd=self.main, uID=1)
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage = WM_TRAY
        data.hIcon = self.icon
        data.szTip = f"{APP_NAME} ({HOTKEY_LABEL})"
        return data

    def _add_tray_icon(self):
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._tray_data()))

    def show_menu(self):
        toggle_id, login_id, quit_id, opacity_base = 1, 2, 3, 100
        at_login = starts_at_login()

        dimming = user32.CreatePopupMenu()
        for percent in OPACITY_CHOICES:
            checked = MF_CHECKED if percent == self.cfg.opacity else 0
            user32.AppendMenuW(dimming, checked, opacity_base + percent, f"{percent}%")
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, 0, toggle_id, f"{'Hide' if self.visible else 'Show'} ruler\t{HOTKEY_LABEL}")
        user32.AppendMenuW(menu, MF_POPUP, dimming, "Dimming")
        user32.AppendMenuW(menu, MF_CHECKED if at_login else 0, login_id, "Start at login")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, 0, quit_id, "Quit")

        # Without the foreground call the menu would not close when you click away from it.
        user32.SetForegroundWindow(self.main)
        point = cursor_pos()
        choice = user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD,
                                       point.x, point.y, 0, self.main, None)
        user32.DestroyMenu(menu)  # also destroys the submenu

        if choice == toggle_id:
            self.toggle()
        elif choice == login_id:
            set_start_at_login(not at_login)
        elif choice == quit_id:
            user32.DestroyWindow(self.main)
        elif choice > opacity_base:
            self.cfg.opacity = choice - opacity_base
            self._apply_opacity()
            save_config(self.cfg)

    def run(self):
        msg = w.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(msg))


def main():
    # Already running? Then launching it again just toggles it.
    running = user32.FindWindowW(Ruler.MAIN_CLASS, None)
    if running:
        user32.PostMessageW(running, WM_TOGGLE, 0, 0)
        return

    user32.SetProcessDpiAwarenessContext(w.HANDLE(-4))  # per-monitor v2: real pixels everywhere
    ruler = Ruler()
    if "--hidden" not in sys.argv[1:]:
        ruler.show()
    if not ruler.hotkey_ok:
        user32.MessageBoxW(None, f"Another app already uses {HOTKEY_LABEL}, so the shortcut won't work.\n"
                                 "You can still click the tray icon to toggle the ruler.",
                           APP_NAME, MB_ICONWARNING)
    ruler.run()


if __name__ == "__main__":
    main()
