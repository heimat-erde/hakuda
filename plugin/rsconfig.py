#!/usr/bin/env python3

import sys
import logging
from collections import namedtuple

# networking settings
HOST = "localhost"
PORT = 9100

# encoding settings (for data going in/out the plugin)
RS_ENCODING = "utf-8"

# global log level (console output)
LOG_LEVEL = logging.INFO

# log prefix to identify plugin
LOG_PREFIX = "sync"


def rs_encode(buffer_str):
    return buffer_str.encode(RS_ENCODING)


def rs_decode(buffer_bytes):
    return buffer_bytes.decode(RS_ENCODING)


class SyncStatus:
    IDLE = "idle"
    ENABLED = "listening"
    RUNNING = "connected"


DBG_DIALECTS = {
    "x64_dbg": {
        "go": "run",
        "si": "stepin",
        "so": "stepout",
        "bpt": "dis",
        "bp": "bp ",
        "bpc": "bc ",
        "hbp": "bph ",
        "prefix": "sync ",
        "go_addr": "j ",
        "oneshot_post": "",
    },
}


def rs_log(s, lvl=logging.INFO):
    if lvl >= LOG_LEVEL:
        print("[%s] %s" % (LOG_PREFIX, s))
