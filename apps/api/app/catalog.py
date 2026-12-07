"""Versioned provider catalog. No credentials; read once at startup."""
import json
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class LocalModel(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(min_length=1, max_length=100)
    language: Literal['english', 'portuguese']
    voices: list[str] = Field(min_length=1)
    @model_validator(mode='after')
    def validate_voices(self):
        # Never pass arbitrary paths or URLs to Pocket TTS as preset names.
        import re
        if len(set(self.voices)) != len(self.voices) or any(not re.fullmatch(r'[a-z][a-z0-9_]{0,99}', v) for v in self.voices):
            raise ValueError('Invalid or duplicate local preset voice')
        return self

class RemoteModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id: str = Field(min_length=1, max_length=100)
    enabled: bool = True
    voices: list[str] = Field(min_length=1)
    formats: list[Literal['wav', 'mp3']] = Field(min_length=1)
    speed_control: bool = False
    @model_validator(mode='after')
    def validate_values(self):
        if self.id != self.id.strip() or any(not v or v != v.strip() or len(v)>100 for v in self.voices):
            raise ValueError('Invalid remote model or voice ID')
        if len(set(self.voices)) != len(self.voices) or len(set(self.formats)) != len(self.formats):
            raise ValueError('Duplicate voice or format')
        return self

class Catalog(BaseModel):
    model_config = ConfigDict(extra='forbid')
    local: list[LocalModel]
    omniroute: list[RemoteModel]
    @model_validator(mode='after')
    def validate_models(self):
        if sorted(m.language for m in self.local) != ['english','portuguese']:
            raise ValueError('Exactly one local model per supported language is required')
        ids = [m.id for m in self.local + self.omniroute]
        if len(ids) != len(set(ids)):
            raise ValueError('Duplicate model ID')
        return self

def load_catalog(path: Path | None = None) -> Catalog:
    return Catalog.model_validate_json((path or Path(__file__).with_name('catalog.json')).read_text(encoding='utf-8'))

CATALOG = load_catalog()
LOCAL_MODELS = {m.id: m.language for m in CATALOG.local}
LOCAL_PRESETS = {m.language: m.voices for m in CATALOG.local}
REMOTE_MODELS = {m.id: m for m in CATALOG.omniroute if m.enabled}
