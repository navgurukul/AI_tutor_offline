"""The machine's state when a turn runs: free memory and power source (15 §4.2).

Slow turns on school laptops are mostly explained by the machine: battery power and memory
pressure slow the CPU-bound model. Each reading takes microseconds, so a turn can afford one.
A value is None where the platform does not offer it cheaply: power is read on Windows only,
free memory on Windows and Linux.
"""

import os
import sys
from typing import Literal

PowerSource = Literal["ac", "battery"]

_MB = 1024 * 1024


def ram_total_mb() -> int | None:
    memory = _memory()
    if memory is not None:
        return memory[0] // _MB
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // _MB
    except (ValueError, OSError, AttributeError):
        return None


def free_ram_mb() -> int | None:
    memory = _memory()
    return None if memory is None else memory[1] // _MB


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _MemoryStatus(ctypes.Structure):  # MEMORYSTATUSEX
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    class _PowerStatus(ctypes.Structure):  # SYSTEM_POWER_STATUS
        _fields_ = [
            ("ACLineStatus", ctypes.c_ubyte),
            ("BatteryFlag", ctypes.c_ubyte),
            ("BatteryLifePercent", ctypes.c_ubyte),
            ("SystemStatusFlag", ctypes.c_ubyte),
            ("BatteryLifeTime", wintypes.DWORD),
            ("BatteryFullLifeTime", wintypes.DWORD),
        ]

    def _memory() -> tuple[int, int] | None:
        status = _MemoryStatus()
        status.dwLength = ctypes.sizeof(_MemoryStatus)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return status.ullTotalPhys, status.ullAvailPhys

    def power_source() -> PowerSource | None:
        status = _PowerStatus()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return None
        # 0 is battery, 1 is mains, 255 is unknown.
        return {0: "battery", 1: "ac"}.get(status.ACLineStatus)

elif sys.platform == "linux":

    def _memory() -> tuple[int, int] | None:
        try:
            with open("/proc/meminfo", encoding="ascii") as meminfo:
                fields = dict(line.split(":", 1) for line in meminfo)
            total, available = fields["MemTotal"], fields["MemAvailable"]
            return int(total.split()[0]) * 1024, int(available.split()[0]) * 1024
        except (OSError, KeyError, ValueError):
            return None

    def power_source() -> PowerSource | None:
        return None

else:

    def _memory() -> tuple[int, int] | None:
        return None

    def power_source() -> PowerSource | None:
        return None
