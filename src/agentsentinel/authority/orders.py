"""What somebody outside asks of a run in progress: to stop it, or to take a permission back. An order is a file in the
directory of the run. When it is in the record, a signed receipt goes next to it."""

from collections.abc import Iterator
from pathlib import Path

from agentsentinel.contracts.live import Order
from agentsentinel.files import BadFile, read_model

FOLDER, RECEIPT = "orders", ".receipt.json"


class Orders:
    def __init__(self, run: Path) -> None:
        self._folder = run / FOLDER
        self._given = set[str]()

    def new(self) -> Iterator[tuple[Path, Order]]:
        """Give once each order that has no receipt yet, with the path where it goes. One that cannot be read, perhaps
        because somebody is still writing it, is tried again the next time."""
        for path in self._pending():
            try:
                order = read_model(Order, path)
            except BadFile:
                continue
            if order.kind == "stop" or order.link:
                self._given.add(path.name)
                yield path.with_name(path.stem + RECEIPT), order

    def _pending(self) -> list[Path]:
        try:
            names = {path.name for path in self._folder.iterdir()}
        except FileNotFoundError:
            return []
        waiting = sorted(name for name in names - self._given if name.endswith(".json"))
        return [
            self._folder / name
            for name in waiting
            if not name.endswith(RECEIPT) and name.removesuffix(".json") + RECEIPT not in names
        ]
