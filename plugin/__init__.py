import binaryninjaui
from binaryninjaui import UIAction, UIActionHandler, Sidebar

if "qt_major_version" in binaryninjaui.__dict__ and binaryninjaui.qt_major_version == 6:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeySequence

from .plugin import SyncPlugin
from .rswidget import SyncSidebarWidgetType
from .rsconfig import rs_log


def setup(plugin):
    """
    Setup defines and registers actions/shortcuts for the plugin.
    """

    key_sequences = {
        "SyncEnable": QKeySequence(Qt.ALT | Qt.Key_S),
        "SyncDisable": QKeySequence(Qt.ALT | Qt.SHIFT | Qt.Key_S),
    }

    plugin.shortcut_map = {
        name: seq.toString(QKeySequence.NativeText)
        for name, seq in key_sequences.items()
    }

    UIAction.registerAction("SyncEnable", key_sequences["SyncEnable"])
    UIActionHandler.globalActions().bindAction(
        "SyncEnable", UIAction(plugin.action_handler.on_start_sync)
    )

    UIAction.registerAction("SyncDisable", key_sequences["SyncDisable"])
    UIActionHandler.globalActions().bindAction(
        "SyncDisable", UIAction(plugin.action_handler.on_stop_sync)
    )

    rs_log("Core actions and shortcuts registered")


run = SyncPlugin()
Sidebar.addSidebarWidgetType(SyncSidebarWidgetType())
setup(run)
rs_log("ret-sync plugin loaded")
