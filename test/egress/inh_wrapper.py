"""Seed inheritable/ambient CAP_SYS_ADMIN before exec for the jail test."""
import ctypes
import os
import sys


class Header(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]


class Data(ctypes.Structure):
    _fields_ = [("effective", ctypes.c_uint32),
                ("permitted", ctypes.c_uint32),
                ("inheritable", ctypes.c_uint32)]


libc = ctypes.CDLL(None, use_errno=True)
header = Header(0x20080522, 0)
data = (Data * 2)()
if libc.capget(ctypes.byref(header), data) != 0:
    sys.exit("cannot inspect inherited capability")
data[0].inheritable |= 1 << 21
if libc.capset(ctypes.byref(header), data) != 0:
    sys.exit("cannot set inherited capability")
if sys.argv[1] == "ambient":
    if libc.prctl(47, 2, 21, 0, 0) != 0:
        sys.exit("cannot raise ambient capability")
os.execv(sys.argv[2], sys.argv[2:])
