import json
import sys
import logging
import threading
from pathlib import Path

from binaryninjaui import UIContext, UIContextNotification

from .rsconfig import rs_log


class DbgRequestHandler:
    """
    Handles all commands sent from the debugger via network requests.

    This class is the main entry point for all incoming data sent from x64_dbg
    """

    NOTICE = "[notice]"
    SYNC = "[sync]"

    def __init__(self, plugin):
        self.plugin = plugin
        self.client_lock = threading.Lock()
        self.req_handlers = {
            "loc": self.req_loc,
            "rbase": self.req_rbase,
            "cmt": self.req_cmt,
            "rcmt": self.req_rcmt,
            "new_dbg": self.req_new_dbg,
            "dbg_quit": self.req_dbg_quit,
            "dbg_err": self.req_dbg_err,
            "module": self.req_module,
            "sync_mode": self.req_sync_mode,
        }

    def parse(self, client, request):
        """
        Thread-safe entry point for parsing a raw request from the debugger.

        It parses the request, dispatches it to the correct handler,
        and executes the command.
        """
        with self.client_lock:
            rs_log(f"received request: {request}", logging.DEBUG)

            # Determine whether request from ret-sync protocol is '[notice]' or '[sync]'.
            req_type = None
            if request.startswith(self.NOTICE):
                req_type = self.NOTICE
            elif request.startswith(self.SYNC):
                req_type = self.SYNC

            if not req_type:
                rs_log(f"unknown request type: {request}", logging.WARNING)
                return

            normalized_req = request[len(req_type) :]
            normalized_req = normalized_req.replace("\\", "\\\\")
            normalized_req = normalized_req.replace("\n", "")
            normalized_req = normalized_req.strip()
            try:
                parsed_req = json.loads(normalized_req)
            except json.JSONDecodeError:
                rs_log(f"failed to decode request: {request}", logging.ERROR)
                return
            rs_log(f"parsed request: {normalized_req}", logging.DEBUG)

            # Inpsect the 'type' field to determine which command to execute
            cmd_type = parsed_req.get("type")

            if cmd_type not in self.req_handlers:
                rs_log(f"unknown command request: {cmd_type}", logging.WARNING)
                return

            # Guard against dispatching '[sync]' messages if synchronization is disabled
            if req_type == self.SYNC and not self.plugin.sync_enabled:
                return

            req_handler = self.req_handlers[cmd_type]
            try:
                req_handler(parsed_req)
            except Exception as e:
                rs_log(f"error executing handler for {cmd_type}: {e}", logging.ERROR)

    def is_windows_dbg(self, dialect):
        """Check if the debugger dialect is for a Windows-only debugger"""
        return dialect in ["windbg", "x64_dbg", "ollydbg2"]

    def req_loc(self, sync):
        """Navigate to a specific offset in the module"""
        offset, base = sync.get("offset"), sync.get("base")
        self.plugin.goto(base, offset)

    def req_rbase(self, sync):
        """Set the remote base address for the current module"""
        self.plugin.set_remote_base(sync.get("rbase"))

    def req_cmt(self, sync):
        """Add a comment at a specific address."""
        offset, base, cmt = sync.get("offset"), sync.get("base"), sync.get("msg")
        self.plugin.add_cmt(base, offset, cmt)

    def req_rcmt(self, sync):
        """Reset (clear) a comment at a specific address"""
        offset, base = sync.get("offset"), sync.get("base")
        self.plugin.reset_cmt(base, offset)

    def req_new_dbg(self, notice):
        """Announces a new debugger connection"""
        dialect = notice.get("dialect")
        module_name = notice.get("msg")
        rs_log(f"new_dbg: {module_name}")
        self.plugin.set_connected(dialect, module_name)

        if sys.platform.startswith("linux") or sys.platform == "darwin":
            if self.is_windows_dbg(dialect):
                global Path
                from pathlib import PureWindowsPath as Path

    def req_dbg_quit(self, notice):
        """Announces a debugger quit and closes the connection"""
        self.plugin.reset_connection_state()

    def req_dbg_err(self, notice):
        """Announces a debugger error and disables synchronization"""
        self.plugin.sync_enabled = False
        rs_log("dbg err: disabling current program", logging.WARNING)

    def req_module(self, notice):
        """Switches the synchronized module to the one active in the debugger"""
        module_path = notice.get("path")
        if not module_path:
            rs_log("req_module: 'path' key missing in notice.", logging.WARNING)
            return

        module = Path(module_path).name
        if not self.plugin.sync_mode_auto:
            rs_log(f"sync mod auto off, dropping mod request ({module})", logging.DEBUG)
        else:
            self.plugin.set_module(module)

    def req_sync_mode(self, notice):
        """Set the automatic module synchronization mode."""
        mode = notice.get("auto")
        if not mode:
            rs_log("req_sync_mode: missing 'auto' key in notice.", logging.WARNING)
            return

        rs_log(f"sync mode auto: {mode}")
        if mode == "on":
            self.plugin.sync_mode_auto = True
        elif mode == "off":
            self.plugin.sync_mode_auto = False
        else:
            rs_log(f"sync mode unknown: {mode}")


class RetSyncActionHandler(UIContextNotification):
    """
    Handles actions initiated by the user from the Binary Ninja UI.

    The Python API currently does not support OnActionExecuted callbacks, which
    could be used to map on user initiated events here.
    """

    def __init__(self, plugin):
        super().__init__()
        UIContext.registerNotification(self)
        self.plugin = plugin

    def on_start_sync(self, ctx=None):
        """Starts the synchronization server"""
        self.plugin.start_broker()

    def on_stop_sync(self, ctx=None):
        """Stops the synchronization server and disconnects the client"""
        self.plugin.stop_broker()

    def OnAfterOpenFile(self, context, file, frame):
        """
        UI event handler called after a file is opened.

        Adds the file to the module manager.
        """
        self.plugin.module_mgr.add(file.getFilename())
        self.plugin.update_view_references(frame)
        return True

    def OnBeforeCloseFile(self, context, file, frame):
        """
        UI event handler called before a file is closed. Removes the file
        from the module manager.
        """
        self.plugin.module_mgr.remove(file.getFilename())
        if self.plugin.current_module == Path(file.getFilename()).name:
            self.plugin.current_module = None
        return True

    def OnViewChange(self, context, frame, type):
        """
        UI event handler called when the active view changes.
        """
        self.plugin.update_view_references(frame)
        return True
