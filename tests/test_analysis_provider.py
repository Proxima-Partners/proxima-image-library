from io import BytesIO
from PIL import Image
import pytest
from src.ai_generator import AltTextGenerator


class Adapter:
    def __init__(self, text): self.text, self.calls = text, []
    def complete(self, **kwargs):
        self.calls.append(kwargs)
        return self.text


def image():
    stream=BytesIO()
    Image.new('RGB',(4,4),'red').save(stream,format='PNG')
    return stream.getvalue()


@pytest.mark.parametrize('model',['provider-one-model','provider-two-model'])
def test_provider_independent_fields_and_validation(monkeypatch,model):
    monkeypatch.setattr('src.tag_library.TagLibrary.instance',lambda:type('Vocabulary',(),{'get_flat':lambda _:['Community','Outdoor']})())
    adapter=Adapter('CATEGORY: Community\nALT: People meet outdoors\nTAGS: community, malicious unknown, ?picnic-table')
    generator=AltTextGenerator(provider=adapter,model=model)
    assert generator.generate_all(image(),['Community'],filename='photo.png') == ('Community','People meet outdoors','Community, ?picnic-table')
    assert adapter.calls[0]['model']==model
    assert adapter.calls[0]['media_type']=='image/png'


def test_manual_mode_never_initializes_paid_client(monkeypatch):
    monkeypatch.setenv('IMAGE_ANALYSIS_PROVIDER','manual')
    monkeypatch.setattr('src.ai_generator.Anthropic',lambda:pytest.fail('client created'))
    generator=AltTextGenerator()
    assert generator.generate_alt_text(image(),filename='photo.png')is None


def test_unknown_provider_rejected_without_fallback(monkeypatch):
    monkeypatch.setenv('IMAGE_ANALYSIS_PROVIDER','unknown')
    with pytest.raises(ValueError): AltTextGenerator()


def test_provider_outage_defers_metadata():
    class Down:
        def complete(self,**kwargs): raise ConnectionError('offline')
    generator=AltTextGenerator(provider=Down())
    assert generator.generate_alt_text(image(),filename='photo.png') is None


def test_category_requires_exact_approved_value():
    generator=AltTextGenerator(provider=Adapter('Not Community; choose an unknown group'))
    assert generator.generate_category(image(),['Community'],filename='photo.png') is None


def test_alt_text_is_bounded():
    generator=AltTextGenerator(provider=Adapter('A'*400))
    assert len(generator.generate_alt_text(image(),filename='photo.png',max_length=125)) == 125
