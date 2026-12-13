import base64
import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
import pytest
from manager.service import Manager, Conflict
from manager.app import create_app


def image(name, color):
    data = io.BytesIO();Image.new('RGB', (30, 20), color).save(data, 'PNG')
    return {'name': name, 'content': base64.b64encode(data.getvalue()).decode()}


@pytest.fixture
def manager(tmp_path):
    m = Manager(tmp_path);m.seed();return m


def prepare(manager, files=None):
    scan = manager.scan(files or [image('A.png','red'), image('B.png','blue'), image('C.png','green')])
    p = manager.preview(scan, [a['key'] for a in scan['items']])
    return manager.execute(p['plan'], p['approval'], True, start=False)


def test_active_cancellation_is_confirmed_only_after_safe_boundary(manager):
    job = prepare(manager)
    boundary, continue_work = threading.Event(), threading.Event()
    def wait_at_boundary(job_id, count):
        if count == 1:
            boundary.set();assert continue_work.wait(5)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(manager.resume, job['id'], on_boundary=wait_at_boundary)
        assert boundary.wait(5)
        assert manager.job(job['id'])['status'] == 'running'
        requested = manager.cancel(job['id'])
        assert requested['status'] == 'cancel-requested'
        assert requested['cancel_requested']
        assert len(requested['results']) == 1
        with pytest.raises(Conflict, match='already running'):
            manager.resume(job['id'])
        continue_work.set()
        stopped = future.result(5)
    assert stopped['status'] == 'cancelled'
    assert stopped['remaining'] == 2
    assert len(manager.assets()) == 3
    reopened = Manager(manager.root)
    assert reopened.job(job['id'])['status'] == 'cancelled'
    resumed = reopened.resume(job['id'])
    assert resumed['status'] == 'complete'
    assert resumed['cancel_requested'] is False
    assert len(resumed['results']) == 3
    assert len(manager.assets()) == 5
    assert reopened.resume(job['id']) == resumed
    assert manager.cancel(job['id']) == resumed


def test_paused_cancellation_and_reopen_leave_untouched_files_waiting(manager):
    job = prepare(manager)
    stopped = manager.cancel(job['id'])
    assert stopped['status'] == 'cancelled'
    assert stopped['remaining'] == 3
    assert stopped['results'] == []
    assert len(manager.assets()) == 2
    resumed = Manager(manager.root).resume(job['id'], pause_after=1)
    assert resumed['status'] == 'paused'
    assert resumed['remaining'] == 2
    assert len(manager.assets()) == 3


def test_interrupted_runner_keeps_committed_receipt_and_can_resume(manager):
    job = prepare(manager)
    def disconnect(job_id, count):
        raise ConnectionError('Synthetic coordinator interruption')
    with pytest.raises(ConnectionError):
        manager.resume(job['id'], on_boundary=disconnect)
    reopened = Manager(manager.root)
    receipt = reopened.job(job['id'])
    assert receipt['status'] == 'paused'
    assert len(receipt['results']) == 1
    assert receipt['remaining'] == 2
    completed = reopened.resume(job['id'])
    assert completed['results'][0] == receipt['results'][0]
    assert len(reopened.assets()) == 5


def test_expired_owner_can_be_reclaimed_and_old_owner_cannot_write(manager, monkeypatch):
    job = prepare(manager)
    boundary, continue_work = threading.Event(), threading.Event()
    now = time.time()
    def wait_at_boundary(job_id, count):
        if count == 1:
            boundary.set();assert continue_work.wait(5)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(manager.resume, job['id'], on_boundary=wait_at_boundary)
        assert boundary.wait(5)
        monkeypatch.setattr(time, 'time', lambda: now + 60)
        complete = Manager(manager.root).resume(job['id'])
        assert complete['status'] == 'complete'
        continue_work.set()
        with pytest.raises(Conflict, match='Another runner'):
            future.result(5)
    assert len(manager.assets()) == 5
    assert len(manager.job(job['id'])['results']) == 3


class FakeAnalysis:
    def __init__(self, value='CATEGORY: Community\nALT: Volunteers share a meal together.\nTAGS: community, outdoors'):
        self.value=value;self.calls=[]
    def complete(self, **kwargs):
        self.calls.append(kwargs)
        return self.value


def test_missing_only_metadata_generation_is_read_only_and_exactly_approved(manager):
    adapter = FakeAnalysis();manager.analysis_adapter = adapter
    assets = manager.records();ids = [a['id'] for a in assets]
    p = manager.maintenance_preview('metadata', [ids[0]], {'alt': 'Keep the reviewed description.'})
    manager.maintenance_execute(p['plan'], p['approval'], True)
    before = {p.name:p.read_bytes() for p in manager.root.iterdir()}
    generated = manager.metadata_regeneration_preview(ids, missing_only=True)
    assert before == {p.name:p.read_bytes() for p in manager.root.iterdir()}
    assert len(adapter.calls) == 2
    assert all('https://' not in call['model'] for call in adapter.calls)
    assert json.loads(adapter.calls[0]['prompt'])['vocabulary'] == manager.settings()['vocabulary']
    assert generated['plan']['rows'][0]['after']['alt'] == 'Keep the reviewed description.'
    manager.maintenance_execute(generated['plan'], generated['approval'], True)
    assert manager.meta(ids[0])['alt'] == 'Keep the reviewed description.'
    assert manager.meta(ids[1])['alt'] == 'Volunteers share a meal together.'
    assert manager.meta(ids[1])['tags'] == ['Community','Outdoors']
    adapter.calls.clear()
    nothing = manager.metadata_regeneration_preview(ids, missing_only=True)
    assert nothing['plan'] is None
    assert adapter.calls == []
    assert nothing['skipped'] == ids


def test_regeneration_rejects_unknown_vocabulary_and_conflicts(manager):
    manager.analysis_adapter = FakeAnalysis('ALT: Valid description.\nTAGS: Unapproved')
    before = manager.records();ids = [a['id'] for a in before]
    with pytest.raises(ValueError, match='approved vocabulary'):
        manager.metadata_regeneration_preview(ids)
    assert manager.records() == before
    manager.analysis_adapter = FakeAnalysis()
    generated = manager.metadata_regeneration_preview(ids)
    manager.review(ids[0], before[0]['version'], 'archived')
    with pytest.raises(Conflict):
        manager.maintenance_execute(generated['plan'], generated['approval'], True)


def test_category_only_generation_and_adapter_outage_are_safe(manager):
    ids = [a['id'] for a in manager.assets()]
    manager.analysis_adapter = FakeAnalysis('CATEGORY: Locations')
    generated = manager.metadata_regeneration_preview(ids, fields=['category'], missing_only=False)
    manager.maintenance_execute(generated['plan'], generated['approval'], True)
    assert all(a['metadata']['category']=='Locations' for a in manager.records())
    manager.analysis_adapter = FakeAnalysis('CATEGORY: Other')
    with pytest.raises(ValueError, match='category'):
        manager.metadata_regeneration_preview(ids, fields=['category'], missing_only=False)
    class Down:
        def complete(self,**kwargs):raise RuntimeError('Synthetic unavailable provider')
    manager.analysis_adapter = Down()
    before = manager.records()
    with pytest.raises(ValueError, match='adapter failed'):
        manager.metadata_regeneration_preview(ids)
    assert manager.records() == before


def test_cancel_and_analysis_api_require_csrf_and_keep_live_access_disabled(tmp_path):
    app=create_app(tmp_path,analysis_adapter=FakeAnalysis());app.config['TESTING']=True
    client=app.test_client();client.get('/')
    with client.session_transaction() as session:headers={'X-Manager-CSRF':session['csrf']}
    manager=app.extensions['manager'];job=prepare(manager)
    assert client.post('/api/jobs/'+job['id']+'/cancel',json={}).status_code==403
    result=client.post('/api/jobs/'+job['id']+'/cancel',json={},headers=headers)
    assert result.json['status']=='cancelled'
    generated=client.post('/api/analysis/preview',json={'ids':[manager.assets()[0]['id']]},headers=headers)
    assert generated.status_code==200
    assert generated.json['plan']['analysis']['simulated']
    assert len(manager.assets())==2
    assert client.post('/api/analysis/preview',json=[],headers=headers).status_code==400


def test_background_api_exposes_request_then_confirmed_stop(tmp_path, monkeypatch):
    app=create_app(tmp_path);app.config['TESTING']=True
    client=app.test_client();client.get('/')
    with client.session_transaction() as session:headers={'X-Manager-CSRF':session['csrf']}
    manager=app.extensions['manager']
    files=[image('First.png','red'),image('Second.png','blue')]
    scan=manager.scan(files);proposal=manager.preview(scan,['0','1'])
    original_resume=manager.resume
    boundary,release,finished=threading.Event(),threading.Event(),threading.Event()
    def pause_at_boundary(job_id,count):
        if count==1:
            boundary.set();assert release.wait(5)
    def worker(job_id):
        try:return original_resume(job_id,on_boundary=pause_at_boundary)
        finally:finished.set()
    monkeypatch.setattr(manager,'resume',worker)
    started=client.post('/api/execute',json={**proposal,'confirm':True,'background':True},headers=headers)
    assert started.status_code==200
    assert boundary.wait(5)
    job_id=started.json['id']
    requested=client.post('/api/jobs/'+job_id+'/cancel',json={},headers=headers)
    assert requested.json['status']=='cancel-requested'
    assert requested.json['remaining']==1
    release.set();assert finished.wait(5)
    outcome=client.get('/api/jobs/'+job_id).json
    assert outcome['status']=='cancelled'
    assert len(outcome['results'])==1
    assert len(manager.assets())==3
    assert client.post('/api/jobs/'+job_id+'/resume',json={},headers=headers).json['status']=='complete'
    assert len(manager.assets())==4
