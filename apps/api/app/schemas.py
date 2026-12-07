from pydantic import BaseModel, Field, ConfigDict
from typing import Literal
from .config import ADMIN_MAX, PUBLIC_MAX, MODELS
class Login(BaseModel):
    username:str=Field(min_length=1,max_length=128)
    password:str=Field(min_length=1,max_length=512)
class Speech(BaseModel):
    model: str=Field(default=next(m for m,l in MODELS.items() if l=='english'),max_length=100)
    input: str=Field(min_length=1,max_length=ADMIN_MAX)
    voice: str=Field(max_length=100)
    response_format: Literal['wav','mp3']='wav'
    speed: float=Field(default=1,ge=0.5,le=2)
class PublicSpeech(BaseModel):
    text:str=Field(min_length=1,max_length=PUBLIC_MAX)
    voice:str=Field(max_length=100)
class StudioSpeech(Speech): provider:Literal['local','omniroute']='local'
class Settings(BaseModel):
    public_enabled: bool | None = None
    browser_enabled: bool | None = None
    telemetry_enabled: bool | None = None
    maintenance: bool | None = None

class Telemetry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: Literal['page_view','generation_started','generation_completed','generation_failed','download']
    duration_ms: int = Field(default=0,ge=0,le=3600000)


class VoiceRename(BaseModel):
    name: str = Field(min_length=1,max_length=80)
