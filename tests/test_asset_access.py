from datetime import date
import json
from types import SimpleNamespace
import pytest
from src.asset_access import denial_for_location, rights_denial


def config(root):
    return SimpleNamespace(STORAGE_MODE='local',IMAGE_FOLDER=str(root))


def rights(**extra):
    return {'approvedChannels':['web'],'expiration':'perpetual','verification':{'status':'verified','verifiedBy':'Synthetic reviewer','verifiedOn':'2026-12-12','evidence':'Synthetic release fixture'},**extra}


def write(root,value,name='a'):
    folder=root/'Metadata';folder.mkdir(exist_ok=True)
    (folder/(name+'.json')).write_text(json.dumps(value))


@pytest.mark.parametrize('value',[rights(expiration='2020-01-01'),rights(expiration='unknown'),rights(approvedChannels=[]),rights(restrictions=['No newsletter use']),rights(verification={'status':'revoked'}),rights(verification={'status':'unverified'}),rights(expiration='2026-02-30')])
def test_explicit_rights_deny(value):
    assert rights_denial(value,today=date(2026,12,12))


def test_expiry_is_inclusive_and_verified_web_permitted():
    assert rights_denial(rights(expiration='2026-12-12',verification={'status':'verified','verifiedBy':'Synthetic reviewer','verifiedOn':'2026-12-12','evidence':'Synthetic release fixture'}),today=date(2026,12,12)) is None
    assert rights_denial(rights(expiration='2026-12-11'),today=date(2026,12,12))


def test_original_pointer_and_fresh_change(tmp_path):
    document={'original':{'location':'Imports/DSC_0023.jpg'},'standard':{'location':'Community/a.webp'},'rights':rights()}
    write(tmp_path,document)
    assert denial_for_location('Imports/DSC_0023.jpg',config(tmp_path),lambda:pytest.fail(),area='High-Res') is None
    document['rights']['expiration']='2020-01-01';write(tmp_path,document)
    assert denial_for_location('Imports/DSC_0023.jpg',config(tmp_path),lambda:pytest.fail(),area='High-Res')
    assert denial_for_location('Community/a.webp',config(tmp_path),lambda:pytest.fail())


def test_png_pointer_and_conflicting_records_fail_closed(tmp_path):
    document={'hero':{'location':'Community/a.webp','png':{'location':'Community/a.png'}},'rights':rights()}
    write(tmp_path,document)
    assert denial_for_location('Community/a.png',config(tmp_path),lambda:pytest.fail(),area='Hero-PNG') is None
    document['rights']['approvedChannels']=[];write(tmp_path,document,'b')
    assert denial_for_location('Community/a.png',config(tmp_path),lambda:pytest.fail(),area='Hero-PNG')


def test_no_sidecar_denied_unless_compatibility_explicit(tmp_path):
    assert denial_for_location('old.webp',config(tmp_path),lambda:pytest.fail())
    cfg=config(tmp_path);cfg.ALLOW_LEGACY_UNVERIFIED_DELIVERY=True
    assert denial_for_location('old.webp',cfg,lambda:pytest.fail()) is None
    assert rights_denial(None)
    assert rights_denial(None,allow_legacy=True) is None
    assert rights_denial({})


def test_malformed_paths_and_unreadable_metadata_cannot_allow(tmp_path):
    for path in ('../a.webp','/a.webp','a\\b.webp'):
        assert denial_for_location(path,config(tmp_path),lambda:pytest.fail())
    write(tmp_path,{'standard':{'location':'a.webp'}})
    (tmp_path/'Metadata/a.json').write_text('bad json')
    assert denial_for_location('a.webp',config(tmp_path),lambda:pytest.fail())


def test_graph_uses_fresh_injected_reads_not_sidecar_cache(monkeypatch):
    from src.rights_index import build_index,encoded
    document={'standard':{'location':'a.webp'},'rights':rights()}
    index=build_index([('a.json',document)],'one',complete=True,
                      catalog_records=[{'id':'421','fields':{'Slug':'a'}}])
    calls=[]
    class Graph:
        GRAPH_BASE='https://graph.microsoft.com/v1.0'
        drive_id='drive'
        def _headers(self):return {'Authorization':'synthetic'}
        def list_folder(self,*args):pytest.fail('Unbounded folder collection')
    class Response:
        status_code=200
        headers={}
        def __init__(self,raw):self.raw=raw
        def raise_for_status(self):pass
        def close(self):pass
        def iter_content(self,chunk_size):yield self.raw
    def get(url,**kw):
        calls.append(url)
        return Response(encoded(index) if '_rights-index.json' in url else json.dumps(document).encode())
    monkeypatch.setattr('src.rights_index_graph.requests.get',get)
    cfg=SimpleNamespace(STORAGE_MODE='sharepoint',SHAREPOINT_IMAGE_FOLDER='Images',
                        RIGHTS_INDEX_PATH='Images/Metadata/_rights-index.json',RIGHTS_INDEX_GENERATION='one')
    assert denial_for_location('a.webp',cfg,Graph,read_catalog_items=lambda ids:[{'id':'421','fields':{'Status':'approved','Slug':'a','Location':'a.webp'}}]) is None
    document['rights']['expiration']='2020-01-01'
    assert denial_for_location('a.webp',cfg,Graph,read_catalog_items=lambda ids:[{'id':'421','fields':{'Status':'approved','Slug':'a','Location':'a.webp'}}])
    assert len(calls)==4
    assert sum('_rights-index.json' in url for url in calls)==2


def test_named_slug_applies_without_variant_pointer(tmp_path):
    write(tmp_path,{'rights':rights(expiration='2020-01-01')},'a')
    assert denial_for_location('Community/a.webp',config(tmp_path),lambda:pytest.fail())


def test_partial_graph_inventory_denied():
    class Graph:
        def list_folder(self,path):return {'value':[], '@odata.nextLink':'more'}
    cfg=SimpleNamespace(STORAGE_MODE='sharepoint',SHAREPOINT_IMAGE_FOLDER='Images')
    assert denial_for_location('a.webp',cfg,Graph)


def test_inventory_bytes_bounded(tmp_path,monkeypatch):
    write(tmp_path,{'standard':{'location':'a.webp'},'rights':rights()})
    monkeypatch.setattr('src.asset_access._MAX_TOTAL_BYTES',1)
    assert denial_for_location('a.webp',config(tmp_path),lambda:pytest.fail())


def test_missing_verification_default_deny_and_explicit_compatibility():
    incomplete={'approvedChannels':['web'],'expiration':'perpetual'}
    assert rights_denial(incomplete)
    assert rights_denial(incomplete,allow_legacy=True) is None


def test_same_stem_does_not_authorize_unrelated_variant(tmp_path):
    write(tmp_path,{'slug':'a','standard':{'location':'Community/a.webp'},'rights':rights()})
    assert denial_for_location('Unrelated/a.png',config(tmp_path),lambda:pytest.fail())


def test_moved_pointer_cannot_be_authorized_by_unchanged_slug(tmp_path):
    write(tmp_path,{'slug':'a','standard':{'location':'Moved/a.webp'},'rights':rights()})
    assert denial_for_location('Community/a.webp',config(tmp_path),lambda:pytest.fail())
    assert denial_for_location('Moved/a.webp',config(tmp_path),lambda:pytest.fail()) is None


@pytest.mark.parametrize('fields',[
    {'Status':'pending-review','Slug':'a','Location':'a.webp'},
    {'Status':'approved','Slug':'b','Location':'a.webp'},
    {'Status':'approved','Slug':'a','Location':'moved.webp'},
    {'Status':'approved','Slug':'a','High-Res Location':'moved.jpg'},
])
def test_fresh_catalog_binding_rejects_changed_record(fields):
    from src.asset_access import _catalog_binding_matches
    metadata={'standard':{'location':'a.webp'},'original':{'location':'source.jpg'}}
    assert not _catalog_binding_matches({'id':'421','fields':fields},metadata,'a.json','a.webp')


def test_missing_pointer_does_not_let_old_index_authorize_moved_record():
    from src.asset_access import _catalog_binding_matches
    record={'id':'421','fields':{'Status':'approved','Slug':'a','Location':'Moved/a.webp'}}
    assert not _catalog_binding_matches(record,{'rights':rights()},'a.json','Community/a.webp')


@pytest.mark.parametrize('verification',[
    {'status':'verified'},
    {'status':'verified','verifiedBy':'Reviewer','verifiedOn':'2026-12-12'},
    {'status':'verified','verifiedBy':'Reviewer','verifiedOn':'2026-02-30','evidence':'Release'},
    {'status':'verified','verifiedBy':' ','verifiedOn':'2026-12-12','evidence':'Release'},
    {'status':'verified','verifiedBy':'Reviewer','verifiedOn':'2026-12-12','evidence':False},
])
def test_verified_status_requires_canonical_evidence_fields_even_in_compatibility_mode(verification):
    assert rights_denial(rights(verification=verification))
    assert rights_denial(rights(verification=verification),allow_legacy=True)
