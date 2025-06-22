from dataclasses import dataclass, field
from pathlib import Path
from collections import OrderedDict
from typing import List


@dataclass
class Module:
    path: Path
    base: int = 0


class ModuleManager:
    def __init__(self):
        self.modules = OrderedDict()

    def add(self, module_path: str, base: int = 0):
        """
        Adds a module to the manager

        Args:
            module_path: The path of the module to add.
            base: The base address of the module.
        """
        path = Path(module_path)
        if path.name not in self.modules:
            self.modules[path.name] = Module(path=path, base=base)

    def remove(self, module_path: str):
        """
        Removes a module from the manager

        Args:
            module_path: The path of the module to remove.
        """
        path = Path(module_path)
        if path.name in self.modules:
            del self.modules[path.name]

    def get(self, name: str) -> Module | None:
        """
        Gets a module by name

        Args:
            name: The name of the module to get.

        Returns:
            The module if it exists, otherwise None.
        """
        return self.modules.get(name)

    def as_list(self) -> List[Module]:
        """
        Returns all managed modules as a list

        Returns:
            A list of all managed modules.
        """
        return list(self.modules.values())

    def reset_bases(self):
        """
        Resets the base addresses of all modules
        """
        for module in self.modules.values():
            module.base = 0

    @property
    def empty(self) -> bool:
        """
        Checks if the manager is empty

        Returns:
            True if the manager has no modules, otherwise False.
        """
        return not self.modules

    def exists(self, module):
        """
        Checks if the module exists in the current Binary Ninja session.
        """
        return Path(module).name in self.modules

    def get_base(self, module):
        """
        Returns module's base address.
        """
        if self.exists(module):
            return self.modules[Path(module).name].base
        return None

    def set_base(self, module, base):
        """
        Sets module's base address.
        """
        if self.exists(module):
            self.modules[Path(module).name].base = base
