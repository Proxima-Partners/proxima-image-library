import pytest
from src.gallery_workflow import GalleryStore, GalleryConflict


def candidates():
    return [dict(id='missing', library='pexels'), dict(id='A', download_url='https://stock.test/a', title='A'), dict(id='B', download_url='https://stock.test/b', title='B'), dict(id='local', type='internal', location='a.webp')]


def setup(tmp_path):
    store = GalleryStore(tmp_path/'galleries.json')
    session = store.create(candidates(), 'Example')
    ids = [item['candidate_id'] for item in session['candidates']]
    return store, session['token'], ids


def test_identity_survives_unavailable_candidate_and_new_process(tmp_path):
    store, token, ids = setup(tmp_path)
    saved = store.save_selection(token, [ids[1]], 1)
    loaded = GalleryStore(store.path).get(token)
    assert loaded == saved
    selected = next(i for i in loaded['candidates'] if i['candidate_id'] in loaded['selected_ids'])
    assert selected['id'] == 'A'
    assert loaded['receipt'] == {}
    assert store.path.stat().st_mode & 0o777 == 0o600


def test_stale_approval_rejected_and_selection_never_calls_writer(tmp_path):
    store, token, ids = setup(tmp_path)
    store.save_selection(token, [ids[1]], 1)
    with pytest.raises(GalleryConflict):
        store.approve(token, [ids[1]], 1, 'admin')
    with pytest.raises(GalleryConflict):
        store.approve(token, [ids[2]], 2, 'admin')
    approval = store.approve(token, [ids[1]], 2, 'admin')
    with pytest.raises(PermissionError):
        store.execute(token, approval['id'], 'other-admin', lambda *_: pytest.fail())
    store.save_selection(token, [ids[2]], 2)
    with pytest.raises(PermissionError):
        store.execute(token, approval['id'], 'admin', lambda *_: pytest.fail())


def test_completed_and_unknown_never_replayed(tmp_path):
    store, token, ids = setup(tmp_path)
    store.save_selection(token, [ids[1],ids[2],ids[3]], 1)
    approval = store.approve(token, [ids[1],ids[2],ids[3]], 2, 'admin')
    called = []
    def writer(item, operation):
        called.append((item['id'], operation))
        if item['id'] == 'B':
            raise ConnectionError('saved but response lost')
        return {'status':'added', 'record_id':'one'}
    result = store.execute(token, approval['id'], 'admin', writer)
    assert [r['status'] for r in result['receipt'].values()] == ['added','unknown','already_present']
    store.execute(token, approval['id'], 'admin', writer)
    assert len(called) == 2
    with pytest.raises(GalleryConflict):
        store.retry_failed(token,[ids[2]])


def test_confirmed_failure_can_retry_after_new_approval(tmp_path):
    store,token,ids=setup(tmp_path)
    store.save_selection(token,[ids[1]],1)
    approved=store.approve(token,[ids[1]],2,'admin')
    store.execute(token,approved['id'],'admin',lambda *_:{'status':'failed'})
    saved=store.retry_failed(token,[ids[1]])
    with pytest.raises(PermissionError):
        store.execute(token,approved['id'],'admin',lambda *_:pytest.fail())
    approved=store.approve(token,[ids[1]],saved['version'],'admin')
    assert store.execute(token,approved['id'],'admin',lambda *_:{'status':'added'})['receipt'][ids[1]]['status']=='added'


def test_expiry_and_invalid_ids(tmp_path):
    clock=[1]
    store=GalleryStore(tmp_path/'g.json',ttl=10,clock=lambda:clock[0])
    session=store.create(candidates())
    with pytest.raises(GalleryConflict):
        store.save_selection(session['token'],['not-in-gallery'],1)
    clock[0]=11
    with pytest.raises(KeyError):
        store.get(session['token'])


def test_read_does_not_rewrite_and_invalid_candidates(tmp_path):
    store,token,_=setup(tmp_path)
    before=store.path.stat().st_mtime_ns
    store.get(token)
    assert store.path.stat().st_mtime_ns==before
    for bad in ([],{},[None],[{}]):
        with pytest.raises(GalleryConflict): store.create(bad)


def test_interrupted_writer_stays_unknown_across_instances(tmp_path):
    store,token,ids=setup(tmp_path)
    store.save_selection(token,[ids[1]],1)
    approval=store.approve(token,[ids[1]],2,'admin')
    def interrupted(*_): raise SystemExit('process stops')
    with pytest.raises(SystemExit): store.execute(token,approval['id'],'admin',interrupted)
    restarted=GalleryStore(store.path)
    assert restarted.execute(token,approval['id'],'admin',lambda *_:pytest.fail())['receipt'][ids[1]]['status']=='unknown'
    with pytest.raises(GalleryConflict): restarted.approve(token,[ids[1]],2,'admin')


def test_reopen_retains_picks_and_invalidates_approval(tmp_path):
    now=[0]
    store=GalleryStore(tmp_path/'picks.json',ttl=5,clock=lambda:now[0])
    initial=store.create(candidates())
    token=initial['token']
    ids=[initial['candidates'][1]['candidate_id']]
    store.save_selection(token,ids,1)
    old=store.approve(token,ids,2,'admin')
    now[0]=6
    reopened=store.reopen(token)
    assert reopened['selected_ids']==ids and reopened['approval'] is None
    with pytest.raises(PermissionError): store.execute(token,old['id'],'admin',lambda *_:pytest.fail())


def test_two_client_executors_reserve_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    store,token,ids=setup(tmp_path)
    store.save_selection(token,[ids[1]],1)
    approval=store.approve(token,[ids[1]],2,'admin')
    entered, finish = Event(), Event()
    called=[]
    def writer(item, operation):
        called.append(operation)
        entered.set()
        assert finish.wait(3)
        return {'status':'added'}
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(store.execute,token,approval['id'],'admin',writer)
        assert entered.wait(3)
        other=GalleryStore(store.path)
        second=pool.submit(other.execute,token,approval['id'],'admin',lambda *_:pytest.fail('repeated write'))
        assert second.result()['receipt'][ids[1]]['status']=='unknown'
        finish.set()
        assert first.result()['receipt'][ids[1]]['status']=='added'
    assert len(called)==1
