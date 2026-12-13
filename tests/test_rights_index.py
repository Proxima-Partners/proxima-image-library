import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import pytest
from src.rights_index import (RightsIndex,build_index,validate_index,lookup_index,
                              IndexUnavailable,encoded,catalog_ids_for)
from src.rights_index_graph import BoundedGraphReader,GraphRightsIndex


def document():
    return {'slug':'a','original':{'location':'Imports/DSC_0001.jpg'},
            'standard':{'location':'Community/a.webp','png':{'location':'Community/a.png'}},
            'rights':{'expiration':'perpetual','approvedChannels':['web']}}


def built(now=100):
    return build_index([('a.json',document())],'source-one',complete=True,now=now,ttl=3600,
                       catalog_records=[{'id':'421','fields':{'Slug':'a'}}])


def test_aliases_original_png_and_bound_catalog_identity():
    index=built()
    for location,area in [('Imports/DSC_0001.jpg','High-Res'),('Community/a.webp','WebP'),('Community/a.png','PNG')]:
        names,legacy=lookup_index(index,location,area,expected_generation='source-one',now=101)
        assert names==['a.json'] and not legacy
        assert catalog_ids_for(index,names)==['421']


def test_conflicting_aliases_preserved_for_all_rights_checks():
    first=document();second=document();second['slug']='b'
    value=build_index([('a.json',first),('b.json',second)],'g',complete=True,now=1)
    assert lookup_index(value,'Imports/DSC_0001.jpg','High-Res',expected_generation='g',now=2)[0]==['a.json','b.json']


@pytest.mark.parametrize('mutate',[lambda v:v.update(complete=False),lambda v:v.update(schema=999),lambda v:v.update(generation='wrong'),lambda v:v['aliases'].clear(),lambda v:v.update(expires_at=99)])
def test_partial_stale_corrupt_or_mismatched_index_denied(mutate):
    index=built();mutate(index)
    with pytest.raises(IndexUnavailable):validate_index(index,'source-one',now=101)


def test_expired_index_never_becomes_legacy():
    with pytest.raises(IndexUnavailable):lookup_index(built(),'not-indexed.webp',expected_generation='source-one',now=5000)


def test_explicit_legacy_inventory_has_to_be_complete():
    with pytest.raises(IndexUnavailable):build_index([],'g',legacy_paths=[{'location':'old.webp'}])
    value=build_index([],'g',complete=True,legacy_paths=[{'location':'old.webp'}],now=1)
    assert lookup_index(value,'old.webp',expected_generation='g',now=2)==([],True)
    assert lookup_index(value,'unlisted.webp',expected_generation='g',now=2)==([],False)


def test_identity_collisions_invalid_pointers_and_size_limits(monkeypatch):
    with pytest.raises(IndexUnavailable):build_index([('a.json',{'slug':'b'})],'g',complete=True)
    with pytest.raises(IndexUnavailable):build_index([('a.json',document()),('a.json',document())],'g',complete=True)
    bad=document();bad['original']['location']='../a.jpg'
    with pytest.raises(IndexUnavailable):build_index([('a.json',bad)],'g',complete=True)
    monkeypatch.setattr('src.rights_index.MAX_TOTAL_BYTES',2)
    with pytest.raises(IndexUnavailable):build_index([('a.json',document())],'g',complete=True)


def test_rebuild_rejects_concurrently_changed_source_and_preserves_old(tmp_path):
    index=RightsIndex(tmp_path/'index.json')
    index.rebuild([('a.json',document())],'old',complete=True,now=1)
    before=index.path.read_bytes()
    with pytest.raises(IndexUnavailable):
        index.rebuild([('a.json',document())],'new',complete=True,current_generation=lambda:'changed',now=2)
    assert index.path.read_bytes()==before


def test_atomic_concurrent_rebuilds_are_complete(tmp_path):
    index=RightsIndex(tmp_path/'index.json')
    def work(i):
        return index.rebuild([('a.json',document())],'g',complete=True,current_generation=lambda:'g')
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(work,range(8)))
    assert validate_index(index.read(),'g')['complete'] is True
    assert index.path.stat().st_mode & 0o777==0o600


class Response:
    def __init__(self,body,status=200,headers=None):
        self.body=body;self.status_code=status;self.headers=headers or {};self.closed=False
    def raise_for_status(self):
        if self.status_code>=400:raise ValueError('error')
    def iter_content(self,chunk_size):
        for i in range(0,len(self.body),3):yield self.body[i:i+3]
    def close(self):self.closed=True


class Client:
    GRAPH_BASE='https://graph.microsoft.com/v1.0'
    drive_id='fixture'
    def _headers(self):return {'Authorization':'fixture'}


def test_graph_request_page_and_bytes_limits():
    calls=[]
    def get(url,**kw):
        calls.append(url)
        return Response(encoded({'value':[], '@odata.nextLink':url.split('?')[0]+'?$skiptoken=next'}))
    reader=BoundedGraphReader(Client(),http_get=get,max_pages=2)
    with pytest.raises(IndexUnavailable):list(reader.metadata_pages('Metadata'))
    assert len(calls)==2
    calls.clear();reader=BoundedGraphReader(Client(),http_get=get,max_requests=1)
    with pytest.raises(IndexUnavailable):list(reader.metadata_pages('Metadata'))
    assert len(calls)==1
    reader=BoundedGraphReader(Client(),http_get=lambda *a,**kw:Response(b'123456'),max_bytes=5)
    with pytest.raises(IndexUnavailable):reader.read_file('Metadata/a.json')
    assert reader.bytes<=6


def test_graph_unknown_and_missing_generation_deny_without_scan():
    cfg=SimpleNamespace(RIGHTS_INDEX_PATH='Metadata/_rights-index.json',RIGHTS_INDEX_GENERATION='')
    with pytest.raises(IndexUnavailable):GraphRightsIndex(cfg,Client())
    value=build_index([],'g',complete=True)
    class Reader:
        def read_file(self,path,limit):return encoded(value)
    cfg.RIGHTS_INDEX_GENERATION='g'
    transport=GraphRightsIndex(cfg,Client(),reader=Reader())
    with pytest.raises(IndexUnavailable):transport.lookup('unknown.webp')


def test_redirects_do_not_forward_graph_authorization():
    calls=[]
    def get(url,**kw):
        calls.append((url,kw))
        return Response(b'',302,{'Location':'https://tenant.sharepoint.com/file'}) if len(calls)==1 else Response(b'content')
    reader=BoundedGraphReader(Client(),http_get=get)
    assert reader.read_file('Metadata/a.json')==b'content'
    assert 'Authorization' in calls[0][1]['headers']
    assert 'Authorization' not in calls[1][1]['headers']


def test_canonical_catalog_slug_conflict_rejected():
    a=document();b={'slug':'b','standard':{'location':'Community/b.webp'}}
    with pytest.raises(IndexUnavailable):
        build_index([('a.json',a),('b.json',b)],'g',complete=True,
                    catalog_records=[{'id':'421','fields':{'Slug':'a','Location':'Community/b.webp'}}])


def test_hosted_index_requires_bounded_fresh_catalog_ids():
    index=built()
    index['catalog_ids']['a.json']=[]
    with pytest.raises(IndexUnavailable):catalog_ids_for(index,['a.json'])
    index['catalog_ids']['a.json']=[str(i) for i in range(9)]
    with pytest.raises(IndexUnavailable):catalog_ids_for(index,['a.json'])


def test_local_delivery_reads_only_index_and_matched_document_after_build(tmp_path,monkeypatch):
    from src.asset_access import denial_for_location
    from pathlib import Path
    folder=tmp_path/'Metadata';folder.mkdir()
    for i in range(25):
        metadata={'slug':'a'+str(i),'standard':{'location':'Community/a'+str(i)+'.webp'},
                  'rights':{'approvedChannels':['web'],'expiration':'perpetual','verification':{'status':'verified','verifiedBy':'Synthetic reviewer','verifiedOn':'2026-12-12','evidence':'Synthetic release fixture'}}}
        (folder/('a'+str(i)+'.json')).write_text(json.dumps(metadata))
    config=SimpleNamespace(STORAGE_MODE='local',IMAGE_FOLDER=str(tmp_path))
    assert denial_for_location('Community/a0.webp',config,lambda:pytest.fail()) is None
    calls=[];read=Path.read_bytes
    def count(path):calls.append(path);return read(path)
    monkeypatch.setattr(Path,'read_bytes',count)
    assert denial_for_location('Community/a0.webp',config,lambda:pytest.fail()) is None
    assert len(calls)==2
    assert calls[-1].name=='a0.json'


def test_graph_unknown_alias_is_not_implicitly_legacy():
    index=build_index([],'g',complete=True)
    class Reader:
        def read_file(self,path,limit):return encoded(index)
    config=SimpleNamespace(RIGHTS_INDEX_PATH='Metadata/_rights-index.json',RIGHTS_INDEX_GENERATION='g')
    with pytest.raises(IndexUnavailable):GraphRightsIndex(config,Client(),reader=Reader()).lookup('legacy.webp')


def test_request_redirect_limit_closes_every_response():
    responses=[]
    def redirect(*args,**kwargs):
        response=Response(b'',302,{'Location':'https://tenant.sharepoint.com/again'})
        responses.append(response);return response
    reader=BoundedGraphReader(Client(),http_get=redirect)
    with pytest.raises(IndexUnavailable):reader.read_file('Metadata/a.json')
    assert len(responses)==4 and all(r.closed for r in responses)


def test_bounded_snapshot_builder_never_returns_partial_or_changed_source():
    from src.rights_index_graph import build_from_reader
    class Reader:
        def metadata_pages(self,folder):
            yield [{'name':'a.json'}]
        def read_file(self,path):return encoded(document())
    value=build_from_reader(Reader(),'Metadata','g',catalog_records=[{'id':'421','fields':{'Slug':'a'}}],current_generation=lambda:'g')
    assert catalog_ids_for(value,['a.json'])==['421']
    with pytest.raises(IndexUnavailable):
        build_from_reader(Reader(),'Metadata','g',catalog_records=[],current_generation=lambda:'changed')
    class Partial(Reader):
        def metadata_pages(self,folder):
            yield [{'name':'a.json'}]
            raise IndexUnavailable('Page budget exceeded')
    with pytest.raises(IndexUnavailable):
        build_from_reader(Partial(),'Metadata','g',catalog_records=[],current_generation=lambda:'g')


def test_hosted_same_stem_is_not_an_authoritative_alias():
    value=build_index([('a.json',document())],'g',complete=True,catalog_records=[{'id':'421','fields':{'Slug':'a','Location':'Community/a.webp'}}])
    class Reader:
        def read_file(self,path,limit):return encoded(value)
    config=SimpleNamespace(RIGHTS_INDEX_PATH='Metadata/_rights-index.json',RIGHTS_INDEX_GENERATION='g')
    with pytest.raises(IndexUnavailable):GraphRightsIndex(config,Client(),reader=Reader()).lookup('Unrelated/a.webp','WebP')


@pytest.mark.parametrize('origin',['https://evil.test/v1.0','https://graph.microsoft.com.evil.test/v1.0','http://graph.microsoft.com/v1.0','https://graph.microsoft.com/v1.0/'])
def test_fixed_graph_origin_rejected_before_credentials(origin):
    class Wrong(Client):
        GRAPH_BASE=origin
        def _headers(self):pytest.fail('Credentials must not be requested')
    with pytest.raises(IndexUnavailable):BoundedGraphReader(Wrong(),http_get=lambda *a,**k:pytest.fail('No request'))


@pytest.mark.parametrize('target',[
    'https://graph.microsoft.com/v1.0/drives/other/root:/Metadata:/children?$skiptoken=x',
    'https://graph.microsoft.com/v1.0/drives/fixture/root:/Other:/children?$skiptoken=x',
    'https://graph.microsoft.com/v1.0/me/messages',
    'https://evil.test/v1.0/drives/fixture/root:/Metadata:/children',
    'https://graph.microsoft.com/v1.0/drives/fixture/root:/Metadata:/children#fragment',
])
def test_pagination_cannot_change_drive_folder_or_api(target):
    calls=[]
    def get(url,**kwargs):
        calls.append(url)
        return Response(encoded({'value':[], '@odata.nextLink':target}))
    reader=BoundedGraphReader(Client(),http_get=get)
    with pytest.raises(IndexUnavailable):list(reader.metadata_pages('Metadata'))
    assert len(calls)==1


def test_direct_private_read_does_not_send_bearer_to_other_origin():
    class Credentials(Client):
        def _headers(self):pytest.fail('No token for untrusted URL')
    reader=BoundedGraphReader(Credentials(),http_get=lambda *a,**k:pytest.fail('No request'))
    with pytest.raises(IndexUnavailable):reader._read('https://evil.test/resource',1024)


def test_generation_bound_index_remains_valid_after_thirty_days():
    value=build_index([('a.json',document())],'accepted',complete=True,now=100)
    assert value['validity']=='generation' and value['expires_at'] is None
    assert validate_index(value,'accepted',now=100+30*86400)==value
    with pytest.raises(IndexUnavailable):validate_index(value,'changed',now=100+30*86400)


@pytest.mark.parametrize('mutate',[
    lambda value:value.update(validity='unknown'),
    lambda value:value.update(validity='generation',expires_at=500),
    lambda value:value.update(built_at=99999999),
    lambda value:value.pop('validity'),
])
def test_invalid_validity_tag_future_build_or_interval_denied(mutate):
    value=build_index([('a.json',document())],'accepted',complete=True,now=100)
    mutate(value)
    with pytest.raises(IndexUnavailable):validate_index(value,'accepted',now=101)


def test_timed_index_still_expires_and_max_age_is_bounded():
    value=build_index([('a.json',document())],'accepted',complete=True,now=100,ttl=60)
    assert value['validity']=='timed'
    assert validate_index(value,'accepted',now=159)
    with pytest.raises(IndexUnavailable):validate_index(value,'accepted',now=160)
    with pytest.raises(IndexUnavailable):build_index([],'g',complete=True,ttl=3601)


def test_generation_bound_delivery_after_thirty_days_still_reads_fresh_rights_and_record(monkeypatch):
    from src.asset_access import denial_for_location
    metadata=document()
    metadata['rights']['verification']={'status':'verified','verifiedBy':'Synthetic reviewer','verifiedOn':'2026-12-12','evidence':'Synthetic release fixture'}
    value=build_index([('a.json',metadata)],'accepted',complete=True,now=100,
                      catalog_records=[{'id':'421','fields':{'Slug':'a','Location':'Community/a.webp','High-Res Location':'Imports/DSC_0001.jpg'}}])
    def get(url,**kwargs):
        return Response(encoded(value) if '_rights-index.json' in url else encoded(metadata))
    monkeypatch.setattr('src.rights_index_graph.requests.get',get)
    monkeypatch.setattr('src.rights_index.time.time',lambda:100+30*86400)
    config=SimpleNamespace(STORAGE_MODE='sharepoint',SHAREPOINT_IMAGE_FOLDER='',
                           RIGHTS_INDEX_PATH='Metadata/_rights-index.json',RIGHTS_INDEX_GENERATION='accepted')
    record={'id':'421','fields':{'Status':'approved','Slug':'a','Location':'Community/a.webp','High-Res Location':'Imports/DSC_0001.jpg'}}
    read=lambda ids:[record]
    assert denial_for_location('Community/a.webp',config,Client,area='WebP',read_catalog_items=read) is None
    record['fields']['Status']='pending-review'
    assert denial_for_location('Community/a.webp',config,Client,area='WebP',read_catalog_items=read)
    record['fields']['Status']='approved'
    metadata['rights']['verification']['status']='revoked'
    assert denial_for_location('Community/a.webp',config,Client,area='WebP',read_catalog_items=read)
