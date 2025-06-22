from pathlib import Path
import logging
from queue import Queue

from binaryninjaui import UIContext
import binaryninja.debugger as dbg

from .broker import Broker
from .module import ModuleManager
from . import rsconfig
from .rsconfig import SyncStatus, rs_log
from .handlers import DbgRequestHandler, RetSyncActionHandler


class SyncPlugin:
    """
    SyncPlugin represents a running instance of this plugin.

    It is responsible for managing state, handling UI events, and broker instantiation.
    """

    def __init__(self):
        """
        Initializes the SyncPlugin instance, setting up default state.
        """
        self._main_thread_queue = Queue()
        self.active_widget = None
        self.base_remote = None
        self.binary_view = None
        self.broker = None
        self.current_module = None
        self.dbg_dialect = None
        self.dbg_request_handler = DbgRequestHandler(self)
        self.debugger = None
        self.module_mgr = ModuleManager()
        self.sync_enabled = True
        self.sync_mode_auto = True
        self.view_frame = None

        self.action_handler = RetSyncActionHandler(self)

    def start_broker(self, dialect=None):
        """
        Starts the broker thread to accept debugger connections.
        """
        if self.broker:
            rsconfig.rs_log("Broker thread already running")
            return

        self.broker = Broker(self)
        self.broker.start()
        self.sync_enabled = True
        self.update_active_widget(SyncStatus.ENABLED)

    def set_connected(self, dialect, module_name):
        """
        Called by a handler when a debugger successfully connects.

        Args:
            dialect: The type of debugger that connected (e.g., "windbg").
            module_name: The name of the main module the debugger is attached to.
        """
        self.current_module = module_name
        if dialect in rsconfig.DBG_DIALECTS:
            self.dbg_dialect = rsconfig.DBG_DIALECTS[dialect]
            rs_log(f"Debugger dialect set to '{dialect}'.")
        else:
            rs_log(f"Unknown debugger dialect: {dialect}")
            self.dbg_dialect = None
        self.update_active_widget(
            SyncStatus.RUNNING, dialect=dialect, module_name=module_name
        )

    def stop_broker(self):
        """Stops the broker thread and resets all plugin state."""
        if self.broker:
            self.broker.stop()
            self.broker = None

        self.sync_enabled = False
        self.module_mgr.reset_bases()
        self.base_remote = None
        self.dbg_dialect = None

        rs_log("ret-sync server stopped.")
        self.update_active_widget(SyncStatus.IDLE)

    def reset_connection_state(self):
        """
        Called by the broker when a client unexpectedly disconnects.
        Stops the broker and refreshes UI to accept new connections.
        """
        rs_log(f"Connection with {self.dbg_dialect or 'debugger'} lost.")

        self.base_remote = None
        self.dbg_dialect = None
        self.stop_broker()

        self.update_active_widget(SyncStatus.IDLE)

    def process_ui_queue(self):
        """
        Executes all pending functions in the UI update queue.
        This is called periodically by the sidebar widget.
        """
        while not self._main_thread_queue.empty():
            func = self._main_thread_queue.get_nowait()
            func()

    def update_active_widget(self, status, dialect=None, module_name=None):
        """
        Queues an update to the sidebar widget's display.

        Args:
            status: The new SyncStatus to display.
            dialect: The debugger dialect name (optional).
            module_name: The current module name (optional).
        """

        def _update():
            if not self.active_widget:
                return

            self.active_widget.set_status(status)

            if status == SyncStatus.RUNNING:
                self.active_widget.set_connected(dialect)
                self.active_widget.set_module(module_name)
            elif status == SyncStatus.ENABLED:
                self.active_widget.reset_client()
            elif status == SyncStatus.IDLE:
                self.active_widget.reset_client()

        self._main_thread_queue.put(_update)

    def register_active_widget(self, widget):
        """
        Stores a reference to the currently visible sidebar widget.

        Args:
            widget: The SyncSidebarWidget instance to register.
        """
        self.active_widget = widget
        rsconfig.rs_log(f"Sidebar widget registered: {widget}", logging.DEBUG)

    def unregister_active_widget(self, widget):
        """
        Clears the reference to the sidebar widget if it's the active one.

        Args:
            widget: The widget instance to unregister.
        """
        if self.active_widget == widget:
            self.active_widget = None
            rsconfig.rs_log(f"Sidebar widget unregistered: {widget}", logging.DEBUG)

    def update_view_references(self, frame):
        """
        Updates internal references to the current view and debugger controller.

        Args:
            frame: The current ViewFrame instance from the UI.
        """
        if frame:
            self.view_frame = frame
            self.binary_view = frame.getCurrentViewInterface().getData()
            if self.binary_view:
                self.debugger = dbg.DebuggerController(self.binary_view)

    def _is_current_module_in_view(self):
        """
        Checks if the module context from the debugger corresponds to an open file.

        This prevents crashes when the debugger steps into a module that is
        not loaded in Binary Ninja.
        """
        if not self.current_module:
            return False

        # Binary Ninja: "Foo.exe.bndb"
        # Debugger: "Foo.exe"
        current_module_lower = self.current_module.lower()
        for module_path in self.module_mgr.modules:
            if Path(module_path).name.lower().startswith(current_module_lower):
                return True

        return False

    def rebase(self, base, offset):
        """
        Rebases an address from the debugger's perspective to the equivalent
        address in the Binary Ninja view. Also updates the remote base if a new
        one is provided.

        Args:
            base: The base address of the module in the debugger.
            offset: The offset within the module in the debugger.

        Returns:
            The calculated address in the Binary Ninja view, or None.
        """
        if not self.binary_view or base is None or offset is None:
            return None

        # Only perform rebasing if we are inside a module loaded by Binary Ninja
        if not self._is_current_module_in_view():
            rs_log(
                f"Current module '{self.current_module}' not in view, ignoring loc.",
                logging.DEBUG,
            )
            return None

        # If we are in a loaded module but don't have its remote base yet, set it
        if self.base_remote is None:
            self.set_remote_base(base)

        # If the incoming base doesn't match what we've stored for the
        # current module, don't rebase
        if self.base_remote == base:
            return offset - self.base_remote + self.binary_view.start
        else:
            # Ignore loc request when there is a mismatch base address.
            # Can happen if loc is sent for a different module before rebase.
            rs_log(
                f"Received loc with mismatched base (got {hex(base)}, expected {hex(self.base_remote)} for {self.current_module}), ignoring.",
                logging.DEBUG,
            )
            return None

    def set_remote_base(self, rbase):
        """
        Sets the base address for the current module, from the debugger's
        perspective.

        Args:
            rbase: The base address to store.
        """
        rs_log(
            f"Remote base set for {self.current_module} to: {hex(rbase)}", logging.DEBUG
        )
        self.base_remote = rbase
        if self.current_module:
            self.module_mgr.set_base(self.current_module, rbase)

    def set_module(self, module_name):
        """
        Sets the currently synchronized module.

        Args:
            module_name: The name of the module to synchronize.
        """
        if self.current_module != module_name:
            self.current_module = module_name

            # When switching modules, update the plugin UI to the remote base
            self.base_remote = self.module_mgr.get_base(module_name)
            rs_log(
                f"Current module set to '{module_name}'. Remote base is now {hex(self.base_remote) if self.base_remote else 'None'}",
                logging.DEBUG,
            )
            if self.active_widget:
                self._main_thread_queue.put(
                    lambda: self.active_widget.set_module(self.current_module)
                )

                from binaryninjaui import ThemeColor

                if self._is_current_module_in_view():
                    color = ThemeColor.AddressColor
                else:
                    color = ThemeColor.NotPresentColor

                self._main_thread_queue.put(
                    lambda: self.active_widget.client_module_row.set_color(color)
                )
                self._main_thread_queue.put(
                    lambda: self.active_widget.offset_row.set_color(color)
                )

    def goto(self, base, offset):
        """
        Navigates the Binary Ninja view to the specified address.

        Args:
            base: The base address of the module in the debugger.
            offset: The offset within the module in the debugger.
        """
        rebased_addr = self.rebase(base, offset)
        rs_log(
            f"goto: rebased address is {hex(rebased_addr) if rebased_addr is not None else 'None'}",
            logging.DEBUG,
        )

        if not rebased_addr:
            # We are in the module loaded by Binary Ninja, navigate and update UI.
            rs_log(f"Navigating to {hex(rebased_addr)}...", logging.DEBUG)
            self._main_thread_queue.put(
                lambda: self.view_frame.navigate(
                    self.view_frame.getCurrentView(), rebased_addr
                )
            )
            if self.active_widget:
                self._main_thread_queue.put(
                    lambda: self.active_widget.set_offset(rebased_addr)
                )
        else:
            # We are in an external module not loaded by Binary Ninja, so only update the offset in the UI.
            if self.active_widget:
                # The address to display is the absolute one from the debugger.
                self._main_thread_queue.put(
                    lambda: self.active_widget.set_offset(offset)
                )

    def get_cursor(self):
        """
        Gets the current cursor address in the active Binary Ninja view.
        """
        if self.view_frame:
            return self.view_frame.getCurrentOffset()
        return None

    def add_cmt(self, base, offset, cmt):
        """
        Adds a comment at the specified address. This is typically called in
        response to a 'cmt' command from the debugger client.

        Args:
            base: The base address of the module in the debugger.
            offset: The offset within the module in the debugger.
            cmt: The comment string to add.
        """
        addr = self.rebase(base, offset)
        rs_log(
            f"add_cmt: rebased address is {hex(addr) if addr is not None else 'None'}",
            logging.DEBUG,
        )
        if addr and self.binary_view:
            rs_log(f"Adding comment '{cmt}' at {hex(addr)}", logging.DEBUG)
            self.binary_view.set_comment_at(addr, cmt)

    def reset_cmt(self, base, offset):
        """
        Resets a comment at the specified address.

        Args:
            base: The base address of the module in the debugger.
            offset: The offset within the module in the debugger.
        """
        addr = self.rebase(base, offset)
        rs_log(
            f"reset_cmt: rebased address is {hex(addr) if addr is not None else 'None'}",
            logging.DEBUG,
        )
        if addr and self.binary_view:
            rs_log(f"Resetting comment at {hex(addr)}", logging.DEBUG)
            self.binary_view.set_comment_at(addr, "")

    def send_cmd(self, cmd, args, oneshot=False):
        """
        Sends a command string to the debugger client.

        Args:
            cmd: The command to send.
            args: The arguments to the command.
            oneshot: Whether to send the command as a one-shot command.
        """
        if not self.dbg_dialect:
            rs_log(f"Cannot send command '{cmd}': debugger dialect not set.")
            return

        if cmd not in self.dbg_dialect:
            rs_log(f"'{cmd}': unknown command in dialect.")
            return

        cmdline = self.dbg_dialect[cmd]
        if args is not None and str(args):
            if not cmdline.endswith(" "):
                cmdline += " "
            cmdline += str(args)

        if oneshot and ("oneshot_post" in self.dbg_dialect):
            cmdline += self.dbg_dialect["oneshot_post"]

        if self.broker:
            try:
                self.broker.send(rsconfig.rs_encode(cmdline + "\n"))
                rs_log(f"Sent command: {cmdline}")
            except Exception as e:
                rs_log(f"Error sending command '{cmdline}': {e}")
