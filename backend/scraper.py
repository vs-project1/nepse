from backend.providers.chain import get_provider_chain

def fetch_stock_data(symbol: str) -> dict:
    """
    Wrapper for fetching stock fundamental details using the new ProviderChain.
    """
    details, _, _ = get_provider_chain().fetch(symbol)
    return details

def fetch_price_history(symbol: str) -> dict:
    """
    Wrapper for fetching stock daily history using the new ProviderChain.
    """
    _, history, _ = get_provider_chain().fetch(symbol)
    return history
