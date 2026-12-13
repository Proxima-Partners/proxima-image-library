"""Offline acceptance across staff HTTP, two MCP clients and worker restarts.

Fixtures assert real outcomes across all delivery and approval paths.
"""
import hashlib
from io import BytesIO
from urllib.parse import urlparse, parse_qs

from PIL import Image
import pytest

from src import app as module
from src.gallery_workflow import GalleryStore
from src.image_metadata import write_metadata, write_rights
from src.image_processor import generate_web_derivatives
from src.local_client import LocalClient


ORIGIN={'Origin':'http://localhost'}
SECRET={'X-MCP-Secret':'end-to-end-fixture'}


@pytest.fixture
def world(tmp_path,monkeypatch):
    monkeypatch.setenv('APP_READ_ONLY','false')
    for name,value in dict(TEST_MODE=True,DEV_AUTH_BYPASS=False,STORAGE_MODE='local',IMAGE_FOLDER=str(tmp_path/'images'),MCP_INTERNAL_SECRET='end-to-end-fixture',MAINTENANCE_ADMIN_USERS=['admin@example.test']).items():
        monkeypatch.setattr(module.Config,name,value)
    db=LocalClient(tmp_path/'catalog.json')
    path=tmp_path/'gallery.json'
    monkeypatch.setattr(module,'LocalClient',lambda:db)
    monkeypatch.setattr(module,'get_client',lambda:db)
    monkeypatch.setattr(module,'get_all_records',db.get_all_records)
    monkeypatch.setattr(module,'_gallery_store',lambda:GalleryStore(path))
    monkeypatch.setattr('src.ai_generator.Anthropic',lambda:pytest.fail('Browsing or retrieving called AI'))
    monkeypatch.setattr('requests.sessions.Session.send',lambda *a,**kw:pytest.fail('Network call'))
    module.app.config.update(TESTING=True)
    def client(role='admin'):
        result=module.app.test_client()
        with result.session_transaction() as session:
            session['user']={'preferred_username':role+'@example.test'}
            session['_csrf_token']='synthetic'
        return result
    return dict(root=tmp_path/'images',db=db,path=path,client=client)


def asset(world,width=3200,height=1800):
    out=BytesIO()
    Image.new('RGB',(width,height),(35,82,123)).save(out,format='JPEG',quality=92)
    source=out.getvalue()
    variants=generate_web_derivatives(source)
    slug='photo-'+str(width)
    location='Community/'+slug+'.webp'
    metadata={'slug':slug,'qualityTier':variants['original']['qualityTier'],
              'rights':{'source':'Internal','approvedChannels':['web'],'expiration':'perpetual',
                        'verification':{'status':'verified','evidence':'Synthetic local acceptance',
                                        'verifiedBy':'synthetic-reviewer','verifiedOn':'2026-12-12'}}}
    original='Community/'+slug+'.jpg'
    target=world['root']/'High-Res'/original
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_bytes(source)
    metadata['original']={'location':original,'format':'JPEG','width':width,'height':height,'fileSize':len(source)}
    for key,area,png_area in [('standard','WebP','PNG'),('hero','Hero','Hero-PNG')]:
        variant=variants[key]
        if variant is None: continue
        target=world['root']/area/location
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(variant['bytes'])
        png_loc='Community/'+slug+'.png'
        png=variants[key+'_png']
        target=world['root']/png_area/png_loc
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(png["bytes"])
        metadata[key]={k:v for k,v in variant.items() if k!='bytes'}
        metadata[key].update(location=location,png={'location':png_loc,'fileSize':len(png['bytes'])})
    write_metadata(metadata,storage_mode='local',image_folder=str(world['root']))
    record=world['db'].create_record(slug+'.webp',location=location,slug=slug,status='approved')
    return dict(slug=slug,source=source,location=location,record=record)


def test_all_five_renditions_match_across_web_and_two_mcp_clients(world):
    item=asset(world)
    staff=world['client']('staff')
    choices=staff.get('/api/image/variations',query_string={'path':item['location']})
    assert choices.status_code==200
    results=[]
    for variant in choices.json['variations']:
        for choice in variant['downloads']:
            response=staff.get(choice['url'])
            assert response.status_code==200
            assert 'attachment' in response.headers['Content-Disposition']
            with Image.open(BytesIO(response.data)) as image:
                assert image.size==(variant['width'],variant['height'])
                assert image.width<=3200
                assert image.format=={'WEBP':'WEBP','PNG':'PNG','JPG':'JPEG'}[choice['label']]
            params=parse_qs(urlparse(choice['url']).query)
            for _ in range(2):
                pete=world['client']('staff')
                result=pete.get('/api/mcp/asset',query_string={'area':params['area'][0],'path':params['path'][0],'key':'end-to-end-fixture'})
                assert result.status_code==200
                assert hashlib.sha256(result.data).digest()==hashlib.sha256(response.data).digest()
            results.append((variant['key'],choice['label']))
            if variant['key']=='original':
                assert hashlib.sha256(response.data).digest()==hashlib.sha256(item['source']).digest()
    assert set(results)=={('standard','WEBP'),('standard','PNG'),('hero','WEBP'),('hero','PNG'),('original','JPG')}
    assert staff.get('/api/images').json['images'][0]['id']==item['record']['id']


def test_small_original_has_no_hero_and_never_upscales(world):
    item=asset(world,800,450)
    client=world['client']('staff')
    choices=client.get('/api/image/variations',query_string={'path':item['location']}).json['variations']
    assert {v['key'] for v in choices}=={'standard','original'}
    for variant in choices:
        for choice in variant['downloads']:
            response=client.get(choice['url'])
            assert response.status_code==200
            with Image.open(BytesIO(response.data)) as decoded:
                assert decoded.size==(800,450)


def test_two_clients_exact_picks_stale_approval_and_restart(world):
    first,second=world['client'](),world['client']()
    result=first.post('/api/mcp/preview/session',headers=SECRET,json={'article_title':'Example','shortlisted':[{'id':'missing'},{'id':'A','title':'A','download_url':'https://images.pexels.com/a'},{'id':'B','title':'B','download_url':'https://images.pexels.com/b'}]})
    base='/api/mcp/preview/'+result.json['token']
    state=first.get(base+'/selection').json
    chosen=state['candidates'][1]['candidate_id']
    saved=first.post(base+'/picks',json={'candidate_ids':[chosen],'version':1})
    assert saved.status_code==200 and saved.json['selected'][0]['id']=='A'
    approval=first.post(base+'/approve',headers=ORIGIN,json={'candidate_ids':[chosen],'version':2}).json['approval']
    changed=second.post(base+'/picks',json={'candidate_ids':[state['candidates'][2]['candidate_id']],'version':2})
    assert changed.status_code==200
    denied=first.post(base+'/catalog',headers=ORIGIN,json={'approval_id':approval['id']})
    assert denied.status_code==403
    # New store instance simulates a worker losing all in-memory state.
    restarted=GalleryStore(world['path']).get(result.json['token'])
    assert restarted['selected_ids']==changed.json['selected_ids']
    assert second.get(base+'/selection').json['selected'][0]['id']=='B'
    assert not restarted['receipt']


def test_review_approval_and_rights_are_separate_state(world):
    item=asset(world)
    client=world['client']()
    before=client.get('/api/images').json['images'][0]
    write_rights(item['slug'],{'approvedChannels':['web','print']},force=True,storage_mode='local',image_folder=str(world['root']))
    after=client.get('/api/images').json['images'][0]
    assert before['status']==after['status']=='approved'
    assert before['id']==after['id']
    # Rights updates do not silently approve or replace catalog records.
    info=client.get('/api/image/variations',query_string={'path':item['location']}).json
    assert info['rights']


def test_expired_rights_prevent_existing_byte_delivery(world):
    item=asset(world)
    client=world['client']('staff')
    write_rights(item['slug'],{'expiration':'2020-01-01'},force=True,storage_mode='local',image_folder=str(world['root']))
    assert client.get('/image/download',query_string={'area':'WebP','path':item['location'],'download':'1'}).status_code==403
    assert client.get('/api/mcp/asset',query_string={'area':'WebP','path':item['location'],'key':'end-to-end-fixture'}).status_code==403


def shared_world(world,tmp_path,monkeypatch):
    import base64
    from manager.service import Manager
    from manager.web_catalog import ManagerCatalog
    manager=Manager(tmp_path/'shared-manager')
    output=BytesIO()
    Image.new('RGB',(3200,1800),'darkblue').save(output,format='JPEG',quality=92)
    raw=output.getvalue()
    scanned=manager.scan([{'name':'Meeting.jpg','content':base64.b64encode(raw).decode()}])
    preview=manager.preview(scanned,[scanned['items'][0]['key']])
    job=manager.execute(preview['plan'],preview['approval'],True)
    image_id=job['results'][0]['id']
    manager.review(image_id,1,'approved')
    preview=manager.maintenance_preview('rights',[image_id],{'rights':'web','evidence':'Synthetic release for local acceptance'})
    manager.maintenance_execute(preview['plan'],preview['approval'],True)
    catalog=ManagerCatalog(manager,world['root'])
    catalog.materialize()
    monkeypatch.setattr(module,'get_client',lambda:catalog)
    monkeypatch.setattr(module,'LocalClient',lambda:catalog)
    monkeypatch.setattr(module,'get_all_records',catalog.get_all_records)
    return manager,catalog,image_id,raw


def test_manager_and_web_share_identity_and_five_exact_renditions(world,tmp_path,monkeypatch):
    manager,catalog,image_id,raw=shared_world(world,tmp_path,monkeypatch)
    staff=world['client']('staff')
    found=staff.get('/api/images').json['images']
    assert found[0]['id']==manager.assets()[0]['id']==image_id
    record=found[0]
    variants=staff.get('/api/image/variations',query_string={'path':record['location']}).json['variations']
    observed=[]
    for variant in variants:
        for choice in variant['downloads']:
            web=staff.get(choice['url'])
            assert web.status_code==200
            params=parse_qs(urlparse(choice['url']).query)
            for client_name in ('client-one','client-two'):
                api=world['client'](client_name).get('/api/mcp/asset',query_string={'area':params['area'][0],'path':params['path'][0],'key':'end-to-end-fixture'})
                assert api.status_code==200
                assert hashlib.sha256(api.data).digest()==hashlib.sha256(web.data).digest()
            with Image.open(BytesIO(web.data)) as decoded:
                assert decoded.size==(variant['width'],variant['height'])
                assert decoded.format=={'PNG':'PNG','WEBP':'WEBP','JPG':'JPEG'}[choice['label']]
                assert decoded.width<=3200
            if variant['key']=='original': assert web.data==raw
            observed.append((variant['key'],choice['label']))
    assert set(observed)=={('standard','WEBP'),('standard','PNG'),('hero','WEBP'),('hero','PNG'),('original','JPG')}


def test_shared_rights_change_revokes_delivery_and_invalidates_prior_review(world,tmp_path,monkeypatch):
    manager,catalog,image_id,_=shared_world(world,tmp_path,monkeypatch)
    admin=world['client']()
    old=admin.get('/api/images').json['images'][0]
    preview=manager.maintenance_preview('rights',[image_id],{'rights':'needs-review','evidence':'Synthetic prior release withdrawn'})
    manager.maintenance_execute(preview['plan'],preview['approval'],True)
    unchanged=admin.get('/api/images').json['images'][0]
    assert old['status']==unchanged['status']=='approved'
    assert unchanged['version']!=old['version']
    stale=admin.patch('/api/image-status',headers=ORIGIN,json={'id':image_id,'status':'approved','expected_status':'approved','expected_version':old['version']})
    assert stale.status_code==409
    staff=world['client']('staff')
    query={'area':'WebP','path':old['location'],'download':'1'}
    assert staff.get('/image/download',query_string=query).status_code==403
    for name in ('client-one','client-two'):
        query={'area':'WebP','path':old['location'],'key':'end-to-end-fixture'}
        assert world['client'](name).get('/api/mcp/asset',query_string=query).status_code==403


def test_gallery_rechecks_source_versions_and_permissions_before_action(world,tmp_path,monkeypatch):
    manager,catalog,image_id,_=shared_world(world,tmp_path,monkeypatch)
    admin=world['client']()
    record=admin.get('/api/images').json['images'][0]
    response=admin.post('/api/mcp/preview/session',headers=SECRET,json={'article_title':'Library photo','shortlisted':[{'id':image_id,'type':'internal','library':'internal','location':record['location'],'title':'Meeting'}]})
    base='/api/mcp/preview/'+response.json['token']
    state=admin.get(base+'/selection').json
    candidate_id=state['candidates'][0]['candidate_id']
    assert admin.post(base+'/picks',json={'candidate_ids':[candidate_id],'version':1}).status_code==200
    approved=admin.post(base+'/approve',headers=ORIGIN,json={'candidate_ids':[candidate_id],'version':2})
    assert approved.status_code==200
    preview=manager.maintenance_preview('rights',[image_id],{'rights':'needs-review','evidence':'Synthetic release revoked'})
    manager.maintenance_execute(preview['plan'],preview['approval'],True)
    assert admin.post(base+'/approve',headers=ORIGIN,json={'candidate_ids':[candidate_id],'version':2}).status_code==409
    assert admin.post(base+'/catalog',headers=ORIGIN,json={'approval_id':approved.json['approval']['id']}).status_code==409
    assert admin.get(base+'/selection').json['receipt']=={}
    assert admin.get(base+'/image',query_string={'path':record['location']}).status_code==403


@pytest.mark.parametrize('rights,expected',[('web',200),('web-and-print',200),('needs-review',403)])
def test_requested_channel_matches_both_permitted_rights_choices(world,tmp_path,monkeypatch,rights,expected):
    manager,catalog,image_id,_=shared_world(world,tmp_path,monkeypatch)
    preview=manager.maintenance_preview('rights',[image_id],{'rights':rights,'evidence':'Synthetic permission decision'})
    manager.maintenance_execute(preview['plan'],preview['approval'],True)
    record=catalog.get_all_records()[0]
    response=world['client']('staff').get('/image/download',query_string={'area':'WebP','path':record['fields']['Location'],'download':'1'})
    assert response.status_code==expected
