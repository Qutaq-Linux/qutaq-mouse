#!/usr/bin/env python3

import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from pathlib import Path

from PyQt6.QtCore import (
    QLibraryInfo,
    QLocale,
    Qt,
    QTranslator,
)

from PyQt6.QtGui import QIcon

from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QStyle,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)


# ============================================================
# Configuration
# ============================================================

CONFIG_HOME = Path(
    os.environ.get("XDG_CONFIG_HOME")
    or Path.home() / ".config"
)

LABWC_RC_PATH = (
    CONFIG_HOME / "labwc" / "rc.xml"
)

BACKUP_PATH = (
    LABWC_RC_PATH.with_name("rc.xml.bak")
)

MOUSE_DEFAULTS = {
    "pointerSpeed": "0.0",
    "accelProfile": "adaptive",
    "leftHanded": "no",
    "naturalScroll": "no",
    "middleEmulation": "no",
    "scrollFactor": "1.0",
}

TOUCHPAD_DEFAULTS = {
    "pointerSpeed": "0.0",
    "accelProfile": "adaptive",
    "naturalScroll": "no",
    "tap": "yes",
    "tapAndDrag": "yes",
    "dragLock": "no",
    "disableWhileTyping": "yes",
    "scrollMethod": "twofinger",
    "clickMethod": "buttonAreas",
    "sendEventsMode": "yes",
    "scrollFactor": "1.0",
}


# ============================================================
# Translations
# ============================================================

def install_translations(app):
    locale = QLocale.system()
    translators = []

    qt_translator = QTranslator(app)

    qt_path = QLibraryInfo.path(
        QLibraryInfo.LibraryPath.TranslationsPath
    )

    if qt_translator.load(
        locale,
        "qtbase",
        "_",
        qt_path
    ):
        app.installTranslator(qt_translator)
        translators.append(qt_translator)

    translator = QTranslator(app)

    directories = [
        Path(__file__).resolve().parent
        / "translations",

        Path(sys.prefix)
        / "share/qutaq-mouse/translations",

        Path(
            "/usr/local/share/qutaq-mouse/translations"
        ),

        Path(
            "/usr/share/qutaq-mouse/translations"
        ),
    ]

    for directory in directories:
        if translator.load(
            locale,
            "mouse",
            "_",
            str(directory)
        ):
            app.installTranslator(translator)
            translators.append(translator)
            break

    return translators


# ============================================================
# Application icon
# ============================================================

def get_mouse_icon(app):
    for name in (
        "preferences-desktop-mouse",
        "input-mouse",
        "mouse",
    ):
        icon = QIcon.fromTheme(name)

        if not icon.isNull():
            return icon

    return app.style().standardIcon(
        QStyle.StandardPixmap.SP_ComputerIcon
    )


# ============================================================
# XML backend
# ============================================================

def find_system_config():
    directories = os.environ.get(
        "XDG_CONFIG_DIRS"
    ) or "/etc/xdg"

    for directory in directories.split(":"):
        if not directory:
            continue

        path = (
            Path(directory)
            / "labwc"
            / "rc.xml"
        )

        if path.is_file():
            return path

    return None


def load_config():
    parser = ET.XMLParser(
        target=ET.TreeBuilder(
            insert_comments=True,
            insert_pis=True
        )
    )

    if LABWC_RC_PATH.exists():
        tree = ET.parse(
            LABWC_RC_PATH,
            parser=parser
        )

    else:
        system_config = find_system_config()

        if system_config is not None:
            tree = ET.parse(
                system_config,
                parser=parser
            )

        else:
            root = ET.Element("labwc_config")
            tree = ET.ElementTree(root)

    if tree.getroot().tag != "labwc_config":
        raise ValueError(
            "Invalid LabWC configuration root"
        )

    return tree


def get_libinput(root, create=False):
    section = root.find("libinput")

    if section is None and create:
        section = ET.SubElement(
            root,
            "libinput"
        )

    return section


def get_device_category(device):
    category = device.get("category")

    if category is None:
        category = device.findtext(
            "category",
            "default"
        )

    return category.strip()


def find_devices(root, category):
    devices = []

    for section in root.findall("libinput"):
        for device in section.findall("device"):
            if get_device_category(device) == category:
                devices.append(device)

    return devices


def get_device(root, category, create=False):
    devices = find_devices(
        root,
        category
    )

    if devices:
        return devices[-1]

    if not create:
        return None

    libinput = get_libinput(
        root,
        create=True
    )

    return ET.SubElement(
        libinput,
        "device",
        {"category": category}
    )


def read_device_value(device, key, default):
    if device is None:
        return default

    value = device.get(
        key,
        default
    )

    for element in device.findall(key):
        if element.text is not None:
            value = element.text.strip()

    return value


def read_profile(root, category, defaults):
    settings = defaults.copy()

    # Read fallback profile values.

    for device in find_devices(
        root,
        "default"
    ):
        for key in settings:
            settings[key] = read_device_value(
                device,
                key,
                settings[key]
            )

    # Read category-specific values.

    for device in find_devices(
        root,
        category
    ):
        for key in settings:
            settings[key] = read_device_value(
                device,
                key,
                settings[key]
            )

    return settings


def set_device_value(device, key, value):
    # Remove duplicate attribute representation.

    device.attrib.pop(
        key,
        None
    )

    elements = device.findall(key)

    if elements:
        element = elements[0]

        for duplicate in elements[1:]:
            device.remove(duplicate)

    else:
        element = ET.SubElement(
            device,
            key
        )

    element.text = str(value)


def write_profile(root, category, settings):
    if not settings:
        return

    device = get_device(
        root,
        category,
        create=True
    )

    for key, value in settings.items():
        set_device_value(
            device,
            key,
            value
        )


def save_config(tree):
    LABWC_RC_PATH.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    target = LABWC_RC_PATH.resolve()

    # Preserve existing file permissions.

    mode = (
        target.stat().st_mode & 0o777
        if target.exists()
        else 0o644
    )

    # Preserve the previous configuration.

    if target.exists():
        shutil.copy2(
            target,
            BACKUP_PATH
        )

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=".rc.xml.",
            delete=False
        ) as temporary:

            temporary_path = Path(
                temporary.name
            )

            ET.indent(
                tree,
                space="  "
            )

            tree.write(
                temporary,
                encoding="utf-8",
                xml_declaration=True
            )

            temporary.write(b"\n")
            temporary.flush()

            os.fsync(
                temporary.fileno()
            )

        temporary_path.chmod(mode)

        # Atomic replacement.

        os.replace(
            temporary_path,
            target
        )

    finally:
        if temporary_path is not None:
            temporary_path.unlink(
                missing_ok=True
            )


def reload_labwc():
    result = subprocess.run(
        ["labwc", "--reconfigure"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False
    )

    if result.returncode != 0:
        raise RuntimeError(
            result.stderr.strip()
            or result.stdout.strip()
            or "Failed to reconfigure LabWC"
        )


# ============================================================
# Utility functions
# ============================================================

def parse_bool(value):
    return str(value).strip().lower() in (
        "yes",
        "true",
        "on",
        "1",
    )


def bool_string(value):
    return "yes" if value else "no"


def parse_float(value, default):
    try:
        number = float(value)

        if number != number:
            return default

        if number in (
            float("inf"),
            float("-inf")
        ):
            return default

        return number

    except (ValueError, TypeError):
        return default


def set_combo_value(combo, value):
    index = combo.findData(value)

    if index < 0:
        # Preserve values unsupported by this UI.

        combo.addItem(
            str(value),
            value
        )

        index = combo.count() - 1

    combo.setCurrentIndex(index)


# ============================================================
# Slider with numeric value
# ============================================================

class ValueSlider(QWidget):
    def __init__(
        self,
        minimum,
        maximum,
        default,
        multiplier=10,
        suffix="",
        parent=None
    ):
        super().__init__(parent)

        self.multiplier = multiplier
        self.suffix = suffix

        layout = QHBoxLayout(self)

        layout.setContentsMargins(
            0, 0, 0, 0
        )

        layout.setSpacing(12)

        self.slider = QSlider(
            Qt.Orientation.Horizontal
        )

        self.slider.setRange(
            round(minimum * multiplier),
            round(maximum * multiplier)
        )

        self.slider.setSingleStep(1)

        self.slider.setTickPosition(
            QSlider.TickPosition.TicksBelow
        )

        self.slider.setTickInterval(5)

        self.value_label = QLabel()

        self.value_label.setMinimumWidth(55)

        self.value_label.setAlignment(
            Qt.AlignmentFlag.AlignRight
            | Qt.AlignmentFlag.AlignVCenter
        )

        layout.addWidget(
            self.slider,
            1
        )

        layout.addWidget(
            self.value_label
        )

        self.slider.valueChanged.connect(
            self.update_label
        )

        self.setValue(default)

    def value(self):
        return (
            self.slider.value()
            / self.multiplier
        )

    def setValue(self, value):
        self.slider.setValue(
            round(value * self.multiplier)
        )

        self.update_label()

    def update_label(self, *args):
        value = self.value()

        self.value_label.setText(
            f"{value:.1f}{self.suffix}"
        )


# ============================================================
# Main window
# ============================================================

class MouseSettingsWindow(QWidget):
    def __init__(self):
        super().__init__()

        self.loaded = False

        self.initial_mouse = {}
        self.initial_touchpad = {}

        self.init_ui()
        self.load_settings()

    def init_ui(self):
        self.setWindowTitle(
            self.tr("Mouse Settings")
        )

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )

        self.setWindowFlag(
            Qt.WindowType.WindowMinimizeButtonHint,
            False
        )

        self.setWindowFlag(
            Qt.WindowType.WindowMaximizeButtonHint,
            False
        )

        self.setMinimumWidth(460)

        main_layout = QVBoxLayout(self)

        main_layout.setContentsMargins(
            18, 18, 18, 16
        )

        main_layout.setSpacing(16)

        self.tabs = QTabWidget()

        self.tabs.addTab(
            self.create_mouse_tab(),
            self.tr("Mouse")
        )

        self.tabs.addTab(
            self.create_touchpad_tab(),
            self.tr("Touchpad")
        )

        main_layout.addWidget(
            self.tabs
        )

        # Bottom buttons.

        buttons_layout = QHBoxLayout()

        self.defaults_button = QPushButton(
            self.tr("Defaults")
        )

        self.defaults_button.setIcon(
            QIcon.fromTheme("edit-undo")
        )

        self.defaults_button.clicked.connect(
            self.restore_defaults
        )

        buttons_layout.addWidget(
            self.defaults_button
        )

        buttons_layout.addStretch()

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Apply
            | QDialogButtonBox.StandardButton.Cancel
        )

        self.apply_button = self.button_box.button(
            QDialogButtonBox.StandardButton.Apply
        )

        self.cancel_button = self.button_box.button(
            QDialogButtonBox.StandardButton.Cancel
        )

        self.apply_button.setText(
            self.tr("Apply")
        )

        self.cancel_button.setText(
            self.tr("Cancel")
        )

        self.apply_button.clicked.connect(
            self.apply_settings
        )

        self.button_box.rejected.connect(
            self.close
        )

        buttons_layout.addWidget(
            self.button_box
        )

        main_layout.addLayout(
            buttons_layout
        )

    # --------------------------------------------------------
    # Helpers
    # --------------------------------------------------------

    def create_icon_label(self, names):
        label = QLabel()

        label.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        for name in names:
            icon = QIcon.fromTheme(name)

            if not icon.isNull():
                label.setPixmap(
                    icon.pixmap(64, 64)
                )
                break

        return label

    def create_acceleration_combo(self):
        combo = QComboBox()

        combo.addItem(
            self.tr("Adaptive"),
            "adaptive"
        )

        combo.addItem(
            self.tr("Flat"),
            "flat"
        )

        return combo

    # --------------------------------------------------------
    # Mouse tab
    # --------------------------------------------------------

    def create_mouse_tab(self):
        widget = QWidget()

        layout = QVBoxLayout(widget)

        layout.setContentsMargins(
            12, 12, 12, 12
        )

        layout.setSpacing(14)

        layout.addWidget(
            self.create_icon_label((
                "input-mouse",
                "preferences-desktop-mouse"
            ))
        )

        # Buttons.

        buttons_group = QGroupBox(
            self.tr("Buttons")
        )

        buttons_form = QFormLayout(
            buttons_group
        )

        self.primary_button = QComboBox()

        self.primary_button.addItem(
            self.tr("Left"),
            "no"
        )

        self.primary_button.addItem(
            self.tr("Right"),
            "yes"
        )

        buttons_form.addRow(
            self.tr("Primary button:"),
            self.primary_button
        )

        self.middle_emulation = QCheckBox(
            self.tr("Middle button emulation")
        )

        buttons_form.addRow(
            self.middle_emulation
        )

        layout.addWidget(
            buttons_group
        )

        # Pointer.

        pointer_group = QGroupBox(
            self.tr("Pointer")
        )

        pointer_form = QFormLayout(
            pointer_group
        )

        self.mouse_speed = ValueSlider(
            -1.0,
            1.0,
            0.0
        )

        pointer_form.addRow(
            self.tr("Pointer speed:"),
            self.mouse_speed
        )

        self.mouse_acceleration = (
            self.create_acceleration_combo()
        )

        pointer_form.addRow(
            self.tr("Acceleration:"),
            self.mouse_acceleration
        )

        layout.addWidget(
            pointer_group
        )

        # Scrolling.

        scroll_group = QGroupBox(
            self.tr("Scrolling")
        )

        scroll_form = QFormLayout(
            scroll_group
        )

        self.mouse_natural_scroll = QCheckBox(
            self.tr("Natural scrolling")
        )

        scroll_form.addRow(
            self.mouse_natural_scroll
        )

        self.mouse_scroll_speed = ValueSlider(
            0.1,
            5.0,
            1.0,
            suffix="×"
        )

        scroll_form.addRow(
            self.tr("Scroll speed:"),
            self.mouse_scroll_speed
        )

        layout.addWidget(
            scroll_group
        )

        layout.addStretch()

        return widget

    # --------------------------------------------------------
    # Touchpad tab
    # --------------------------------------------------------

    def create_touchpad_tab(self):
        widget = QWidget()

        layout = QVBoxLayout(widget)

        layout.setContentsMargins(
            12, 12, 12, 12
        )

        layout.setSpacing(14)

        layout.addWidget(
            self.create_icon_label((
                "input-touchpad",
                "preferences-desktop-touchpad",
                "input-mouse",
            ))
        )

        # Enable or disable touchpad.

        device_form = QFormLayout()

        self.touchpad_enabled = QComboBox()

        self.touchpad_enabled.addItem(
            self.tr("Enabled"),
            "yes"
        )

        self.touchpad_enabled.addItem(
            self.tr("Disabled"),
            "no"
        )

        self.touchpad_enabled.addItem(
            self.tr(
                "Disable when a mouse is connected"
            ),
            "disabledOnExternalMouse"
        )

        device_form.addRow(
            self.tr("Touchpad:"),
            self.touchpad_enabled
        )

        layout.addLayout(
            device_form
        )

        # Pointer.

        self.touchpad_pointer_group = QGroupBox(
            self.tr("Pointer")
        )

        pointer_form = QFormLayout(
            self.touchpad_pointer_group
        )

        self.touchpad_speed = ValueSlider(
            -1.0,
            1.0,
            0.0
        )

        pointer_form.addRow(
            self.tr("Pointer speed:"),
            self.touchpad_speed
        )

        self.touchpad_acceleration = (
            self.create_acceleration_combo()
        )

        pointer_form.addRow(
            self.tr("Acceleration:"),
            self.touchpad_acceleration
        )

        layout.addWidget(
            self.touchpad_pointer_group
        )

        # Tapping.

        self.tapping_group = QGroupBox(
            self.tr("Tapping and clicking")
        )

        tapping_form = QFormLayout(
            self.tapping_group
        )

        self.tap_to_click = QCheckBox(
            self.tr("Tap to click")
        )

        tapping_form.addRow(
            self.tap_to_click
        )

        self.tap_and_drag = QCheckBox(
            self.tr("Tap and drag")
        )

        tapping_form.addRow(
            self.tap_and_drag
        )

        self.drag_lock = QComboBox()

        self.drag_lock.addItem(
            self.tr("Disabled"),
            "no"
        )

        self.drag_lock.addItem(
            self.tr("Enabled"),
            "yes"
        )

        self.drag_lock.addItem(
            self.tr("With timeout"),
            "timeout"
        )

        tapping_form.addRow(
            self.tr("Drag lock:"),
            self.drag_lock
        )

        self.disable_while_typing = QCheckBox(
            self.tr("Disable while typing")
        )

        tapping_form.addRow(
            self.disable_while_typing
        )

        self.click_method = QComboBox()

        self.click_method.addItem(
            self.tr("Button areas"),
            "buttonAreas"
        )

        self.click_method.addItem(
            self.tr("Finger count"),
            "clickfinger"
        )

        self.click_method.addItem(
            self.tr("Disabled"),
            "none"
        )

        tapping_form.addRow(
            self.tr("Click method:"),
            self.click_method
        )

        layout.addWidget(
            self.tapping_group
        )

        # Scrolling.

        self.touchpad_scroll_group = QGroupBox(
            self.tr("Scrolling")
        )

        scroll_form = QFormLayout(
            self.touchpad_scroll_group
        )

        self.touchpad_natural_scroll = QCheckBox(
            self.tr("Natural scrolling")
        )

        scroll_form.addRow(
            self.touchpad_natural_scroll
        )

        self.scroll_method = QComboBox()

        self.scroll_method.addItem(
            self.tr("Two fingers"),
            "twofinger"
        )

        self.scroll_method.addItem(
            self.tr("Edge scrolling"),
            "edge"
        )

        self.scroll_method.addItem(
            self.tr("Disabled"),
            "none"
        )

        scroll_form.addRow(
            self.tr("Scroll method:"),
            self.scroll_method
        )

        self.touchpad_scroll_speed = ValueSlider(
            0.1,
            5.0,
            1.0,
            suffix="×"
        )

        scroll_form.addRow(
            self.tr("Scroll speed:"),
            self.touchpad_scroll_speed
        )

        layout.addWidget(
            self.touchpad_scroll_group
        )

        layout.addStretch()

        # Signals.

        self.touchpad_enabled.currentIndexChanged.connect(
            self.update_touchpad_controls
        )

        self.tap_to_click.toggled.connect(
            self.update_touchpad_controls
        )

        self.tap_and_drag.toggled.connect(
            self.update_touchpad_controls
        )

        return widget

    # --------------------------------------------------------
    # Update touchpad controls
    # --------------------------------------------------------

    def update_touchpad_controls(self, *args):
        enabled = (
            self.touchpad_enabled.currentData()
            != "no"
        )

        self.touchpad_pointer_group.setEnabled(
            enabled
        )

        self.tapping_group.setEnabled(
            enabled
        )

        self.touchpad_scroll_group.setEnabled(
            enabled
        )

        tap_enabled = (
            enabled
            and self.tap_to_click.isChecked()
        )

        self.tap_and_drag.setEnabled(
            tap_enabled
        )

        self.drag_lock.setEnabled(
            tap_enabled
            and self.tap_and_drag.isChecked()
        )

    # --------------------------------------------------------
    # Load mouse settings into UI
    # --------------------------------------------------------

    def set_mouse_settings(self, settings):
        self.mouse_speed.setValue(
            parse_float(
                settings["pointerSpeed"],
                0.0
            )
        )

        set_combo_value(
            self.mouse_acceleration,
            settings["accelProfile"]
        )

        set_combo_value(
            self.primary_button,
            bool_string(
                parse_bool(
                    settings["leftHanded"]
                )
            )
        )

        self.mouse_natural_scroll.setChecked(
            parse_bool(
                settings["naturalScroll"]
            )
        )

        self.middle_emulation.setChecked(
            parse_bool(
                settings["middleEmulation"]
            )
        )

        self.mouse_scroll_speed.setValue(
            parse_float(
                settings["scrollFactor"],
                1.0
            )
        )

    # --------------------------------------------------------
    # Load touchpad settings into UI
    # --------------------------------------------------------

    def set_touchpad_settings(self, settings):
        set_combo_value(
            self.touchpad_enabled,
            settings["sendEventsMode"]
        )

        self.touchpad_speed.setValue(
            parse_float(
                settings["pointerSpeed"],
                0.0
            )
        )

        set_combo_value(
            self.touchpad_acceleration,
            settings["accelProfile"]
        )

        self.tap_to_click.setChecked(
            parse_bool(
                settings["tap"]
            )
        )

        self.tap_and_drag.setChecked(
            parse_bool(
                settings["tapAndDrag"]
            )
        )

        drag_lock = settings["dragLock"]

        if drag_lock != "timeout":
            drag_lock = bool_string(
                parse_bool(drag_lock)
            )

        set_combo_value(
            self.drag_lock,
            drag_lock
        )

        self.disable_while_typing.setChecked(
            parse_bool(
                settings["disableWhileTyping"]
            )
        )

        self.touchpad_natural_scroll.setChecked(
            parse_bool(
                settings["naturalScroll"]
            )
        )

        set_combo_value(
            self.scroll_method,
            settings["scrollMethod"]
        )

        set_combo_value(
            self.click_method,
            settings["clickMethod"]
        )

        self.touchpad_scroll_speed.setValue(
            parse_float(
                settings["scrollFactor"],
                1.0
            )
        )

        self.update_touchpad_controls()

    # --------------------------------------------------------
    # Read UI settings
    # --------------------------------------------------------

    def get_mouse_settings(self):
        return {
            "pointerSpeed": (
                f"{self.mouse_speed.value():.1f}"
            ),

            "accelProfile": (
                self.mouse_acceleration.currentData()
            ),

            "leftHanded": (
                self.primary_button.currentData()
            ),

            "naturalScroll": bool_string(
                self.mouse_natural_scroll.isChecked()
            ),

            "middleEmulation": bool_string(
                self.middle_emulation.isChecked()
            ),

            "scrollFactor": (
                f"{self.mouse_scroll_speed.value():.1f}"
            ),
        }

    def get_touchpad_settings(self):
        return {
            "pointerSpeed": (
                f"{self.touchpad_speed.value():.1f}"
            ),

            "accelProfile": (
                self.touchpad_acceleration.currentData()
            ),

            "naturalScroll": bool_string(
                self.touchpad_natural_scroll.isChecked()
            ),

            "tap": bool_string(
                self.tap_to_click.isChecked()
            ),

            "tapAndDrag": bool_string(
                self.tap_and_drag.isChecked()
            ),

            "dragLock": (
                self.drag_lock.currentData()
            ),

            "disableWhileTyping": bool_string(
                self.disable_while_typing.isChecked()
            ),

            "scrollMethod": (
                self.scroll_method.currentData()
            ),

            "clickMethod": (
                self.click_method.currentData()
            ),

            "sendEventsMode": (
                self.touchpad_enabled.currentData()
            ),

            "scrollFactor": (
                f"{self.touchpad_scroll_speed.value():.1f}"
            ),
        }

    # --------------------------------------------------------
    # Load configuration
    # --------------------------------------------------------

    def load_settings(self):
        try:
            tree = load_config()

            root = tree.getroot()

            mouse_settings = read_profile(
                root,
                "non-touch",
                MOUSE_DEFAULTS
            )

            touchpad_settings = read_profile(
                root,
                "touchpad",
                TOUCHPAD_DEFAULTS
            )

            self.set_mouse_settings(
                mouse_settings
            )

            self.set_touchpad_settings(
                touchpad_settings
            )

            self.initial_mouse = (
                self.get_mouse_settings()
            )

            self.initial_touchpad = (
                self.get_touchpad_settings()
            )

            self.loaded = True

            self.apply_button.setEnabled(True)

        except Exception as error:
            self.loaded = False

            self.apply_button.setEnabled(False)

            QMessageBox.critical(
                self,
                self.tr("Configuration Error"),
                self.tr(
                    "Failed to read LabWC configuration:"
                    "\n{error}"
                ).format(error=str(error))
            )

    # --------------------------------------------------------
    # Restore defaults
    # --------------------------------------------------------

    def restore_defaults(self):
        # Restore only the selected tab.

        if self.tabs.currentIndex() == 0:
            self.set_mouse_settings(
                MOUSE_DEFAULTS
            )

        else:
            self.set_touchpad_settings(
                TOUCHPAD_DEFAULTS
            )

    # --------------------------------------------------------
    # Apply settings
    # --------------------------------------------------------

    def apply_settings(self):
        if not self.loaded:
            return

        mouse_settings = (
            self.get_mouse_settings()
        )

        touchpad_settings = (
            self.get_touchpad_settings()
        )

        # Save only modified values.

        mouse_changes = {
            key: value
            for key, value in mouse_settings.items()
            if value != self.initial_mouse.get(key)
        }

        touchpad_changes = {
            key: value
            for key, value in touchpad_settings.items()
            if value != self.initial_touchpad.get(key)
        }

        if not mouse_changes and not touchpad_changes:
            return

        # Warn before disabling the touchpad.

        if touchpad_changes.get(
            "sendEventsMode"
        ) == "no":

            answer = QMessageBox.warning(
                self,
                self.tr("Disable Touchpad"),
                self.tr(
                    "Make sure an external mouse is connected "
                    "before disabling the touchpad.\n\n"
                    "Do you want to continue?"
                ),

                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,

                QMessageBox.StandardButton.No
            )

            if answer != QMessageBox.StandardButton.Yes:
                return

        try:
            # Reload the latest XML to avoid overwriting
            # settings changed by other Qutaq utilities.

            tree = load_config()

            root = tree.getroot()

            write_profile(
                root,
                "non-touch",
                mouse_changes
            )

            write_profile(
                root,
                "touchpad",
                touchpad_changes
            )

            save_config(tree)

        except Exception as error:
            QMessageBox.critical(
                self,
                self.tr("Configuration Error"),
                self.tr(
                    "Failed to save mouse settings:"
                    "\n{error}"
                ).format(error=str(error))
            )

            return

        try:
            reload_labwc()

        except Exception as error:
            QMessageBox.warning(
                self,
                self.tr("Configuration Error"),
                self.tr(
                    "Settings were saved, but LabWC "
                    "could not be reconfigured:"
                    "\n{error}"
                ).format(error=str(error))
            )

            self.load_settings()
            return

        self.load_settings()


# ============================================================
# Main
# ============================================================

def main():
    app = QApplication(sys.argv)

    app.setApplicationName(
        "Qutaq Mouse"
    )

    app.setApplicationVersion(
        "0.1.0"
    )

    app.setDesktopFileName(
        "qutaq-mouse"
    )

    translators = install_translations(app)

    icon = get_mouse_icon(app)

    app.setWindowIcon(icon)

    window = MouseSettingsWindow()

    window.setWindowIcon(icon)

    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())