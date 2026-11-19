from abc import ABC, abstractmethod
from typing import Any, Dict
from PIL import Image

class BaseAIAdapter(ABC):
    @property
    @abstractmethod
    def model_name(self) -> str:
        pass

    @property
    @abstractmethod
    def model_version(self) -> str:
        pass

    @abstractmethod
    def load(self) -> None:
        """Load weights into memory once."""
        pass

    @abstractmethod
    def verify(self, **kwargs) -> Dict[str, Any]:
        """Run verification inference and return structured dictionary."""
        pass
