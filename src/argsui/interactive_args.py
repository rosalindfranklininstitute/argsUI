# SPDX-FileCopyrightText: 2026 Duncan McDougall <duncan.mcdougall@rfi.ac.uk>
#
# SPDX-License-Identifier: Apache-2.0

import argparse
import copy
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, cast
import logging
import multiprocessing as mp

from icecream import ic

try:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QDoubleValidator, QIntValidator, QValidator
    from PySide6.QtWidgets import (
        QWidget,
        QGridLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QFileDialog,
        QComboBox,
        QCheckBox,
        QHBoxLayout,
        QSizePolicy,
        QListWidget,
        QListWidgetItem,
        QMessageBox,
        QApplication,
    )

    imported_qt = True
except ImportError as err:
    print(err)
    logging.getLogger(__name__).warning(
        "Failed to import PySide6. InteractiveArgs will not work as expected"
    )
    imported_qt = False


from .args import (
    MISSING_TYPE,
    Action,
    ActionList,
    add_arguments,
    arg_field,
    from_dataclass,
    from_field,
)
from .dataclass_construct import build_dataclass_from_dict
from .extra_types import DirPathType, FilePathType

if not imported_qt:

    def parse_interactive_no_qt(
        args_cls,
        prog: str,
        exclude: list[str] = [],  # noqa: ARG003
        args=None,
    ) -> "InteractiveBase":

        # This allows reconstructing the class if it is dynamic
        if isinstance(args_cls, tuple):
            cls = args_cls[0](*args_cls[1:])
        else:
            cls = args_cls

        args = args if args is not None else sys.argv[1:]
        interactive_parser = argparse.ArgumentParser(
            "interactive_parser", add_help=False
        )
        for f in fields(cls):
            if f.name == "interactive":
                action = from_field(f)
                assert action is not None
                action.add_to_parser(interactive_parser)
                break
        else:
            raise ValueError("Expected to find an interactive field on the class.")
        interactive_args, remaining_args = interactive_parser.parse_known_args(args)

        actions = from_dataclass(cls)

        if interactive_args.interactive:
            raise RuntimeError("Did not import QT, cannot use module.")
        parser = argparse.ArgumentParser(prog=prog)
        add_arguments(parser, actions)
        final_args = vars(parser.parse_args(remaining_args))
        final_args["interactive"] = False
        return build_dataclass_from_dict(cls, final_args)

else:

    class Option(ABC):
        def __init__(self, name: str, doc: str, parent: QWidget):
            self.name = name
            self.parent = parent

        @abstractmethod
        def get_parts(self) -> tuple[QWidget, ...]:
            pass

        @abstractmethod
        def value(self) -> Any | None:
            pass

        @abstractmethod
        def set_value(self, value: Any) -> None:
            pass

        @abstractmethod
        def add_to_grid(
            self, grid: QGridLayout, row: int, column: int
        ) -> tuple[int, int]:
            pass

    class FolderOption(Option):
        def __init__(
            self,
            name,
            doc,
            path_type: FilePathType | DirPathType,
            parent: QWidget,
        ):
            super().__init__(name, doc, parent)

            self.path_type = path_type
            self.label = QLabel(f"{self.name}:")
            self.label.setToolTip(doc)

            self.entry = QLineEdit()
            self.entry.setReadOnly(True)
            self.entry.setToolTip(doc)

            self.button = QPushButton("Browse...")
            self.button.setToolTip(doc)

            self.button.clicked.connect(self._browse)
            self.selected = False

        def get_parts(self) -> tuple[QWidget, ...]:
            return self.label, self.entry, self.button

        def value(self) -> Path | None:
            return Path(self.entry.text()) if self.selected else None

        def set_value(self, value) -> None:
            if value is not None:
                self.entry.setText(str(value))
                self.selected = len(str(value)) > 0

        def add_to_grid(
            self, grid: QGridLayout, row: int, column: int
        ) -> tuple[int, int]:
            grid.addWidget(self.label, row, column)
            grid.addWidget(self.entry, row + 1, column, 1, 2)
            grid.addWidget(self.button, row + 1, column + 2, 1, 1)
            return (2, 3)

        def _browse(self) -> None:
            dialog = QFileDialog(self.parent, self.name)
            if isinstance(self.path_type, FilePathType):
                if self.path_type.must_exist:
                    dialog.setFileMode(QFileDialog.ExistingFile)
                else:
                    dialog.setFileMode(QFileDialog.AnyFile)
            else:
                dialog.setFileMode(QFileDialog.Directory)
                dialog.setOptions(QFileDialog.ShowDirsOnly)

            if dialog.exec():
                selected = dialog.selectedFiles()[0]
                self.entry.setText(selected)
                self.selected = True

            self.parent.activateWindow()
            self.parent.raise_()

    class ChoicesOption(Option):
        def __init__(self, name, doc, choices: list, parent: QWidget):
            super().__init__(name, doc, parent)

            self.choices = choices

            self.label = QLabel(f"{self.name}:")
            self.label.setToolTip(doc)

            self.combo_box = QComboBox()
            self.combo_box.addItems([str(c) for c in choices])
            self.combo_box.setCurrentIndex(0)
            self.combo_box.setToolTip(doc)

        def get_parts(self) -> tuple[QWidget, ...]:
            return self.label, self.combo_box

        def value(self) -> Any:
            return self.choices[self.combo_box.currentIndex()]

        def set_value(self, value) -> None:
            if value is not None:
                inx = self.choices.index(value)
                self.combo_box.setCurrentIndex(inx)

        def add_to_grid(
            self, grid: QGridLayout, row: int, column: int
        ) -> tuple[int, int]:
            grid.addWidget(self.label, row, column)
            grid.addWidget(self.combo_box, row, column + 1)
            return (1, 2)

    class BoolOption(Option):
        def __init__(self, name, doc, default: bool | None, parent: QWidget):
            super().__init__(name, doc, parent)

            self.check_box = QCheckBox(f"{self.name}")
            if default is None:
                self.check_box.setTristate(True)
            self.set_value(default)
            self.check_box.setToolTip(doc)

        def get_parts(self) -> tuple[QWidget, ...]:
            return (self.check_box,)

        def value(self) -> bool | None:
            match self.check_box.checkState():
                case Qt.Checked:
                    return True
                case Qt.Unchecked:
                    return False
                case Qt.PartiallyChecked:
                    return None

        def set_value(self, value: bool | None) -> None:
            if value is None:
                self.check_box.setCheckState(Qt.PartiallyChecked)
            else:
                self.check_box.setChecked(value)

        def add_to_grid(
            self, grid: QGridLayout, row: int, column: int
        ) -> tuple[int, int]:
            grid.addWidget(self.check_box, row, column, 1, 2)
            return (1, 2)

    def add_validator_for_type(typ: type, entry: QLineEdit) -> None:
        if typ is float:
            validator = QDoubleValidator(-1e12, 1e12, 12, entry)
            validator.setNotation(QDoubleValidator.ScientificNotation)
            entry.setValidator(validator)
        elif typ is int:
            validator = QIntValidator(entry)
            entry.setValidator(validator)
        elif typ is str:
            pass
        else:
            raise ValueError(f"Type {typ} not supported")

    class InputOption(Option):
        def __init__(
            self, name, doc, value_type: type, required: bool, parent: QWidget
        ):
            super().__init__(name, doc, parent)

            self.label = QLabel(f"{self.name}:")
            self.entry = QLineEdit()
            self.value_type = value_type
            self.required = required

            self.label.setToolTip(doc)
            self.entry.setToolTip(doc)

            add_validator_for_type(value_type, self.entry)

        def get_parts(self) -> tuple[QWidget, ...]:
            return (self.label, self.entry)

        def value(self) -> float | int | str | None:
            try:
                if self.value_type is float:
                    return float(self.entry.text().strip())
                if self.value_type is int:
                    return int(self.entry.text().strip())
                val = self.entry.text().strip()
                if len(val) == 0:
                    return None

            except ValueError:
                if self.required:
                    raise
                return None
            else:
                return val

        def set_value(self, value) -> None:
            if value is not None:
                self.entry.setText(str(value))

        def add_to_grid(
            self, grid: QGridLayout, row: int, column: int
        ) -> tuple[int, int]:
            grid.addWidget(self.label, row, column, 1, 1)
            grid.addWidget(self.entry, row, column + 1, 1, 1)
            return (1, 2)

    class ItemWidget(QWidget):
        def __init__(self, values: list, remove_callback):
            super().__init__()
            self.values = values
            layout = QHBoxLayout()
            layout.setContentsMargins(4, 2, 4, 2)
            self.labels = [QLabel(str(text)) for text in self.values]
            for label in self.labels:
                label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
                layout.addWidget(label)
            self.del_btn = QPushButton("Delete")
            self.del_btn.setFixedWidth(70)
            layout.addWidget(self.del_btn)
            self.setLayout(layout)
            self.del_btn.clicked.connect(remove_callback)

    class ItemsOption(Option):
        def __init__(
            self,
            name,
            doc,
            types: list[type],
            expected_height: int,
            parent: QWidget,
        ):
            super().__init__(name, doc, parent)

            self.types = types
            self.expected_height = expected_height
            self.input_layout = QHBoxLayout()
            self.label = QLabel(f"{self.name}:")
            self.label.setToolTip(doc)
            self.entries = [QLineEdit() for v in self.types]
            for entry, t in zip(self.entries, self.types, strict=True):
                entry.setPlaceholderText("Type an item and press + or Enter")
                entry.setToolTip(doc)
                add_validator_for_type(t, entry)
                self.input_layout.addWidget(entry)
            self.add_button = QPushButton("+")
            self.add_button.setFixedWidth(30)
            self.add_button.setToolTip(f"Add {name}")
            self.input_layout.addWidget(self.add_button)

            self.list_widget = QListWidget()
            self.list_widget.setToolTip(doc)

            self.add_button.clicked.connect(self._add_item_from_entries)

        def _add_item_from_entries(self) -> None:
            values = [entry.text().strip() for entry in self.entries]
            self.add_item(values, raise_on_invalid=False)

        def set_value(self, value) -> None:
            self.list_widget.clear()
            for item in value:
                self.add_item(item)

        def add_item(self, values: Any, raise_on_invalid: bool = True) -> None:
            if isinstance(values, list):
                if len(values) != len(self.types):
                    raise ValueError(
                        f"Expected values for {self.name} to have {len(self.types)} values but found {len(values)}"
                    )
            else:
                if len(self.types) != 1:
                    raise ValueError(
                        f"Expected values for {self.name} to have {len(self.types)} values but found 1"
                    )
                values = [values]

            valid = True
            for entry, value in zip(self.entries, values, strict=True):
                if validator := entry.validator():
                    valid &= (
                        validator.validate(str(value), 0)[0]
                        == QValidator.State.Acceptable
                    )
            if not valid:
                if raise_on_invalid:
                    raise ValueError("One of the values provided was invalid.")
                return
            item = QListWidgetItem()

            def remove() -> None:
                row = self.list_widget.row(item)
                if row != -1:
                    self.list_widget.takeItem(row)

            widget = ItemWidget(values, remove)
            item.setSizeHint(widget.sizeHint())
            self.list_widget.addItem(item)
            self.list_widget.setItemWidget(item, widget)
            for entry in self.entries:
                entry.clear()
            self.entries[0].setFocus()

        def get_parts(self) -> tuple:
            return (
                self.input_layout,
                self.list_widget,
            )

        def value(self) -> list:
            values = []
            for ii in range(self.list_widget.count()):
                item = self.list_widget.item(ii)
                widget = self.list_widget.itemWidget(item)
                values.append(
                    [
                        t(v)
                        for t, v in zip(
                            self.types, cast(ItemWidget, widget).values, strict=True
                        )
                    ]
                )

            if len(self.types) == 1:
                values = [v[0] for v in values]

            return values

        def add_to_grid(
            self, grid: QGridLayout, row: int, column: int
        ) -> tuple[int, int]:
            grid.addWidget(self.label, row, column)
            grid.addLayout(self.input_layout, row, column + 1, 1, len(self.types))
            grid.addWidget(
                self.list_widget,
                row + 1,
                column + 1,
                self.expected_height,
                len(self.types),
            )
            return (self.expected_height + 1, len(self.types) + 1)

    class MainWindow(QWidget):
        def __init__(self, prog: str):
            super().__init__()
            self.setWindowTitle("Select In/Out Directories and Colormap")
            self.setMinimumSize(600, 140)

            self._layout = QGridLayout(self)
            self._layout.setContentsMargins(12, 12, 12, 12)
            self._layout.setHorizontalSpacing(8)
            self._layout.setVerticalSpacing(8)

            self._actions: dict[str, tuple[Action, Option]] = dict()

            self.row = 0

            self.result_values: dict[str, Any] | None = None

        def add_argument(self, action: Action) -> None:
            name = action.get_display_name()
            doc = action.help

            assert action.dest not in self._actions

            match action.action:
                case "store":
                    if action.choices is None:
                        if action.value_type is Path:
                            option = FolderOption(name, doc, FilePathType(False), self)
                        elif isinstance(action.value_type, FilePathType | DirPathType):
                            option = FolderOption(name, doc, action.value_type, self)
                        else:
                            assert (
                                action.value_type is int
                                or action.value_type is float
                                or action.value_type is str
                            ), f"Type not recognised for store: {action.value_type}"
                            option = InputOption(
                                name, doc, action.value_type, action.required, self
                            )
                    else:
                        option = ChoicesOption(name, doc, action.choices, self)
                case argparse.BooleanOptionalAction:
                    option = BoolOption(
                        name, doc, cast(bool | None, action.default), self
                    )
                case "store_true":
                    option = BoolOption(name, doc, False, self)
                case "store_false":
                    name = name.removeprefix("no ")
                    option = BoolOption(name, doc, True, self)
                case "append":
                    types: list[type] = []
                    assert type(action.value_type) is not MISSING_TYPE

                    if action.nargs is not None and isinstance(action.nargs, int):
                        types = [action.value_type for _ in range(action.nargs)]
                    else:
                        types = [action.value_type]
                    option = ItemsOption(name, doc, types, 3, self)
                case _:
                    return

            self._actions[action.dest] = (action, option)
            size = option.add_to_grid(self._layout, self.row, 0)
            self.row += size[0]

        def set_value(self, name: str, value: Any) -> None:
            assert name in self._actions
            self._actions[name][1].set_value(value)

        def add_confirm_buttons(self) -> None:
            self.btn_ok = QPushButton("OK")
            self.btn_cancel = QPushButton("Cancel")
            self.btn_ok.clicked.connect(self.on_ok)
            self.btn_cancel.clicked.connect(self.close)

            btn_hbox = QHBoxLayout()
            btn_hbox.addStretch()
            btn_hbox.addWidget(self.btn_ok)
            btn_hbox.addWidget(self.btn_cancel)
            self._layout.addLayout(btn_hbox, self.row, 0, 1, 3)

        def on_ok(self) -> None:

            self.result_values = dict()
            missing_required_actions = []
            unparsable_values = []
            for action, option in self._actions.values():
                try:
                    value = option.value()
                    if value is None and action.required:
                        missing_required_actions.append(action)
                    self.result_values[action.dest] = value
                except ValueError:
                    unparsable_values.append(action)

            if len(unparsable_values) != 0:
                unparsable_action_names = ", ".join(
                    [a.get_display_name() for a in missing_required_actions]
                )

                QMessageBox.warning(
                    self,
                    "Invalid",
                    f"Could not parse values for {unparsable_action_names}.",
                )
                self.result_values = None
                return
            if len(missing_required_actions) != 0:
                missing_action_names = ", ".join(
                    [a.get_display_name() for a in missing_required_actions]
                )

                QMessageBox.warning(
                    self, "Missing", f"Please give values for {missing_action_names}."
                )
                self.result_values = None
                return

            self.close()

    def _create_window(
        prog: str,
        actions: ActionList,
        args: list[str],
        exclude: list[str],
    ) -> MainWindow:
        window = MainWindow(prog)

        parser = argparse.ArgumentParser(prog=prog)
        exclude.append("interactive")

        for a in actions:
            if a.dest in exclude:
                continue
            window.add_argument(a)
            not_required_a = copy.copy(a)
            not_required_a.required = False
            not_required_a.add_to_parser(parser)

        final_args = parser.parse_args(args)

        for k, v in vars(final_args).items():
            window.set_value(k, v)

        window.add_confirm_buttons()
        return window

    def _parse_interactive_qt(args_cls, args, prog, exclude) -> Any:

        # This allows reconstructing the class if it is dynamic
        if isinstance(args_cls, tuple):
            cls = args_cls[0](*args_cls[1:])
        else:
            cls = args_cls

        interactive_parser = argparse.ArgumentParser(
            "interactive_parser", add_help=False
        )
        for f in fields(cls):
            if f.name == "interactive":
                action = from_field(f)
                assert action is not None
                action.add_to_parser(interactive_parser)
                break
        else:
            raise ValueError("Expected to find an interactive field on the class.")
        interactive_args, remaining_args = interactive_parser.parse_known_args(args)

        actions = from_dataclass(cls)

        if interactive_args.interactive:
            app = QApplication([])
            window = _create_window(prog, actions, remaining_args, exclude)

            window.show()
            window.raise_()
            window.activateWindow()
            app.exec()

            result_args = window.result_values
            if result_args is None:
                final_args = None
            else:
                result_args["interactive"] = True
                final_args = copy.deepcopy(result_args)

            del window
            del app
        else:
            parser = argparse.ArgumentParser(prog=prog)
            add_arguments(parser, actions)
            final_args = vars(parser.parse_args(remaining_args))
            final_args["interactive"] = False

        return final_args

    def _parse_with_subprocess(conn) -> Any:
        try:
            args_cls, args, prog, exclude = conn.recv()

            final_args = _parse_interactive_qt(args_cls, args, prog, exclude)

            conn.send(final_args)
        finally:
            conn.close()

    def _run_with_subprocess(function, *args) -> None | Any:
        parent_conn, child_conn = mp.Pipe(duplex=True)
        process = mp.Process(target=function, args=(child_conn,))
        process.start()
        child_conn.close()

        parent_conn.send((*args,))
        result = parent_conn.recv()
        process.join()

        return result

    def parse_interactive_qt(
        args_cls: type | tuple,
        prog: str,
        exclude: list[str] = [],
        args=None,
        subprocess_isolation=True,
    ) -> Any:

        args = args if args is not None else sys.argv[1:]

        if subprocess_isolation:
            mp.freeze_support()
            final_args = _run_with_subprocess(
                _parse_with_subprocess, args_cls, args, prog, exclude
            )
        else:
            final_args = _parse_interactive_qt(args_cls, args, prog, exclude)

        if final_args is None:
            logging.getLogger(__name__).info("Canceled")
            sys.exit()

        # This reconstructs the class if needs it.
        if isinstance(args_cls, tuple):
            new_cls = args_cls[0](*args_cls[1:])
        else:
            new_cls = args_cls

        return build_dataclass_from_dict(new_cls, final_args)


class InteractiveBase:
    @classmethod
    def parse_interactive(
        cls,
        prog: str,
        exclude: list[str] = [],  # noqa: ARG003
        args=None,
        subprocess_isolation=True,
    ) -> "InteractiveBase":
        if not imported_qt:
            return parse_interactive_no_qt(cls, prog, exclude, args)
        return parse_interactive_qt(cls, prog, exclude, args, subprocess_isolation)


@dataclass
class InteractiveArgs(InteractiveBase):
    interactive: bool = arg_field(
        "--int",
        doc="If present will present the arguments interactively, instead of on the command line.",
        required=False,
        action=argparse.BooleanOptionalAction,
        default=False,
    )


@dataclass
class NoInteractiveArgs(InteractiveBase):
    interactive: bool = arg_field(
        "--int",
        doc="If present will present the arguments interactively, instead of on the command line.",
        required=False,
        action=argparse.BooleanOptionalAction,
        default=True,
    )
