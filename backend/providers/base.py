from abc import ABC, abstractmethod

class IDataProvider(ABC):
    @abstractmethod
    def fetch_details(self, symbol: str) -> dict:
        """
        Fetches stock fundamental details and current statistics.
        """
        pass

    @abstractmethod
    def fetch_history(self, symbol: str) -> dict:
        """
        Fetches historical daily prices (OHLCV).
        """
        pass
