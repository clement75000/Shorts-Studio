"""Reads the settings files of a concept, and explains mistakes in plain words."""

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NoReturn


class ConceptError(Exception):
    """A concept's settings are wrong. The message names the file and the problem."""


class Settings:
    """Takes values from a file one by one, and checks each of them."""

    def __init__(self, path: Path, values: Mapping[str, Any] | None = None, section: str = ""):
        self.path = path
        self.where = section
        self.values = dict(self._read() if values is None else values)

    def _read(self) -> dict[str, Any]:
        try:
            with self.path.open("rb") as file:
                return tomllib.load(file)
        except FileNotFoundError:
            self.fail("this file is missing")
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
            self.fail(f"this file cannot be read: {error}")

    def fail(self, problem: str) -> NoReturn:
        section = f" [{self.where}]" if self.where else ""
        raise ConceptError(f"{self.path.parent.name}/{self.path.name}{section}: {problem}")

    def take(self, name: str, kind: type, wanted: str) -> Any:
        if name not in self.values:
            self.fail(f"{name} is missing")
        value = self.values.pop(name)
        if type(value) is not kind:
            self.fail(f"{name} must be {wanted}")
        return value

    def text(self, name: str) -> str:
        value = self.take(name, str, "text in quotes").strip()
        if not value:
            self.fail(f"{name} is empty")
        return value

    def number(self, name: str) -> int:
        value = self.take(name, int, "a whole number")
        if value < 1:
            self.fail(f"{name} must be at least 1")
        return value

    def section(self, name: str) -> Settings:
        return Settings(self.path, self.take(name, dict, f"a section, [{name}]"), name)

    def refuse_unknown(self) -> None:
        """Finds spelling mistakes, which would otherwise be ignored in silence."""
        if self.values:
            self.fail(f"unknown setting: {', '.join(self.values)}")
