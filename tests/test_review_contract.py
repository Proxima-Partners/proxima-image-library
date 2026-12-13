"""Independent conditional-write checks against mocked Graph and local records."""
from types import SimpleNamespace
import copy
import pytest
from src.catalog_contract import record_version
from src.local_client import LocalClient
from src.sharepoint_list_client import SharePointListClient


@pytest.fixture
def graph(monkeypatch):
    monkeypatch.setenv('APP_READ_ONLY','false')
    monkeypatch.setenv('APP_DRAIN','false')
    client=object.__new__(SharePointListClient)
    client.site_id='site'
    client.list_name='Assets'
    monkeypatch.setattr(client,'_headers',lambda:{'Authorization':'synthetic'})
    item={'id':'421','eTag':'"v1"','fields':{'Title':'photo.webp','Status':'pending-review','AltText':'Before','HighResLocation':'Original/photo.jpg'}}
    calls=[]
    def response(body=None,status=200):
        return SimpleNamespace(json=lambda:copy.deepcopy(body),status_code=status,raise_for_status=lambda:None)
    monkeypatch.setattr('src.sharepoint_list_client.requests.get',lambda *a,**kw:response(item))
    monkeypatch.setattr('src.sharepoint_list_client.requests.patch',lambda url,**kw:calls.append((url,kw)) or response())
    return client,item,calls,response


def test_graph_version_matches_displayed_normalized_fields(graph):
    client,item,calls,_=graph
    version=record_version(client._to_app_record(item)['fields'])
    assert client.patch_fields_if_status('421',{'Status':'approved','Alt Text':'After'},'pending-review',version)
    assert calls[0][1]['headers']['If-Match']=='"v1"'
    assert calls[0][1]['json']=={'Status':'approved','AltText':'After'}


def test_graph_changed_metadata_rejects_without_patch(graph):
    client,item,calls,_=graph
    version=record_version(client._to_app_record(item)['fields'])
    item['fields']['AltText']='Changed by another reviewer'
    assert not client.patch_fields_if_status('421',{'Status':'approved'},'pending-review',version)
    assert not calls


def test_graph_missing_etag_rejects_without_patch(graph):
    client,item,calls,_=graph
    item.pop('eTag')
    assert not client.patch_fields_if_status('421',{'Status':'approved'},'pending-review')
    assert not calls


def test_graph_rejects_intervening_write_at_patch(graph,monkeypatch):
    client,item,calls,response=graph
    monkeypatch.setattr('src.sharepoint_list_client.requests.patch',lambda *a,**kw:response(status=412))
    assert not client.patch_fields_if_status('421',{'Status':'approved'},'pending-review')


def test_local_same_status_edit_still_invalidates_version(tmp_path):
    client=LocalClient(tmp_path/'catalog.json')
    record=client.create_record('photo.webp',alt_text='Before',status='pending-review')
    version=record_version(record['fields'])
    client.patch_fields(record['id'],{'Alt Text':'Other reviewer'})
    assert not client.patch_fields_if_status(record['id'],{'Status':'approved'},'pending-review',version)
    assert client.get_all_records()[0]['fields']['Status']=='pending-review'
