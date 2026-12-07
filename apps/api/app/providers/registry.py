from fastapi import HTTPException
from .pocket import PocketProvider
from .omniroute import OmniRouteProvider

class ProviderRegistry:
    def __init__(self, providers): self.providers = providers
    def resolve(self, name):
        if name not in self.providers: raise HTTPException(422, 'Provider inválido')
        return self.providers[name]
    def capabilities(self): return {k:v.capabilities() for k,v in self.providers.items()}

registry=ProviderRegistry({'local':PocketProvider(),'omniroute':OmniRouteProvider()})
