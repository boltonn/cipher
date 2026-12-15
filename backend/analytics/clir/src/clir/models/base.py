from abc import ABC, abstractmethod
from typing import Any


class Model(ABC):
    @abstractmethod
    def load(self, *args: Any, **kwargs: Any) -> None:
        """Load the model into memory."""
        raise NotImplementedError

    @abstractmethod
    def unload(self) -> None:
        """Unload the model from memory."""
        raise NotImplementedError

    @abstractmethod
    def infer(self, *args: Any, **kwargs: Any) -> Any:
        """Perform inference using the model."""
        raise NotImplementedError
