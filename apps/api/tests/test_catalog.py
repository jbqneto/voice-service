import json
import pytest
from pydantic import ValidationError
from app.catalog import CATALOG, Catalog, load_catalog

def test_catalog_contains_lfm_voices():
    model = next(m for m in CATALOG.omniroute if 'lfm3-audio' in m.id)
    assert len(model.voices)==39
    assert 'male-portuguese' in model.voices
    assert model.formats==['wav'] and not model.speed_control

def test_invalid_catalog_rejected(tmp_path):
    path=tmp_path/'catalog.json'
    data=CATALOG.model_dump()
    data['omniroute'].append(data['omniroute'][0])
    path.write_text(json.dumps(data))
    with pytest.raises(ValidationError): load_catalog(path)

def test_model_voice_and_capability_isolation():
    data=CATALOG.model_dump()
    data['omniroute'].append({'id':'other/tts','voices':['alloy'],'formats':['mp3'],'speed_control':True,'enabled':False})
    cat=Catalog.model_validate(data)
    assert cat.omniroute[-1].voices==['alloy']
    assert 'alloy' not in cat.omniroute[0].voices
    assert not cat.omniroute[-1].enabled

def test_invalid_local_preset_path_rejected():
    data=CATALOG.model_dump()
    data['local'][0]['voices']=['https://example.com/voice.wav']
    with pytest.raises(ValidationError): Catalog.model_validate(data)
