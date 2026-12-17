from __future__ import annotations

import argparse
import ctypes as c
from ctypes import wintypes as w
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import time


u = c.WinDLL('user32', use_last_error=True)
k = c.WinDLL('kernel32', use_last_error=True)


class STARTUPINFO(c.Structure):
    _fields_ = [
        ('cb', w.DWORD), ('lpReserved', w.LPWSTR), ('lpDesktop', w.LPWSTR),
        ('lpTitle', w.LPWSTR), ('dwX', w.DWORD), ('dwY', w.DWORD),
        ('dwXSize', w.DWORD), ('dwYSize', w.DWORD), ('dwXCountChars', w.DWORD),
        ('dwYCountChars', w.DWORD), ('dwFillAttribute', w.DWORD), ('dwFlags', w.DWORD),
        ('wShowWindow', w.WORD), ('cbReserved2', w.WORD), ('lpReserved2', c.c_void_p),
        ('hStdInput', w.HANDLE), ('hStdOutput', w.HANDLE), ('hStdError', w.HANDLE),
    ]


class PROCESS_INFORMATION(c.Structure):
    _fields_ = [('hProcess', w.HANDLE), ('hThread', w.HANDLE), ('pid', w.DWORD), ('tid', w.DWORD)]


WINDOWPROC = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)


def signature(dll, method, result, *arguments):
    fn = getattr(dll, method)
    fn.restype = result
    fn.argtypes = arguments
    return fn


create_desktop = signature(u, 'CreateDesktopW', w.HANDLE, w.LPCWSTR, w.LPCWSTR, c.c_void_p, w.DWORD, w.DWORD, c.c_void_p)
close_desktop = signature(u, 'CloseDesktop', w.BOOL, w.HANDLE)
enum_desktop = signature(u, 'EnumDesktopWindows', w.BOOL, w.HANDLE, WINDOWPROC, w.LPARAM)
enum_children = signature(u, 'EnumChildWindows', w.BOOL, w.HWND, WINDOWPROC, w.LPARAM)
window_visible = signature(u, 'IsWindowVisible', w.BOOL, w.HWND)
window_process = signature(u, 'GetWindowThreadProcessId', w.DWORD, w.HWND, c.POINTER(w.DWORD))
window_label = signature(u, 'GetWindowTextW', c.c_int, w.HWND, w.LPWSTR, c.c_int)
window_class = signature(u, 'GetClassNameW', c.c_int, w.HWND, w.LPWSTR, c.c_int)
window_dimensions = signature(u, 'GetWindowRect', w.BOOL, w.HWND, c.POINTER(w.RECT))
client_dimensions = signature(u, 'GetClientRect', w.BOOL, w.HWND, c.POINTER(w.RECT))
message = signature(u, 'PostMessageW', w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
move_window = signature(u, 'SetWindowPos', w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
create_process = signature(k, 'CreateProcessW', w.BOOL, w.LPCWSTR, w.LPWSTR, c.c_void_p, c.c_void_p,
                           w.BOOL, w.DWORD, c.c_void_p, w.LPCWSTR, c.POINTER(STARTUPINFO), c.POINTER(PROCESS_INFORMATION))
exit_code = signature(k, 'GetExitCodeProcess', w.BOOL, w.HANDLE, c.POINTER(w.DWORD))
terminate = signature(k, 'TerminateProcess', w.BOOL, w.HANDLE, w.UINT)
wait = signature(k, 'WaitForSingleObject', w.DWORD, w.HANDLE, w.DWORD)
close_handle = signature(k, 'CloseHandle', w.BOOL, w.HANDLE)


def owned_windows(desktop, pid, parent=None):
    windows = []

    @WINDOWPROC
    def visit(hwnd, _):
        process = w.DWORD()
        window_process(hwnd, c.byref(process))
        if process.value == pid and window_visible(hwnd):
            label = c.create_unicode_buffer(256)
            cls = c.create_unicode_buffer(256)
            rect = w.RECT()
            window_label(hwnd, label, len(label))
            window_class(hwnd, cls, len(cls))
            window_dimensions(hwnd, c.byref(rect))
            windows.append((hwnd, label.value, cls.value, (rect.left, rect.top, rect.right, rect.bottom)))
        return True

    if parent:
        enum_children(parent, visit, 0)
    else:
        enum_desktop(desktop, visit, 0)
    return windows




get_parent = signature(u, 'GetParent', w.HWND, w.HWND)
map_key = signature(u, 'MapVirtualKeyW', w.UINT, w.UINT, w.UINT)
is_enabled = signature(u, 'IsWindowEnabled', w.BOOL, w.HWND)
WM_SETFOCUS, WM_KEYDOWN, WM_KEYUP = 0x0007, 0x0100, 0x0101
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202
STILL_ACTIVE = 259
FX_WINDOW, FX_SHELL, FX_POPUP = 'FXWindow', 'FXTopWindow', 'FXPopup'
VK_F9 = 0x78


def width(window):
    left, _, right, _ = window[3]
    return right - left


def height(window):
    _, top, _, bottom = window[3]
    return bottom - top


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


class HiddenSUMO:
    def __init__(self, binary, network, scratch):
        self.binary = binary
        self.network = network
        self.scratch = scratch
        self.process = PROCESS_INFORMATION()
        self.desktop = None

    def __enter__(self):
        name = f'SUMO_RecentSettings_{os.getpid()}'
        self.desktop = create_desktop(name, None, None, 0, 0xC7, None)
        if not self.desktop:
            raise c.WinError(c.get_last_error())
        startup = STARTUPINFO(cb=c.sizeof(STARTUPINFO), lpDesktop=name)
        args = [str(self.binary), '-n', str(self.network), '--language', 'en',
                '--window-size', '1050,680', '--window-pos', '50,50',
                '--log', str(self.scratch / 'sumo.log')]
        command = c.create_unicode_buffer(subprocess.list2cmdline(args))
        if not create_process(str(self.binary), command, None, None, False, 0, None,
                              str(self.scratch), c.byref(startup), c.byref(self.process)):
            error = c.get_last_error()
            close_desktop(self.desktop)
            self.desktop = None
            raise c.WinError(error)
        print(f'Started SUMO PID {self.process.pid} on the hidden desktop.', flush=True)
        return self

    def __exit__(self, *_):
        # FOX writes settings on orderly shutdown. Close only our process by handle.
        if self.process.hProcess:
            if wait(self.process.hProcess, 0) == 258:
                terminate(self.process.hProcess, 0)
                wait(self.process.hProcess, 5000)
            close_handle(self.process.hThread)
            close_handle(self.process.hProcess)
        if self.desktop:
            close_desktop(self.desktop)

    def windows(self, parent=None):
        return owned_windows(self.desktop, self.process.pid, parent)

    def direct(self, parent):
        return [item for item in self.windows(parent) if get_parent(item[0]) == parent]

    def wait_until(self, label, predicate, seconds=20):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            code = w.DWORD()
            if not exit_code(self.process.hProcess, c.byref(code)):
                raise c.WinError(c.get_last_error())
            if code.value != STILL_ACTIVE:
                raise RuntimeError(f'SUMO exited with status {code.value:#010x} while waiting for {label}.')
            result = predicate()
            if result:
                return result
            time.sleep(0.12)
        raise RuntimeError(f'Timed out waiting for {label}. Owned top-level windows: {self.windows()}')

    def post(self, hwnd, event, key=0, data=0):
        pid = w.DWORD()
        window_process(hwnd, c.byref(pid))
        require(pid.value == self.process.pid, 'Message target does not belong to this probe.')
        if not message(hwnd, event, key, data):
            raise c.WinError(c.get_last_error())

    def key(self, hwnd, vk):
        packed = 1 | (map_key(vk, 0) << 16)
        self.post(hwnd, WM_KEYDOWN, vk, packed)
        self.post(hwnd, WM_KEYUP, vk, packed | 0xc0000000)

    def click(self, window, *, hold=False):
        hwnd = window[0]
        point = width(window) // 2 | ((height(window) // 2) << 16)
        for event, key in ((WM_MOUSEMOVE, 0), (WM_LBUTTONDOWN, 1)):
            self.post(hwnd, event, key, point)
            time.sleep(0.08)
        if not hold:
            self.post(hwnd, WM_LBUTTONUP, 0, point)

    def named(self, caption):
        return next((window for window in self.windows() if window[1] == caption and window[2] == FX_SHELL), None)

    def view_settings(self):
        main = self.wait_until('the main SUMO window', lambda: next(
            (item for item in self.windows() if 'SUMO' in item[1] and item[2] == FX_SHELL), None))
        canvas = self.wait_until('the loaded network canvas', lambda: next(
            (item for item in self.windows(main[0]) if item[2] == 'FXGLCanvas'), None))
        for target in (main, canvas, main, canvas):
            self.post(main[0], WM_SETFOCUS)
            self.key(target[0], VK_F9)
            time.sleep(0.6)
            dialog = self.named('View Settings')
            if dialog:
                return dialog
        raise AssertionError(f'F9 did not open View Settings: {self.windows()}')

    def view_toolbar(self, dialog):
        # The visible first row of the content frame owns the scheme selector,
        # four equal-sized icon buttons and the separator or Recent button.
        content = max(self.direct(dialog[0]), key=lambda window: width(window) * height(window))
        header = min(self.direct(content[0]), key=lambda window: window[3][1])
        controls = sorted(self.direct(header[0]), key=lambda window: window[3][0])
        require(len(controls) >= 7 and all(item[2] == FX_WINDOW for item in controls[:7]),
                ('Unexpected View Settings toolbar', controls))
        icons = controls[1:5]
        size = width(icons[0]), height(icons[0])
        require(all((width(icon), height(icon)) == size for icon in icons)
                and width(controls[0]) > size[0], ('Unexpected toolbar icon arrangement', controls))
        return icons, controls[5], controls[6]

    def new_popup(self, what, button):
        previous = {item[0] for item in self.windows()}
        # FOX posts its menu on button down. A synthetic release from an
        # inactive desktop can be interpreted as an outside click.
        self.click(button, hold=True)
        return self.wait_until(what, lambda: next((window for window in self.windows()
                               if window[2] == FX_POPUP and window[0] not in previous), None), seconds=8)


def main():
    parser = argparse.ArgumentParser(description='Verify the SUMO View Settings recent-files control on a hidden Windows desktop.')
    parser.add_argument('mode', choices=('baseline', 'candidate'))
    parser.add_argument('binary', type=Path)
    parser.add_argument('network', type=Path)
    parser.add_argument('--sha256', help='Require an exact GUI executable SHA-256 digest')
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    network = args.network.resolve(strict=True)
    with binary.open('rb') as file:
        digest = hashlib.file_digest(file, 'sha256').hexdigest()
    if args.sha256:
        require(digest.casefold() == args.sha256.casefold(), f'Unexpected binary SHA-256: {digest}')
    print(f'Verifying {args.mode}: {binary.name} ({digest})', flush=True)
    with tempfile.TemporaryDirectory(prefix='sumo-recent-settings-') as scratch:
        with HiddenSUMO(binary, network, Path(scratch)) as gui:
            dialog = gui.view_settings()
            icons, adjacent, next_control = gui.view_toolbar(dialog)
            if args.mode == 'baseline':
                require(width(adjacent) <= 4, ('Expected separator immediately after Import', adjacent))
                gui.click(icons[-1])
                gui.wait_until('the Import view settings dialog', lambda: gui.named('Import view settings'))
                print('Baseline opened Import and has a separator immediately after it. Recent is absent.', flush=True)
            else:
                require(width(adjacent) > width(icons[-1]) and width(next_control) <= 4
                        and is_enabled(adjacent[0]), ('Expected Recent followed by the separator', adjacent, next_control))
                popup = gui.new_popup('the Recent View Settings popup', adjacent)
                print(f'Candidate opened Recent beside Import. Popup rectangle: {popup[3]}.', flush=True)


if __name__ == '__main__':
    main()
