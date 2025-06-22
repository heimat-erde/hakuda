#!/usr/bin/env python3

"""
Copyright (C) 2020, Alexandre Gazet.

This file is part of ret-sync plugin for Binary Ninja.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
from pathlib import Path
import logging
from .rsconfig import rs_log, SyncStatus
from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QVBoxLayout,
    QLabel,
    QWidget,
    QFrame,
    QPushButton
)
from PySide6.QtGui import QImage

from binaryninjaui import (
    SidebarWidget,
    SidebarWidgetType,
    SidebarContextSensitivity,
    ContextMenuManager,
    Menu,
    UIActionHandler,
    ThemeColor,
    getThemeColor,
)


class SyncSidebarWidget(SidebarWidget):
    """
    SyncSidebarWidget is the visual widget for ret-sync, providing status information and controls

    https://api.binary.ninja/cpp/group__sidebar.html#class_sidebar_widget
    """

    def __init__(self, name, frame, data, instance):
        """
        Initializes the sidebar widget.
        Args:
            name (str): The name of the widget.
            frame (ViewFrame): The initial view frame.
            data (BinaryView): The initial binary view data.
            instance (SyncPlugin): The instance of the main plugin class.
        """
        SidebarWidget.__init__(self, name)
        self.frame = frame
        self.data = data
        self._plugin = instance

        self.enable_shortcut = self._plugin.shortcut_map.get("SyncEnable", "N/A")
        self.disable_shortcut = self._plugin.shortcut_map.get("SyncDisable", "N/A")

        # Setup the context menu for the widget
        self.m_contextMenuManager = ContextMenuManager(self)
        self.m_menu = Menu()
        self.m_menu.addAction("SyncEnable", "Synchronization")
        self.m_menu.addAction("SyncDisable", "Synchronization")

        # A QTimer to process the UI queue
        self._update_ui_timer = QTimer()
        self._update_ui_timer.timeout.connect(self._plugin.process_ui_queue)
        self._update_ui_timer.start(100)

        # Create the layout for the widget
        layout = QVBoxLayout()
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        self.setStyleSheet(f"""
            QPushButton {{
                padding: 8px;
            }}
        """)

        # Sync toggle button
        self.toggle_button = QPushButton("Enable Sync")
        self.toggle_button.clicked.connect(self.toggle_sync)
        layout.addWidget(self.toggle_button)

        # Visual separator between sync toggle and runtime status
        separator = QFrame()
        separator.setFrameShape(QFrame.HLine)
        separator.setFrameShadow(QFrame.Sunken)
        layout.addWidget(separator)

        # Display runtime status
        status_grid = QVBoxLayout()
        status_grid.setSpacing(5)

        self.status_row = LabelWidget("Status:", "Idle")
        self.client_dbg_row = LabelWidget("Debugger:", "n/a")
        self.client_module_row = LabelWidget("Module:", "n/a")
        self.datatype_row = LabelWidget("View Type:", "None")
        self.offset_row = LabelWidget("Offset:", hex(0))
        self.offset_row.clicked.connect(self.jump_to_offset)

        status_grid.addWidget(self.status_row)
        status_grid.addWidget(self.client_dbg_row)
        status_grid.addWidget(self.client_module_row)
        status_grid.addWidget(self.datatype_row)
        status_grid.addWidget(self.offset_row)

        layout.addLayout(status_grid)
        layout.addStretch()
        self.setLayout(layout)

        if self._plugin:
            self._plugin.register_active_widget(self)

        # Initialize the widget with default values
        self.set_status(SyncStatus.IDLE)
        self.notifyViewChanged(frame)

    def toggle_sync(self):
        """Toggles the broker on or off"""
        if self._plugin.broker and self._plugin.broker.is_alive():
            self._plugin.action_handler.on_stop_sync()
        else:
            self._plugin.action_handler.on_start_sync()

    def set_status(self, status):
        """
        Updates the main status label and the toggle button text

        Args:
            status (SyncStatus): The new status
        """
        self.status_row.set_value(status)
        if status == SyncStatus.IDLE:
            self.toggle_button.setText(f"Enable Sync ({self.enable_shortcut})")
            self.status_row.reset_color()
        elif status == SyncStatus.ENABLED:
            self.toggle_button.setText(f"Disable Sync ({self.disable_shortcut})")
            self.status_row.set_color(ThemeColor.NotPresentColor)
        elif status == SyncStatus.RUNNING:
            self.toggle_button.setText(f"Disable Sync ({self.disable_shortcut})")
            self.status_row.set_color(ThemeColor.AddressColor)

        self.toggle_button.style().unpolish(self.toggle_button)
        self.toggle_button.style().polish(self.toggle_button)

    def set_connected(self, dialect):
        self.client_dbg_row.set_value(dialect if dialect else "n/a")

    def set_module(self, module):
        """
        Updates the synchronized module label

        Args:
            module (str): The new module
        """
        if module:
            self.client_module_row.set_value(Path(module).name.removesuffix(".bndb"))
        else:
            self.client_module_row.set_value("n/a")

    def set_offset(self, offset):
        """
        Sets the offset field in the widget

        Args:
            offset (int): The new offset
        """
        offset = hex(offset)
        if self._plugin._is_current_module_in_view():
            offset = f'<a href="#">{offset}</a>'

        self.offset_row.set_link_text(offset)

    @Slot()
    def jump_to_offset(self):
        """
        Jump to specific offset after clicking on widget label
        """
        if self.data is None:
            return 0

        # clean html
        address = self.offset_row.get_value().replace(
            '<a href="#">', '').replace('</a>', '')

        try:
            address = int(address, 16)
            self._plugin.goto(self.data.image_base, address)
        except ValueError:
            rs_log(f"Failed to jump to {address}", logging.ERROR)

    def reset_client(self):
        """
        Resets client-related status labels to their default state
        """
        self.client_dbg_row.set_value("n/a")
        self.client_module_row.set_value("n/a")
        self.client_module_row.reset_color()
        self.offset_row.reset_color()

    def notifyViewChanged(self, view_frame):
        """
        Callback from SidebarWidget, called when the user switches to a different view.

        Args:
            view_frame (ViewFrame): The new view frame.

        https://api.binary.ninja/cpp/group__logview.html#abdcf54ceec2092f143f48430819fa0dc
        """
        self.frame = view_frame
        if view_frame is None:
            self.datatype_row.set_value("None")
            self.data = None
            self.offset_row.set_value(hex(0))
        else:
            self.datatype_row.set_value(view_frame.getCurrentView())
            view = view_frame.getCurrentViewInterface()
            self.data = view.getData()

    def notifyContextRemoved(self):
        """Cleanup when the widget is closed"""
        if self._plugin:
            self._plugin.unregister_active_widget(self)
        rs_log("SyncSidebarWidget context removed and unregistered", logging.DEBUG)


class SyncSidebarWidgetType(SidebarWidgetType):
    """
    SideBarWidgetType registers the widget for the ret-sync plugin

    https://api.binary.ninja/cpp/group__sidebar.html#class_sidebar_widget_type
    """

    def __init__(self):
        icon_path = Path(__file__).parent / "icon.png"
        if icon_path.exists():
            icon = QImage(str(icon_path))

        super(SyncSidebarWidgetType, self).__init__(icon, "ret-sync")

    def createWidget(self, frame, data):
        try:
            from . import run as plugin_instance

            widget = SyncSidebarWidget("ret-sync", frame, data, plugin_instance)
            plugin_instance.register_active_widget(widget)
            return widget
        except ImportError:
            rs_log("Failed to import plugin instance in createWidget", logging.ERROR)
            return QWidget()

    def contextSensitivity(self):
        return SidebarContextSensitivity.GlobalSidebarContext


class LabelWidget(QWidget):
    """
    LabelWidget represents a key-value pair in the ret-sync sidebar

    This is used to display runtime information in the sidebar to the user
    """
    clicked = Signal()

    def __init__(self, key_text, value_text):
        """
        Initializes the StatusRow widget

        Args:
            key_text (str): The text for the key label
            value_text (str): The text for the value label
        """
        super().__init__()
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)

        self.key_label = QLabel(key_text)
        self.key_label.setStyleSheet("font-weight: bold;")

        self.value_label = QLabel(value_text)
        self.value_label.setAlignment(Qt.AlignRight)

        self.layout.addWidget(self.key_label)
        self.layout.addStretch()
        self.layout.addWidget(self.value_label)
        self.setLayout(self.layout)

    def set_value(self, text):
        """Sets the text of the value label."""
        self.value_label.setText(str(text))

    def get_value(self):
        """Get the text of the value label."""
        return self.value_label.text()

    def set_link_text(self, text):
        rs_log(text)
        self.setCursor(QCursor(Qt.ForbiddenCursor))
        if text.startswith("<a"):
            self.setCursor(QCursor(Qt.PointingHandCursor))
        self.value_label.setText(f"{text}")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super(LabelWidget, self).mousePressEvent(event)

    def set_color(self, theme_color):
        """
        Sets the text color of the value label using a theme color.

        Args:
            theme_color (ThemeColor): binaryninjaui.ThemeColor enum value
        """
        color = getThemeColor(theme_color)
        self.value_label.setStyleSheet(f"color: {color.name()};")

    def reset_color(self):
        """Resets the text color of the value label."""
        self.value_label.setStyleSheet("")
