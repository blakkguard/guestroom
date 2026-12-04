"""Qt desktop interface for Guestroom."""

from collections import deque
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from .backend import Backend, GIB, command
from .catalog import catalog
from .qt import QtCore as C, QtGui as G, QtWidgets as W
from .theme import Appearance


ROLE = C.Qt.ItemDataRole.UserRole
BUTTONS = W.QDialogButtonBox.StandardButton


def downloads_directory():
    path = C.QStandardPaths.writableLocation(C.QStandardPaths.StandardLocation.DownloadLocation)
    return Path(path) if path else Path.home() / "Downloads"


class JobSignals(C.QObject):
    complete = C.pyqtSignal(object, str)
    progress = C.pyqtSignal(str, object, object)


class Job(C.QRunnable):
    def __init__(self, operation, reports_progress=False):
        super().__init__()
        self.operation = operation
        self.signals = JobSignals()
        self.reports_progress = reports_progress

    def run(self):
        try:
            with Backend() as backend:
                if self.reports_progress:
                    result = self.operation(backend, self.signals.progress.emit)
                else:
                    result = self.operation(backend)
        except Exception as error:
            self.signals.complete.emit(None, str(error) or type(error).__name__)
        else:
            self.signals.complete.emit(result, "")


def spin(minimum, maximum, value, suffix=""):
    widget = W.QSpinBox()
    widget.setRange(minimum, maximum)
    widget.setValue(value)
    widget.setSuffix(suffix)
    return widget


def button(text, callback, primary=False):
    widget = W.QPushButton(text)
    widget.setProperty("primary", primary)
    widget.clicked.connect(callback)
    return widget


def accepted(dialog, layout, callback, label):
    buttons = W.QDialogButtonBox(BUTTONS.Ok | BUTTONS.Cancel)
    buttons.button(BUTTONS.Ok).setText(label)
    buttons.button(BUTTONS.Ok).setProperty("primary", True)
    buttons.accepted.connect(callback)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)


class CreateDialog(W.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("New virtual machine")
        self.setMinimumWidth(550)
        layout = W.QVBoxLayout(self)
        form = W.QFormLayout()
        layout.addLayout(form)
        self.mode = W.QComboBox()
        for label, mode in (("Local installer ISO", "iso"), ("Import a disk image", "image"),
                            ("Download from a URL", "download"), ("Choose an operating system", "catalog")):
            self.mode.addItem(label, mode)
        self.source = W.QLineEdit()
        self.browse = button("Browse…", self.choose_file)
        self.source_row = W.QWidget()
        row = W.QHBoxLayout(self.source_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.source)
        row.addWidget(self.browse)
        self.system = W.QComboBox()
        self.system.setSizeAdjustPolicy(W.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.system.setMinimumContentsLength(30)
        self.name = W.QLineEdit()
        self.name.setPlaceholderText("For example, Fedora Workstation")
        self.os_id = W.QLineEdit()
        self.os_id.setPlaceholderText("Automatic detection")
        self.unattended = W.QCheckBox("Use unattended installation when supported")
        self.username = W.QLineEdit()
        self.password = W.QLineEdit()
        self.password.setEchoMode(W.QLineEdit.EchoMode.Password)
        self.cpu = spin(1, 1024, 2)
        self.memory = spin(128, 4 * 1024 * 1024, 2048, " MiB")
        self.storage = spin(1, 65536, 20, " GiB")
        self.iso_retention = W.QComboBox()
        self.iso_retention.addItem("Keep in Downloads → Guestroom", "keep")
        self.iso_retention.addItem("Delete when I eject after installation", "delete")
        self.iso_retention.setToolTip(
            "When the installer asks you to remove the disc, use Eject installation media in Guestroom.")
        for label, field in (("Source", self.mode), ("Installer or disk", self.source_row),
                             ("Operating system", self.system), ("Machine name", self.name),
                             ("OS identifier", self.os_id), ("Virtual CPUs", self.cpu),
                             ("Memory", self.memory), ("Maximum disk", self.storage),
                             ("Downloaded ISO", self.iso_retention),
                             ("Installation", self.unattended), ("Guest username", self.username),
                             ("Guest password", self.password)):
            form.addRow(label, field)
        self.form = form
        self.mode.currentIndexChanged.connect(self.update_mode)
        self.unattended.toggled.connect(self.update_mode)
        self.system.currentIndexChanged.connect(self.select_system)
        self.source.editingFinished.connect(self.suggest_name)
        accepted(self, layout, self.validate, "Create machine")
        self.update_mode()

    def update_mode(self):
        mode = self.mode.currentData()
        self.form.setRowVisible(self.source_row, mode != "catalog")
        self.form.setRowVisible(self.system, mode == "catalog")
        self.form.setRowVisible(self.storage, mode != "image")
        self.form.setRowVisible(self.iso_retention, mode in ("catalog", "download"))
        self.form.setRowVisible(self.unattended, mode != "image")
        self.form.setRowVisible(self.username, mode != "image" and self.unattended.isChecked())
        self.form.setRowVisible(self.password, mode != "image" and self.unattended.isChecked())
        self.form.setRowVisible(self.os_id, mode != "catalog")
        self.browse.setVisible(mode in ("iso", "image"))
        self.source.setPlaceholderText("https://…" if mode == "download" else "/path/to/file")
        if mode == "catalog" and not self.system.count():
            self.system.addItem("Select an installer", None)
            for entry in catalog():
                self.system.addItem(entry[0], entry)

    def select_system(self):
        entry = self.system.currentData()
        if entry:
            name, _, _, cpus, memory, storage = entry
            machine_name = re.sub(r"[^\w .-]", "", name.replace("/", "-"))
            self.name.setText(machine_name.strip())
            self.cpu.setValue(cpus)
            self.memory.setValue(memory)
            self.storage.setValue(storage)

    def choose_file(self):
        mode = self.mode.currentData()
        pattern = "ISO images (*.iso);;All files (*)" if mode == "iso" else "All files (*)"
        path, _ = W.QFileDialog.getOpenFileName(self, "Select installation media", "", pattern)
        if path:
            self.source.setText(path)
            self.suggest_name()

    def suggest_name(self):
        source = self.source.text().strip()
        if source and not self.name.text().strip():
            path = urlsplit(source).path if self.mode.currentData() == "download" else source
            self.name.setText(re.sub(r"[^\w .-]", "-", Path(path).stem))

    def validate(self):
        mode = self.mode.currentData()
        source = self.source.text().strip()
        os_id = self.os_id.text().strip()
        name = self.name.text().strip()
        unattended = None
        try:
            if not name or not re.fullmatch(r"[\w .-]+", name):
                raise ValueError("Enter a name using letters, numbers, spaces, dots, dashes or underscores.")
            if mode == "catalog":
                entry = self.system.currentData()
                if not entry:
                    raise ValueError("Choose an operating system from the catalog.")
                _, os_id, source, *_ = entry
                mode = "download"
            if mode == "download":
                url = urlsplit(source)
                if url.scheme != "https" or not url.hostname or url.username or url.password:
                    raise ValueError("Enter an HTTPS link to an installer ISO.")
            else:
                path = Path(source).expanduser()
                if not (path.is_file() or path.is_block_device()):
                    raise ValueError("Choose an existing installer, disk file or removable device.")
                source = str(path.resolve())
            if os_id and not re.fullmatch(r"[\w.-]+", os_id):
                raise ValueError("Enter a libosinfo short ID such as fedora43.")
            if mode != "image" and self.unattended.isChecked():
                username = self.username.text().strip()
                password = self.password.text()
                if not re.fullmatch(r"[a-z_][a-z0-9_-]*", username) or not password.strip():
                    raise ValueError("Enter a lowercase guest username and a password.")
                unattended = username, password
        except ValueError as error:
            W.QMessageBox.warning(self, "Check machine settings", str(error))
            return
        self.values = (name, source, mode, self.cpu.value(), self.memory.value(),
                       self.storage.value(), os_id, unattended)
        self.download_options = {}
        if mode == "download":
            if self.iso_retention.currentData() == "keep":
                self.download_options["keep_iso_in"] = downloads_directory() / "Guestroom"
            else:
                self.download_options["delete_iso_on_eject"] = True
        self.accept()


class Preferences(W.QDialog):
    def __init__(self, window, key, info):
        super().__init__(window)
        self.window = window
        self.key = key
        self.info = info
        self.setWindowTitle(f"{info['name']} · Preferences")
        self.resize(610, 430)
        layout = W.QVBoxLayout(self)
        tabs = W.QTabWidget()
        layout.addWidget(tabs)

        resources = W.QWidget()
        form = W.QFormLayout(resources)
        name = W.QLineEdit(info["name"])
        name.setReadOnly(info["active"])
        cpu = spin(1, 1024, info["cpus"])
        memory = spin(128, 4 * 1024 * 1024, info["memory"], " MiB")
        background = W.QCheckBox("Keep running after the display closes")
        background.setChecked(window.setting(key, "background", False, bool))
        background.toggled.connect(lambda enabled: window.settings.setValue(f"{key}/background", enabled))
        form.addRow("Name", name)
        form.addRow("IP address", W.QLabel(", ".join(info["addresses"]) or "Unavailable"))
        form.addRow("Virtual CPUs", cpu)
        form.addRow("Memory", memory)
        if info["spice_gl"]:
            graphics = W.QLabel("The viewer requires software graphics for this display. "
                                "Switch to software graphics, then shut down and start the machine.")
            graphics.setWordWrap(True)
            form.addRow("Graphics", graphics)
            form.addRow("", button("Switch to software graphics", lambda: self.change(
                "Switching to software graphics", lambda backend: backend.use_software_graphics(key))))
        form.addRow("Background", background)

        def apply_resources():
            values = name.text().strip(), cpu.value(), memory.value()
            if not re.fullmatch(r"[\w .-]+", values[0]):
                W.QMessageBox.warning(self, "Invalid machine name", "Enter a valid machine name.")
                return
            self.change("Saving resources", lambda backend: backend.configure(key, *values))

        form.addRow("", button("Apply resources", apply_resources, True))
        if info["capacity"]:
            disk_gib = (info["capacity"] + GIB - 1) // GIB
            form.addRow("Maximum disk", button(f"{disk_gib} GiB · Expand…", self.resize_disk))
        form.addRow("", button("Troubleshooting log", self.log))
        form.addRow("", button("Edit libvirt XML…", self.edit_xml))
        form.addRow("", button("Export libvirt XML…", self.export_xml))
        tabs.addTab(resources, "Resources")

        devices = W.QWidget()
        form = W.QFormLayout(devices)
        dvd = W.QLabel(info["dvd"] or "No media inserted")
        dvd.setWordWrap(True)
        dvd.setTextFormat(C.Qt.TextFormat.PlainText)
        form.addRow("Optical drive", dvd)
        form.addRow("", button("Insert ISO…", self.insert))
        form.addRow("", button("Use optical device…", self.insert_device))
        eject = button("Eject", lambda: self.change("Ejecting media", lambda backend: backend.media(key, "")))
        eject.setEnabled(bool(info["dvd"]))
        form.addRow("", eject)
        self.share = W.QLabel()
        self.share.setTextFormat(C.Qt.TextFormat.PlainText)
        self.share.setWordWrap(True)
        self.share.setText(window.setting(key, "share") or "No folder shared")
        form.addRow("Shared folder", self.share)
        share_actions = W.QHBoxLayout()
        try:
            public = Path(command("xdg-user-dir", "PUBLICSHARE").strip())
        except (OSError, RuntimeError):
            public = Path.home() / "Public"
        if public.is_absolute() and public.is_dir() and public.resolve() != Path.home().resolve():
            share_actions.addWidget(button("Share Public", lambda: self.set_share(str(public))))
        share_actions.addWidget(button("Choose folder…", self.choose_share))
        share_actions.addWidget(button("Remove share", lambda: self.set_share("")))
        form.addRow("", share_actions)
        form.addRow("", button("Access share in guest…", self.share_in_guest))
        form.addRow("USB redirection", W.QLabel("Use the USB button in the guest display."))
        if info["legacy_usb"]:
            upgrade = button("Switch to USB 3.0", lambda: self.change(
                "Switching to USB 3.0", lambda backend: backend.upgrade_usb(key)))
            upgrade.setEnabled(not info["active"])
            upgrade.setToolTip("Shut down the guest before switching its USB controller.")
            form.addRow("", upgrade)
        if info["active"]:
            agent = "SPICE agent connected" if info["clipboard_agent"] else "SPICE agent disconnected"
            form.addRow("Clipboard sharing", W.QLabel(agent))
        form.addRow("Release mouse", W.QLabel("Press Shift+F12 in the guest display."))
        tabs.addTab(devices, "Devices & Shares")

        snapshots = W.QWidget()
        column = W.QVBoxLayout(snapshots)
        self.snapshots = W.QListWidget()
        column.addWidget(self.snapshots)
        for snapshot_name, _, current in info["snapshots"]:
            display_name = self.snapshot_label(snapshot_name)
            item = W.QListWidgetItem(display_name + ("  ·  Current" if current else ""))
            item.setData(ROLE, snapshot_name)
            self.snapshots.addItem(item)
        if self.snapshots.count():
            self.snapshots.setCurrentRow(0)
        actions = W.QHBoxLayout()
        for label, action in (("Create…", "create"), ("Rename…", "rename"),
                              ("Revert…", "revert"), ("Delete…", "delete")):
            item = button(label, lambda _, a=action: self.snapshot(a), action == "create")
            item.setEnabled(action == "create" or bool(info["snapshots"]))
            actions.addWidget(item)
        column.addLayout(actions)
        tabs.addTab(snapshots, "Snapshots")
        self.tabs = tabs
        close = W.QDialogButtonBox(BUTTONS.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)

    def change(self, label, operation, after=None):
        # Close this editor so a second settings edit cannot race the pending change.
        tab = self.tabs.currentIndex()
        self.accept()
        def done(_):
            if after is not None:
                after()
            self.window.preferences(self.key, tab)

        self.window.submit(label, operation, done, refresh=True)

    def resize_disk(self):
        minimum = self.info["capacity"] // GIB + 1
        size, ok = W.QInputDialog.getInt(self, "Expand virtual disk", "New capacity (GiB)",
                                        minimum, minimum, max(minimum, 65536))
        if ok:
            self.change("Expanding disk", lambda backend: backend.resize(self.key, size * GIB))

    def insert(self):
        downloads = downloads_directory()
        saved = downloads / "Guestroom"
        mounted = Path(self.info["dvd"])
        if self.info["dvd"] and mounted.is_file():
            start = mounted
        else:
            start = saved if saved.is_dir() else downloads
        path, _ = W.QFileDialog.getOpenFileName(
            self, "Select an installer ISO", str(start), "ISO images (*.iso);;All files (*)")
        if path:
            self.change("Inserting media", lambda backend: backend.media(self.key, path))

    def insert_device(self):
        path, ok = W.QInputDialog.getText(self, "Use optical device", "Optical device path",
                                         text=self.info["dvd"] if self.info["dvd"].startswith("/dev/") else "")
        if ok and path.strip():
            if not Path(path.strip()).is_block_device():
                W.QMessageBox.warning(self, "Invalid optical device", "Enter a block device path such as /dev/sr0.")
                return
            self.change("Inserting media", lambda backend: backend.media(self.key, path.strip()))

    def set_share(self, path):
        if path == self.window.setting(self.key, "share"):
            return
        self.window.settings.setValue(f"{self.key}/share", path)
        self.share.setText(path or "No folder shared")
        if self.window.viewers.get(self.key):
            W.QMessageBox.information(self, "Shared folder changed",
                                      "Reopen the guest display to apply this change.")

    def choose_share(self):
        path = W.QFileDialog.getExistingDirectory(self, "Share a folder")
        if path:
            self.set_share(path)

    def share_in_guest(self):
        dialog = W.QDialog(self)
        dialog.setWindowTitle("Access share in guest")
        dialog.setMinimumWidth(460)
        layout = W.QVBoxLayout(dialog)
        if not self.info["share_channel"]:
            status = "This virtual machine has no SPICE folder-sharing channel."
        elif self.info["share_connected"]:
            status = "The guest’s SPICE folder-sharing service is connected."
        elif self.info["active"]:
            status = "The guest’s SPICE folder-sharing service is disconnected."
        else:
            status = "Start the virtual machine and open its display."
        for text in (status, "In the guest’s file manager, press Ctrl+L and enter the address below "
                             "for your file manager."):
            label = W.QLabel(text)
            label.setWordWrap(True)
            layout.addWidget(label)
        addresses = W.QFormLayout()
        for manager, url in (("GNOME Files or Thunar", "dav://127.0.0.1:9843/"),
                             ("Dolphin", "webdav://127.0.0.1:9843/")):
            address = W.QLineEdit(url)
            address.setReadOnly(True)
            copy = button("Copy address", lambda _checked, url=url: W.QApplication.clipboard().setText(url))
            copy.setAccessibleName(f"Copy address for {manager}")
            row = W.QHBoxLayout()
            row.addWidget(address)
            row.addWidget(copy)
            addresses.addRow(manager, row)
        layout.addLayout(addresses)
        setup = W.QLabel("If the guest is missing the sharing service, install spice-webdavd inside it. "
                         "On Debian-based guests, install it with APT and start it for the guest’s init system.")
        setup.setWordWrap(True)
        layout.addWidget(setup)
        commands = W.QLabel("Install: sudo apt install spice-webdavd\n"
                            "systemd: sudo systemctl start spice-webdavd\n"
                            "SysVinit: sudo /usr/sbin/spice-webdavd -p 9843\n"
                            "For SysVinit, leave the terminal open while using the share.")
        commands.setTextInteractionFlags(C.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(commands)
        close = W.QDialogButtonBox(BUTTONS.Close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.exec()

    def snapshot_label(self, name):
        label = next((label for key, label, _ in self.info["snapshots"] if key == name), name)
        return self.window.setting(self.key, f"snapshots/{name}", label)

    def snapshot(self, action):
        item = self.snapshots.currentItem()
        if action != "create" and item is None:
            return
        name = item.data(ROLE) if item is not None else ""
        if action in ("create", "rename"):
            existing = self.snapshot_label(name) if action == "rename" else ""
            label, ok = W.QInputDialog.getText(self, action.title() + " snapshot",
                                              "Snapshot name", text=existing)
            label = label.strip()
            if not ok or not label:
                return
            if action == "rename":
                self.window.settings.setValue(f"{self.key}/snapshots/{name}", label)
                current = next(current for key, _, current in self.info["snapshots"] if key == name)
                item.setText(label + ("  ·  Current" if current else ""))
                return
            name = label
        elif W.QMessageBox.question(self, action.title() + " snapshot",
                                    f"{action.title()} “{self.snapshot_label(name)}”?") != W.QMessageBox.StandardButton.Yes:
            return

        if action == "create" and any(name == self.snapshot_label(key) for key, _, _ in self.info["snapshots"]):
            W.QMessageBox.warning(self, "Duplicate snapshot", "Choose a different snapshot name.")
            return
        self.change(action.title() + " snapshot",
                    lambda backend: backend.snapshot(self.key, action, name),
                    lambda: self.window.settings.remove(f"{self.key}/snapshots/{name}")
                    if action == "delete" else None)

    def log(self):
        self.window.submit("Reading log", lambda backend: backend.log(self.key),
                           lambda value: self.text_dialog("Troubleshooting log", value, True))

    def edit_xml(self):
        value = self.text_dialog("Edit libvirt configuration", self.info["xml"])
        if value is not None and value != self.info["xml"]:
            self.change("Saving configuration", lambda backend: backend.define(self.key, value))

    def export_xml(self):
        path, _ = W.QFileDialog.getSaveFileName(self, "Export configuration", self.info["name"] + ".xml",
                                                "XML files (*.xml)")
        if path:
            try:
                Path(path).write_text(self.info["xml"], encoding="utf-8")
            except OSError as error:
                W.QMessageBox.warning(self, "Export failed", str(error))

    def text_dialog(self, title, value, readonly=False):
        dialog = W.QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(760, 530)
        layout = W.QVBoxLayout(dialog)
        editor = W.QPlainTextEdit(value)
        editor.setReadOnly(readonly)
        editor.setFont(G.QFontDatabase.systemFont(G.QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(editor)
        accepted(dialog, layout, dialog.accept, "Done" if readonly else "Save XML")
        if dialog.exec() == W.QDialog.DialogCode.Accepted:
            return editor.toPlainText()
        return None


class Window(W.QMainWindow):
    def __init__(self, appearance):
        super().__init__()
        self.setWindowTitle("Guestroom")
        self.resize(1030, 690)
        self.setMinimumSize(680, 490)
        self.settings = C.QSettings("Guestroom", "Guestroom")
        self.pool = C.QThreadPool(self)
        self.pending = deque()
        self.active_job = None
        self.viewers = {}
        self.machines = []
        self.connection_error = ""
        self.previews = {}
        self.unavailable_previews = set()
        self.preview_time = 0

        central = W.QWidget()
        self.setCentralWidget(central)
        page = W.QVBoxLayout(central)
        page.setContentsMargins(38, 30, 38, 26)
        page.setSpacing(18)

        top = W.QHBoxLayout()
        brand = W.QLabel("Guestroom")
        brand.setObjectName("brand")
        top.addWidget(brand)
        top.addStretch()
        self.search = W.QLineEdit()
        self.search.setPlaceholderText("Search machines")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(210)
        self.search.textChanged.connect(lambda: self.render())
        top.addWidget(self.search)
        self.view_mode = W.QComboBox()
        self.view_mode.addItems(["Gallery", "List"])
        self.view_mode.setCurrentIndex(self.settings.value("view-mode", 0, type=int))
        self.view_mode.currentIndexChanged.connect(self.switch_view)
        top.addWidget(self.view_mode)
        top.addWidget(button("Refresh", self.refresh))
        top.addWidget(button("+  New machine", self.create, True))
        page.addLayout(top)

        heading_row = W.QHBoxLayout()
        title = W.QLabel("Virtual machines")
        title.setObjectName("title")
        heading_row.addWidget(title)
        heading_row.addStretch()
        self.count = W.QLabel()
        self.count.setObjectName("secondary")
        heading_row.addWidget(self.count)
        theme = W.QComboBox()
        theme.setObjectName("appearance")
        theme_label = W.QLabel("Appearance")
        theme_label.setBuddy(theme)
        theme.setAccessibleName("Appearance")
        for label, mode in (("System", "system"), ("Light", "light"), ("Dark", "dark")):
            theme.addItem(label, mode)
        theme.setCurrentIndex(theme.findData(appearance.mode))
        theme.currentIndexChanged.connect(lambda: appearance.set_mode(theme.currentData()))
        heading_row.addSpacing(12)
        heading_row.addWidget(theme_label)
        heading_row.addWidget(theme)
        page.addLayout(heading_row)

        self.stack = W.QStackedWidget()
        self.list = W.QTreeWidget()
        self.list.setRootIsDecorated(False)
        self.list.setAlternatingRowColors(True)
        self.list.setUniformRowHeights(True)
        self.list.setHeaderLabels(["Machine", "Power state"])
        self.list.header().setSectionResizeMode(0, W.QHeaderView.ResizeMode.Stretch)
        self.list.header().setSectionResizeMode(1, W.QHeaderView.ResizeMode.ResizeToContents)
        self.list.itemActivated.connect(lambda item, _: self.open_console(item.data(0, ROLE)))
        self.list.itemSelectionChanged.connect(self.update_actions)
        self.list.setContextMenuPolicy(C.Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.context_menu)
        self.stack.addWidget(self.list)

        self.gallery = W.QListWidget()
        self.gallery.setViewMode(W.QListView.ViewMode.IconMode)
        self.gallery.setResizeMode(W.QListView.ResizeMode.Adjust)
        self.gallery.setMovement(W.QListView.Movement.Static)
        self.gallery.setGridSize(C.QSize(216, 154))
        self.gallery.setIconSize(C.QSize(182, 102))
        self.gallery.itemActivated.connect(lambda item: self.open_console(item.data(ROLE)))
        self.gallery.itemSelectionChanged.connect(self.update_actions)
        self.gallery.setContextMenuPolicy(C.Qt.ContextMenuPolicy.CustomContextMenu)
        self.gallery.customContextMenuRequested.connect(self.gallery_menu)
        self.stack.addWidget(self.gallery)

        empty = W.QWidget()
        empty.setObjectName("empty")
        column = W.QVBoxLayout(empty)
        column.setContentsMargins(40, 26, 40, 26)
        column.addStretch()
        self.empty_title = W.QLabel()
        self.empty_title.setObjectName("emptyTitle")
        self.empty_title.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.empty_title)
        self.empty_text = W.QLabel()
        self.empty_text.setObjectName("secondary")
        self.empty_text.setTextFormat(C.Qt.TextFormat.PlainText)
        self.empty_text.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
        self.empty_text.setWordWrap(True)
        column.addWidget(self.empty_text)
        self.empty_button = button("Create machine", self.empty_action, True)
        column.addWidget(self.empty_button, alignment=C.Qt.AlignmentFlag.AlignHCenter)
        column.addStretch()
        self.stack.addWidget(empty)
        page.addWidget(self.stack, stretch=1)

        self.creation_progress = W.QWidget()
        progress_layout = W.QVBoxLayout(self.creation_progress)
        progress_layout.setContentsMargins(0, 0, 0, 0)
        self.creation_stage = W.QLabel()
        self.creation_stage.setTextFormat(C.Qt.TextFormat.PlainText)
        progress_layout.addWidget(self.creation_stage)
        self.creation_bar = W.QProgressBar()
        self.creation_bar.setAccessibleName("Virtual machine creation progress")
        self.creation_bar.setTextVisible(False)
        progress_layout.addWidget(self.creation_bar)
        self.creation_progress.hide()
        page.addWidget(self.creation_progress)

        actions = W.QHBoxLayout()
        self.status = W.QLabel()
        self.status.setObjectName("secondary")
        self.status.setTextFormat(C.Qt.TextFormat.PlainText)
        actions.addWidget(self.status, stretch=1)
        self.preferences_button = button("Preferences", lambda: self.preferences(self.selected()))
        actions.addWidget(self.preferences_button)
        self.power_button = W.QPushButton("Actions")
        self.power_button.clicked.connect(self.open_actions)
        actions.addWidget(self.power_button)
        self.open_button = button("Open display", lambda: self.open_console(self.selected()), True)
        self.open_button.setToolTip("Press Shift+F12 in the guest display to release the mouse.")
        actions.addWidget(self.open_button)
        page.addLayout(actions)

        for key, callback in (("Ctrl+N", self.create), ("Ctrl+F", self.search.setFocus),
                              ("Ctrl+R", self.refresh), ("Ctrl+Q", self.close)):
            shortcut = G.QShortcut(G.QKeySequence(key), self)
            shortcut.activated.connect(callback)
        self.timer = C.QTimer(self, interval=3500)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        appearance.changed.connect(self.render)
        self.render()
        self.refresh()

    def setting(self, key, setting, default="", kind=str):
        return self.settings.value(f"{key}/{setting}", default, type=kind)

    def submit(self, label, operation, success=None, *, refresh=False, quiet=False, failure=None,
               reports_progress=False):
        self.pending.append((label, operation, success, refresh, quiet, failure, reports_progress))
        self.next_job()

    def next_job(self):
        if self.active_job is not None or not self.pending:
            return
        label, operation, success, refresh, quiet, failure, reports_progress = self.pending.popleft()
        self.status.setText(label + "…")
        self.active_job = Job(operation, reports_progress)
        if reports_progress:
            self.status.clear()
            self.show_creation_progress("Preparing virtual machine")
            self.active_job.signals.progress.connect(self.show_creation_progress)

        def complete(value, error):
            if reports_progress:
                self.creation_progress.hide()
            if error:
                if failure is not None:
                    failure(error)
                if not quiet:
                    message = W.QMessageBox(W.QMessageBox.Icon.Warning, label, error, parent=self)
                    message.setTextFormat(C.Qt.TextFormat.PlainText)
                    message.exec()
            elif success is not None:
                success(value)
            self.active_job = None
            self.status.clear()
            if refresh:
                self.schedule_refresh()
            self.next_job()
        self.active_job.signals.complete.connect(complete)
        self.pool.start(self.active_job)

    def show_creation_progress(self, stage, received=0, total=None):
        locale = C.QLocale()
        if total:
            percent = min(100, received * 100 // total)
            self.creation_stage.setText(
                f"{stage} · {locale.formattedDataSize(received)} of "
                f"{locale.formattedDataSize(total)} ({percent}%)")
            self.creation_bar.setRange(0, 100)
            self.creation_bar.setValue(percent)
        else:
            detail = f" · {locale.formattedDataSize(received)} received" if received else "…"
            self.creation_stage.setText(stage + detail)
            self.creation_bar.setRange(0, 0)
        self.creation_progress.show()

    def refresh(self):
        if self.active_job is None and not self.pending:
            self.schedule_refresh()

    def schedule_refresh(self):
        def update(machines):
            self.machines = sorted(machines, key=lambda item: (
                -self.setting(item[0], "last-opened", 0, int), item[1].casefold()))
            self.connection_error = ""
            self.render()
            running = {key for key, _, state in machines if state == "Running"}
            self.unavailable_previews.intersection_update(running)
            now = C.QDateTime.currentSecsSinceEpoch()
            if self.view_mode.currentIndex() == 0 and now - self.preview_time >= 25:
                keys = running - self.unavailable_previews
                if keys:
                    self.preview_time = now
                    self.submit("Loading guest previews", lambda backend: backend.previews(keys),
                                self.update_previews, quiet=True)

        def failed(error):
            self.connection_error = error
            self.render()

        self.submit("Refreshing machines", lambda backend: backend.machines(), update,
                    quiet=True, failure=failed)

    def selected(self):
        if self.view_mode.currentIndex() == 0:
            item = self.gallery.currentItem()
            return item.data(ROLE) if item is not None else None
        item = self.list.currentItem()
        return item.data(0, ROLE) if item is not None else None

    def switch_view(self, mode):
        key = None
        if mode == 1 and self.gallery.currentItem():
            key = self.gallery.currentItem().data(ROLE)
        elif mode == 0 and self.list.currentItem():
            key = self.list.currentItem().data(0, ROLE)
        self.settings.setValue("view-mode", mode)
        self.render(selected=key)

    def update_previews(self, previews):
        for key, data in previews.items():
            if data is None:
                self.unavailable_previews.add(key)
                continue
            pixmap = G.QPixmap()
            if pixmap.loadFromData(data):
                self.previews[key] = pixmap.scaled(
                    182, 102, C.Qt.AspectRatioMode.KeepAspectRatio,
                    C.Qt.TransformationMode.SmoothTransformation)
        self.render()

    def render(self, *, selected=None):
        selected = selected or self.selected()
        query = self.search.text().strip().casefold()
        visible = [machine for machine in self.machines if query in machine[1].casefold()]
        self.list.clear()
        self.gallery.clear()
        icon = self.style().standardIcon(W.QStyle.StandardPixmap.SP_ComputerIcon)
        fallback = G.QPixmap(182, 102)
        fallback.fill(self.palette().color(G.QPalette.ColorRole.Highlight))
        painter = G.QPainter(fallback)
        icon.paint(painter, C.QRect(71, 31, 40, 40))
        painter.end()
        for key, name, state in visible:
            item = W.QTreeWidgetItem([name, state])
            item.setIcon(0, icon)
            item.setData(0, ROLE, key)
            item.setSizeHint(0, C.QSize(0, 56))
            self.list.addTopLevelItem(item)
            tile = W.QListWidgetItem(G.QIcon(self.previews.get(key, fallback)), f"{name}\n{state}")
            tile.setData(ROLE, key)
            tile.setToolTip(f"{name} · {state}")
            self.gallery.addItem(tile)
            if key == selected:
                self.list.setCurrentItem(item)
                self.gallery.setCurrentItem(tile)
        if self.list.currentItem() is None and visible:
            self.list.setCurrentItem(self.list.topLevelItem(0))
            self.gallery.setCurrentRow(0)
        self.stack.setCurrentIndex((1 if self.view_mode.currentIndex() == 0 else 0) if visible else 2)
        count = len(visible)
        self.count.setText(f"{count} machine" if count == 1 else f"{count} machines")
        if self.connection_error:
            title, detail, action = "Can’t connect to libvirt", self.connection_error, "Retry connection"
        elif query:
            title, detail, action = "No matching machines", "Try a different name.", "Clear search"
        else:
            title, detail, action = "Your first virtual machine", "Use an installer ISO, download an OS, or import a virtual disk.", "Create machine"
        self.empty_title.setText(title)
        self.empty_text.setText(detail)
        self.empty_button.setText(action)
        self.update_actions()

    def empty_action(self):
        if self.connection_error:
            self.refresh()
        elif self.search.text().strip():
            self.search.clear()
        else:
            self.create()

    def update_actions(self):
        enabled = self.selected() is not None and not self.connection_error
        for widget in (self.open_button, self.preferences_button, self.power_button):
            widget.setEnabled(enabled)

    def create(self):
        dialog = CreateDialog(self)
        if dialog.exec() == W.QDialog.DialogCode.Accepted:
            self.search.clear()
            values = dialog.values
            download_options = dialog.download_options
            self.submit("Creating virtual machine",
                        lambda backend, report: backend.create(*values, progress=report, **download_options),
                        self.open_console, refresh=True, reports_progress=True)

    def preferences(self, key, tab=0):
        if key is None:
            return

        def show(info):
            dialog = Preferences(self, key, info)
            dialog.tabs.setCurrentIndex(tab)
            dialog.exec()

        self.submit("Loading preferences", lambda backend: backend.details(key), show)

    def context_menu(self, point):
        item = self.list.itemAt(point)
        if item is not None:
            self.list.setCurrentItem(item)
            self.menu(item.data(0, ROLE)).exec(self.list.viewport().mapToGlobal(point))

    def gallery_menu(self, point):
        item = self.gallery.itemAt(point)
        if item is not None:
            self.gallery.setCurrentItem(item)
            self.menu(item.data(ROLE)).exec(self.gallery.viewport().mapToGlobal(point))

    def open_actions(self):
        key = self.selected()
        if key is not None:
            self.menu(key).exec(self.power_button.mapToGlobal(self.power_button.rect().bottomLeft()))

    def menu(self, key):
        menu = W.QMenu(self)
        _, name, state = next(machine for machine in self.machines if machine[0] == key)
        live = state in ("Running", "Paused", "Shutting down", "Suspended")
        menu.addAction("Open display in new window", lambda: self.open_console(key, new=True))
        menu.addAction("Preferences", lambda: self.preferences(key))
        menu.addAction("Eject installation media", lambda: self.eject_media(key))
        menu.addSeparator()
        for label, action, enabled in (
                ("Start", "start", not live), ("Shut down", "shutdown", state == "Running"),
                ("Restart", "restart", state == "Running"), ("Pause", "pause", state == "Running"),
                ("Resume", "resume", state == "Paused"), ("Save state", "save", state in ("Running", "Paused")),
                ("Force power off…", "force", live)):
            entry = menu.addAction(label)
            entry.triggered.connect(lambda checked=False, a=action, l=label: self.power(key, a, l))
            entry.setEnabled(enabled)
        keys = menu.addMenu("Send key combination")
        keys.setEnabled(state == "Running")
        for label, value in (("Ctrl+Alt+Delete", "DELETE"), ("Ctrl+Alt+Backspace", "BACKSPACE"),
                             *((f"Ctrl+Alt+F{index}", f"F{index}") for index in range(1, 13))):
            entry = keys.addAction(label)
            entry.triggered.connect(lambda checked=False, v=value: self.submit(
                "Sending keys", lambda backend: backend.keys(key, ["KEY_LEFTCTRL", "KEY_LEFTALT", "KEY_" + v])))
        menu.addSeparator()
        menu.addAction("Clone…", lambda: self.clone(key, name)).setEnabled(not live)
        menu.addAction("Remove…", lambda: self.delete(key, name)).setEnabled(not live)
        return menu

    def eject_media(self, key):
        self.submit("Ejecting installation media", lambda backend: backend.eject_media(key),
                    lambda result: W.QToolTip.showText(
                        self.power_button.mapToGlobal(self.power_button.rect().topLeft()), result),
                    refresh=True)

    def power(self, key, action, label):
        if action == "force" and W.QMessageBox.question(
                self, "Force power off", "Immediately cut power to this machine?") != W.QMessageBox.StandardButton.Yes:
            return
        def show_result(message):
            if message:
                W.QToolTip.showText(self.power_button.mapToGlobal(self.power_button.rect().topLeft()),
                                    message, self.power_button, C.QRect(), 8000)

        self.submit(label.rstrip("…"), lambda backend: backend.power(key, action), show_result, refresh=True)

    def clone(self, key, name):
        value, ok = W.QInputDialog.getText(self, "Clone virtual machine", "Name", text=name + " Copy")
        if ok and value.strip():
            self.submit("Cloning virtual machine", lambda backend: backend.clone(key, value.strip()), refresh=True)

    def delete(self, key, name):
        dialog = W.QMessageBox(W.QMessageBox.Icon.Warning, "Remove virtual machine",
                               f"Remove “{name}” from libvirt?", parent=self)
        dialog.setTextFormat(C.Qt.TextFormat.PlainText)
        dialog.setStandardButtons(W.QMessageBox.StandardButton.Ok | W.QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(W.QMessageBox.StandardButton.Cancel)
        checkbox = W.QCheckBox("Also delete its Guestroom-managed disk files")
        dialog.setCheckBox(checkbox)
        if dialog.exec() == W.QMessageBox.StandardButton.Ok:
            remove_storage = checkbox.isChecked()
            self.submit("Removing virtual machine", lambda backend: backend.delete(key, remove_storage),
                        lambda _: self.settings.remove(key), refresh=True)

    def open_console(self, key, new=False):
        if key is None or (not new and self.viewers.get(key)):
            return
        share = self.setting(key, "share")

        def launch(args):
            self.unavailable_previews.discard(key)
            process = C.QProcess(self)
            process.setProcessChannelMode(C.QProcess.ProcessChannelMode.ForwardedChannels)
            self.viewers.setdefault(key, set()).add(process)

            def finished(save):
                self.viewers[key].discard(process)
                process.deleteLater()
                if not self.viewers[key]:
                    del self.viewers[key]
                    if save and not self.setting(key, "background", False, bool):
                        self.submit("Saving machine state", lambda backend: backend.save_if_running(key),
                                    refresh=True)

            def failed(error):
                if error == C.QProcess.ProcessError.FailedToStart:
                    finished(False)
                    W.QMessageBox.warning(self, "Guest display", "Could not start Guestroom Viewer.")

            process.errorOccurred.connect(failed)
            def exited(code, status):
                normal = status == C.QProcess.ExitStatus.NormalExit
                finished(normal and code == 0)
                if normal and code == 3:
                    self.refresh()

            process.finished.connect(exited)
            process.start(args[0], args[1:])
            self.settings.setValue(f"{key}/last-opened", C.QDateTime.currentMSecsSinceEpoch())

        self.submit("Opening guest display", lambda backend: backend.console(key, share), launch, refresh=True)

    def closeEvent(self, event):
        if self.active_job is not None or self.pending or self.viewers:
            self.status.setText("Close guest displays and let active operations finish before quitting.")
            event.ignore()
            return
        event.accept()


def main():
    W.QApplication.setAttribute(C.Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    app = W.QApplication(["guestroom", *sys.argv[1:]])
    app.setApplicationName("Guestroom")
    app.setApplicationDisplayName("Guestroom")
    app.setDesktopFileName("guestroom")
    app.setStyle("Fusion")
    app.setWindowIcon(G.QIcon(str(Path(__file__).with_name("guestroom.svg"))))
    appearance = Appearance(app)
    window = Window(appearance)
    window.show()
    return app.exec()
