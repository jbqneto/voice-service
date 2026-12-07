from abc import ABC, abstractmethod
from ..schemas import Speech

class TtsProvider(ABC):
    @abstractmethod
    def generate(self, body: Speech, private: bool = True) -> bytes: ...
    @abstractmethod
    def capabilities(self) -> dict: ...
