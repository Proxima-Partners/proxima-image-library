import base64
import hashlib
import io
import json
import time
import pytest
from PIL import Image
from manager.service import Manager, Conflict
from manager.maintenance import proof
from manager.app import create_app


@pytest.fixture
def manager(tmp_path):
    manager = Manager(tmp_path)
    manager.seed()
    return manager


def action(manager, kind, ids=None, options=None):
    return manager.maintenance_preview(kind, ids or [manager.assets()[0]['id']], options)


def apply(manager, preview):
    return manager.maintenance_execute(preview['plan'], preview['approval'], True)


def test_preview_is_zero_write_and_includes_exact_before_after(manager):
    before = {p.name: p.read_bytes() for p in manager.root.iterdir()}
    preview = action(manager, 'metadata', options={'alt': 'Volunteers at a shared meal', 'tags': ['Community']})
    assert preview['plan']['rows'][0]['after']['tags'] == ['Community']
    assert before == {p.name: p.read_bytes() for p in manager.root.iterdir()}


def test_metadata_and_vocabulary_are_explicit_and_idempotent(manager):
    ids = [r['id'] for r in manager.assets()]
    p = action(manager, 'vocabulary', ids, {'tags': ['New tag']})
    apply(manager, p)
    p = action(manager, 'metadata', ids, {'tags': ['New tag'], 'alt': 'A full description of this image.'})
    once = apply(manager, p)
    assert apply(manager, p) == once
    assert all(a['metadata']['tags'] == ['New tag'] for a in manager.records())
    assert all(a['version'] == 3 for a in manager.records())
    with pytest.raises(ValueError, match='vocabulary'):
        action(manager, 'metadata', ids, {'tags': ['Unapproved']})


def test_changed_or_expired_action_is_rejected(manager, monkeypatch):
    p = action(manager, 'queue')
    p['plan']['rows'][0]['after']['queue'] = False
    with pytest.raises(ValueError, match='selection changed'):
        apply(manager, p)
    p = action(manager, 'queue')
    monkeypatch.setattr(time, 'time', lambda: p['plan']['expires'] + 1)
    with pytest.raises(Conflict, match='expired'):
        apply(manager, p)


def test_stale_record_or_catalog_does_not_change_another_record(manager):
    ids = [a['id'] for a in manager.assets()]
    p = action(manager, 'moderate', ids, {'status': 'archived'})
    manager.review(ids[0], 1, 'pending-review')
    with pytest.raises(Conflict):
        apply(manager, p)
    assert manager.assets()[1]['status'] == 'approved'


def test_tampering_without_generation_change_still_rejects(manager):
    p = action(manager, 'queue')
    image_id = p['plan']['rows'][0]['id']
    with manager.connect() as con:
        con.execute('UPDATE assets SET name=? WHERE id=?', ('changed.png', image_id))
    with pytest.raises(Conflict):
        apply(manager, p)


def test_explicit_confirmation_and_batch_limit(manager):
    p = action(manager, 'queue')
    with pytest.raises(ValueError, match='Confirm'):
        manager.maintenance_execute(p['plan'], p['approval'])
    manager.save_settings(1, 24)
    with pytest.raises(ValueError, match='batch'):
        action(manager, 'queue', [r['id'] for r in manager.assets()])
    assert manager.settings()['guards']['preview_required'] is True
    assert manager.settings()['guards']['checkpoint_required'] is True
    assert manager.settings()['scheduling'] == 'on-demand'


def test_normalization_uses_shared_category_rules(manager):
    image_id = manager.assets()[0]['id']
    metadata = manager.meta(image_id)
    metadata['category'] = 'community'
    with manager.connect() as con:
        con.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', (image_id, json.dumps(metadata)))
    apply(manager, action(manager, 'normalize'))
    assert manager.meta(image_id)['category'] == 'Community'


def test_queue_reset_and_moderation(manager):
    image_id = manager.assets()[0]['id']
    apply(manager, action(manager, 'moderate', options={'status': 'rejected'}))
    assert manager.assets()[0]['status'] == 'rejected'
    apply(manager, action(manager, 'queue'))
    assert manager.assets()[0]['status'] == 'pending-review'
    assert manager.meta(image_id)['queue'] is True
    apply(manager, action(manager, 'moderate', options={'status': 'approved'}))
    apply(manager, action(manager, 'reset'))
    assert manager.assets()[0]['status'] == 'pending-review'


def test_rights_change_requires_evidence(manager):
    with pytest.raises(ValueError, match='evidence'):
        action(manager, 'rights', options={'rights': 'web-and-print'})
    p = action(manager, 'rights', options={'rights': 'web-and-print', 'evidence': 'Synthetic release ref 001'})
    apply(manager, p)
    a = manager.assets()[0]
    assert a['rights'] == 'web-and-print'
    assert manager.meta(a['id'])['rights_evidence'] == 'Synthetic release ref 001'


def test_small_original_derivatives_no_upscale_and_png_webp(manager):
    a = manager.assets()[0]
    original = a['content']
    apply(manager, action(manager, 'derivatives'))
    files = manager.meta(a['id'])['renditions']
    assert set(files) == {'standard.webp', 'standard.png'}
    for name, info in files.items():
        raw = base64.b64decode(info['content'])
        with Image.open(io.BytesIO(raw)) as im:
            assert im.size == (120, 80)
            assert im.format == info['format']
        assert hashlib.sha256(raw).hexdigest() == info['digest']
    assert manager.assets()[0]['content'] == original


def test_hero_generation_and_thumbnail_repair(manager):
    a = manager.assets()[0]
    output = io.BytesIO()
    Image.new('RGBA', (2700, 1800), (30, 50, 70, 0)).save(output, 'PNG')
    raw = output.getvalue()
    with manager.connect() as con:
        con.execute('UPDATE assets SET digest=?,content=? WHERE id=?',
                    (hashlib.sha256(raw).hexdigest(), base64.b64encode(raw).decode(), a['id']))
    apply(manager, action(manager, 'derivatives'))
    apply(manager, action(manager, 'thumbnail'))
    m = manager.meta(a['id'])
    assert m['renditions']['hero.png']['width'] == 2560
    assert m['renditions']['standard.webp']['width'] == 1600
    assert m['renditions']['thumbnail.png']['width'] == 240
    assert m['thumbnail'] == 'thumbnail.png'
    with Image.open(io.BytesIO(base64.b64decode(m['renditions']['hero.png']['content']))) as im:
        assert im.mode == 'RGBA'
        assert im.getpixel((0, 0))[3] == 0


def test_quarantine_requires_status_and_complete_recovery_proof(manager):
    with pytest.raises(ValueError, match='Archive'):
        action(manager, 'quarantine')
    image_id = manager.assets()[0]['id']
    apply(manager, action(manager, 'moderate', options={'status': 'archived'}))
    original = next(a for a in manager.records() if a['id'] == image_id)
    receipt = apply(manager, action(manager, 'quarantine', [image_id]))
    assert len(manager.assets()) == 1
    assert manager.quarantine_records()[0]['recoverable']
    checkpoint = manager.restore_copy(receipt['checkpoint'])
    assert checkpoint['original_checksums_verified'] == 2
    assert checkpoint['catalog_verified']
    assert checkpoint['temporary_recovery_removed']
    assert any(r['id'] == image_id for r in checkpoint['records'])
    p = action(manager, 'restore', [image_id])
    apply(manager, p)
    restored = next(a for a in manager.records() if a['id'] == image_id)
    assert restored['content'] == original['content']
    assert restored['metadata'] == original['metadata']
    assert restored['version'] == original['version'] + 1
    assert manager.quarantine_records() == []
    assert apply(manager, p)['status'] == 'complete'


def test_corrupt_original_and_checkpoint_block_quarantine_restore(manager):
    image_id = manager.assets()[0]['id']
    manager.review(image_id, 1, 'archived')
    key = manager.snapshot()
    with manager.connect() as con:
        con.execute('UPDATE assets SET content=? WHERE id=?', ('aW52YWxpZA==', image_id))
    with pytest.raises(ValueError, match='proof'):
        action(manager, 'quarantine', [image_id])
    assert any(i['kind'] == 'missing-or-invalid-original' for i in manager.integrity()['issues'])
    with manager.connect() as con:
        checkpoint = json.loads(con.execute('SELECT records FROM snapshots WHERE id=?', (key,)).fetchone()[0])
        checkpoint[0]['content'] = 'aW52YWxpZA=='
        con.execute('UPDATE snapshots SET records=? WHERE id=?', (json.dumps(checkpoint), key))
    with pytest.raises(ValueError, match='checksum'):
        manager.restore_copy(key)


def test_recorded_checks_are_on_demand_and_preserve_catalog(manager):
    before = manager.records()
    first = manager.integrity()
    assert first['complete']
    assert manager.check_history() == []
    result = manager.run_checks()
    assert result['run_id'] == manager.check_history()[0]['id']
    assert manager.records() == before
    assert manager.change_history() == []


def test_malformed_api_and_verified_mime(tmp_path):
    app = create_app(tmp_path)
    app.config['TESTING'] = True
    client = app.test_client()
    client.get('/')
    with client.session_transaction() as session:
        headers = {'X-Manager-CSRF': session['csrf']}
    for endpoint in ('scan', 'preview', 'execute', 'review', 'maintenance/preview', 'maintenance/execute', 'settings'):
        for invalid in ({}, [], None):
            r = client.post('/api/' + endpoint, data=json.dumps(invalid), content_type='application/json', headers=headers)
            assert r.status_code == 400, (endpoint, invalid, r.status_code)
    m = app.extensions['manager']
    a = m.assets()[0]
    b = io.BytesIO();Image.new('RGB', (20, 10), 'green').save(b, 'JPEG')
    with m.connect() as con:
        con.execute('UPDATE assets SET content=? WHERE id=?', (base64.b64encode(b.getvalue()).decode(), a['id']))
    r = client.get('/api/images/' + a['id'])
    assert r.mimetype == 'image/jpeg'


def test_guardrail_change_invalidates_pending_approval(manager):
    pending = action(manager, 'queue')
    manager.save_settings(1, 12)
    with pytest.raises(Conflict):
        apply(manager, pending)


def test_corrupt_rendition_and_unknown_age_are_reported(manager):
    a = manager.assets()[0]
    metadata = manager.meta(a['id'])
    metadata['created_at'] = None
    metadata['renditions'] = {'standard.png': {'content': 'invalid', 'digest': 'invalid'}}
    with manager.connect() as con:
        con.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', (a['id'], json.dumps(metadata)))
    issues = manager.integrity()['issues']
    assert any(i['kind'] == 'invalid-rendition' for i in issues)
    assert any(i['kind'] == 'unknown-age' for i in issues)
