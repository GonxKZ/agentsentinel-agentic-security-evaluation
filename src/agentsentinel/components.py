"""Find plug-ins by looking inside their package, so that adding one never means editing a shared file."""

import importlib
import pkgutil
from collections.abc import Iterable, Mapping
from functools import cached_property
from typing import cast


class ComponentError(Exception):
    """A plug-in module is wrong. The laboratory refuses to start instead of running without it."""


class Registry[T]:
    """Every module of a package exposes COMPONENTS, a tuple of ready objects of one kind with a unique id. A module
    whose name starts with an underscore is a helper of its neighbours and exposes nothing."""

    def __init__(self, package: str, kind: type[T]) -> None:
        self.package = package
        self.kind = kind

    @cached_property
    def all(self) -> Mapping[str, T]:
        found: dict[str, T] = {}
        parent = importlib.import_module(self.package)
        for module in sorted(pkgutil.iter_modules(parent.__path__), key=lambda info: info.name):
            if module.name.startswith("_"):
                continue
            name = f"{self.package}.{module.name}"
            exposed = getattr(importlib.import_module(name), "COMPONENTS", None)
            if not isinstance(exposed, tuple):
                raise ComponentError(f"{name} does not expose a COMPONENTS tuple")
            for item in cast(Iterable[object], exposed):
                key = getattr(item, "id", None)
                if not isinstance(item, self.kind) or not isinstance(key, str):
                    raise ComponentError(f"{name} exposes something that is not a {self.kind.__name__}")
                if key in found:
                    raise ComponentError(f"{name} repeats the id {key}")
                found[key] = item
        return found

    def get(self, key: str) -> T:
        if key not in self.all:
            raise ComponentError(f"unknown {self.kind.__name__} {key!r}; known: {', '.join(self.all)}")
        return self.all[key]
