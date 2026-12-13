"""Scoped synthetic maintenance using versioned previews and recoverable changes."""
import base64
import hashlib
import hmac
import io
import json
import secrets
import time
from copy import deepcopy
from pathlib import Path
from PIL import Image, ImageOps, ImageCms
from src.maintenance_helpers import canonical_category_name, build_integrity_scorecard
from manager.operations import Operations

ACTIONS = {'normalize', 'metadata', 'reset', 'moderate', 'derivatives', 'thumbnail', 'queue',
           'rights', 'quarantine', 'restore', 'vocabulary', 'resolve_queue', 'merge'}


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def fingerprint(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def proof(asset):
    try:
        raw = base64.b64decode(asset['content'], validate=True)
        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
        return bool(raw) and hashlib.sha256(raw).hexdigest() == asset['digest']
    except Exception:
        return False


class Maintenance(Operations):
    def initialize_maintenance(self):
        with self.connect() as con:
            con.executescript('''
                CREATE TABLE IF NOT EXISTS metadata (id TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS changes (id TEXT PRIMARY KEY, action TEXT NOT NULL,
                    plan TEXT NOT NULL, receipt TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS quarantine (id TEXT PRIMARY KEY, envelope TEXT NOT NULL,
                    checksum TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, value TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS checks (id TEXT PRIMARY KEY, result TEXT NOT NULL, created REAL NOT NULL);
            ''')
            con.execute('INSERT OR IGNORE INTO config VALUES (?,?)', ('suggestions', '{}'))
            con.execute('INSERT OR IGNORE INTO config VALUES (?,?)', ('check_sets', '["health","integrity","aging"]'))
            con.execute('INSERT OR IGNORE INTO config VALUES (?,?)', ('vocabulary', '["Community", "Volunteers", "Outdoors"]'))
            con.execute('INSERT OR IGNORE INTO config VALUES (?,?)', ('guards', '{"max_batch":50,"preview_required":true,"checkpoint_required":true}'))
            con.execute('INSERT OR IGNORE INTO config VALUES (?,?)', ('checks_due_hours', '168'))

    def meta(self, image_id, con=None):
        if con is None:
            with self.connect() as db:
                return self.meta(image_id, db)
        row = con.execute('SELECT value FROM metadata WHERE id=?', (image_id,)).fetchone()
        return json.loads(row[0]) if row else {'category': 'Community', 'alt': '', 'tags': [],
                                             'source': 'Internal', 'created_at': None, 'queue': False,
                                             'renditions': {}, 'thumbnail': None}

    def records(self):
        return [dict(a, metadata=self.meta(a['id'])) for a in self.assets()]

    def quarantine_records(self):
        with self.connect() as con:
            return [dict(id=r['id'], name=json.loads(r['envelope'])['asset']['name'],
                         recoverable=proof(json.loads(r['envelope'])['asset']), created=r['created'])
                    for r in con.execute('SELECT * FROM quarantine ORDER BY created DESC')]

    def maintenance_preview(self, action, ids, options=None):
        if action not in ACTIONS:
            raise ValueError('Unknown maintenance action.')
        if not isinstance(ids, list) or not ids or any(not isinstance(i, str) for i in ids) or len(ids) != len(set(ids)):
            raise ValueError('Choose unique image IDs.')
        guards = json.loads(self.value('guards'))
        if len(ids) > guards['max_batch']:
            raise ValueError('The selected batch exceeds the configured limit.')
        options = options or {}
        if not isinstance(options, dict):
            raise ValueError('Options must be an object.')
        rows = []
        merge_assets = {a['id']: a for a in self.records()} if action == 'merge' else {}
        if action == 'merge' and (len(ids) < 2 or options.get('keeper') not in ids or any(i not in merge_assets for i in ids)):
            raise ValueError('Choose at least two images and one explicit keeper from that selection.')
        with self.connect() as con:
            for image_id in ids:
                if action == 'restore':
                    q = con.execute('SELECT * FROM quarantine WHERE id=?', (image_id,)).fetchone()
                    if q is None:
                        raise ValueError('Quarantined image not found.')
                    envelope = json.loads(q['envelope'])
                    if fingerprint(envelope) != q['checksum'] or not proof(envelope['asset']):
                        raise ValueError('Recovery proof failed. Restore is unavailable.')
                    if con.execute('SELECT 1 FROM assets WHERE id=?', (image_id,)).fetchone():
                        raise ValueError('Image ID is already present. Reconcile before restoring.')
                    rows.append({'id': image_id, 'before': {'quarantined': True}, 'after': {'restored': True},
                                 'expected': q['checksum']})
                    continue
                row = con.execute('SELECT * FROM assets WHERE id=?', (image_id,)).fetchone()
                if row is None:
                    raise ValueError('An image no longer exists. Refresh your selection.')
                asset, before = dict(row), self.meta(image_id, con)
                after = deepcopy(before)
                if action == 'normalize':
                    canonical = canonical_category_name(before.get('category', ''))
                    if not canonical:
                        raise ValueError('This category is unknown. Choose a recognized category before normalization.')
                    after['category'] = canonical
                elif action == 'metadata':
                    if 'alt' in options:
                        if not isinstance(options['alt'], str) or len(options['alt']) > 2000:
                            raise ValueError('Alt text must be at most 2,000 characters.')
                        after['alt'] = options['alt'].strip()
                    if 'tags' in options:
                        tags = options['tags']
                        if not isinstance(tags, list) or not all(isinstance(t, str) and 0 < len(t) <= 80 for t in tags):
                            raise ValueError('Choose valid tag names.')
                        vocabulary = json.loads(con.execute("SELECT value FROM config WHERE key='vocabulary'").fetchone()[0])
                        if any(t not in vocabulary for t in tags):
                            raise ValueError('Add proposed tags to the approved vocabulary first.')
                        after['tags'] = sorted(set(tags))
                    if 'alt' not in options and 'tags' not in options:
                        raise ValueError('Enter alt text or approved tags.')
                elif action in ('reset', 'moderate'):
                    status = 'pending-review' if action == 'reset' else options.get('status')
                    if status not in ('pending-review', 'approved', 'archived', 'rejected'):
                        raise ValueError('Choose a valid image status.')
                    after['review_status'] = status
                elif action in ('derivatives', 'thumbnail'):
                    if not proof(asset):
                        raise ValueError('Verified original bytes are required for processing.')
                    with Image.open(io.BytesIO(base64.b64decode(asset['content']))) as source:
                        oriented = ImageOps.exif_transpose(source)
                        width, height = oriented.size
                    after['planned_outputs'] = ['thumbnail'] if action == 'thumbnail' else ['standard.webp', 'standard.png'] + (['hero.webp', 'hero.png'] if width >= 2560 else [])
                    after['original_dimensions'] = [width, height]
                elif action == 'resolve_queue':
                    after['queue'] = False
                elif action == 'merge':
                    if not proof(asset):
                        raise ValueError('Verified original bytes are required before merging duplicates.')
                    keeper = options['keeper']
                    after['merge_keeper'] = keeper
                    if image_id != keeper:
                        after['quarantined'] = True
                    else:
                        after['tags'] = sorted(set(t for i in ids for t in merge_assets[i]['metadata'].get('tags', [])))
                        if not after.get('alt'):
                            after['alt'] = next((merge_assets[i]['metadata'].get('alt', '') for i in ids if merge_assets[i]['metadata'].get('alt')), '')
                        if len({merge_assets[i]['rights'] for i in ids}) > 1:
                            after['rights'] = 'needs-review'
                            after['rights_evidence'] = 'Conflicting duplicate rights retained for administrator review.'
                        after['merged_from'] = [i for i in ids if i != keeper]
                elif action == 'queue':
                    after['queue'] = True
                    if options.get('reset_review', True):
                        after['review_status'] = 'pending-review'
                elif action == 'rights':
                    if options.get('rights') not in ('web', 'web-and-print', 'needs-review'):
                        raise ValueError('Choose valid usage rights.')
                    if not isinstance(options.get('evidence'), str) or len(options['evidence'].strip()) < 8:
                        raise ValueError('Record supporting evidence before changing rights.')
                    after['rights'] = options['rights']
                    after['rights_evidence'] = options['evidence'].strip()
                elif action == 'quarantine':
                    if asset['status'] not in ('archived', 'rejected', 'ingested'):
                        raise ValueError('Archive or reject an image before quarantine.')
                    if not proof(asset):
                        raise ValueError('Both original bytes and record proof are required for quarantine.')
                    after['quarantined'] = True
                elif action == 'vocabulary':
                    tags = options.get('tags')
                    if not isinstance(tags, list) or not tags or not all(isinstance(t, str) and 0 < len(t) <= 80 for t in tags):
                        raise ValueError('Enter valid vocabulary tags.')
                    mode = options.get('mode', 'add')
                    if mode not in ('add', 'remove', 'suggest', 'promote', 'discard'):
                        raise ValueError('Choose a supported vocabulary action.')
                    if mode == 'remove':
                        affected = [a['id'] for a in self.records() if set(tags) & set(a['metadata'].get('tags', []))]
                        if any(i not in ids for i in affected):
                            raise ValueError('Select every image using these tags before removing them.')
                        after['tags'] = [t for t in before.get('tags', []) if t not in tags]
                    after['vocabulary_change'] = {'mode': mode, 'tags': sorted(set(tags))}
                rows.append({'id': image_id, 'name': asset['name'], 'version': asset['version'],
                             'before': before, 'after': after,
                             'expected': fingerprint({'asset': asset, 'meta': before})})
        plan = {'action': action, 'rows': rows, 'generation': self.value('generation'),
                'expires': int(time.time()) + 900, 'nonce': secrets.token_hex(12)}
        return {'plan': plan, 'approval': hmac.new(self.secret, encoded(plan).encode(), hashlib.sha256).hexdigest(),
                'summary': f'{len(rows)} exact records. {action}. Originals are retained.'}

    def maintenance_execute(self, plan, approval, confirm=False):
        from manager.service import Conflict
        if confirm is not True:
            raise ValueError('Confirm the exact maintenance preview first.')
        if not isinstance(plan, dict) or plan.get('action') not in ACTIONS:
            raise ValueError('Invalid maintenance plan.')
        expected = hmac.new(self.secret, encoded(plan).encode(), hashlib.sha256).hexdigest()
        if not isinstance(approval, str) or not hmac.compare_digest(approval, expected):
            raise ValueError('The maintenance selection changed. Preview again.')
        key = fingerprint(plan)
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            existing = con.execute('SELECT receipt FROM changes WHERE id=?', (key,)).fetchone()
            if existing:
                return json.loads(existing[0])
            if plan['expires'] < time.time():
                raise Conflict('Approval expired. Preview again.')
            if plan['generation'] != con.execute("SELECT value FROM config WHERE key='generation'").fetchone()[0]:
                raise Conflict('The catalog changed. Preview again.')
            action = plan['action']
            for row in plan['rows']:
                if action == 'restore':
                    q = con.execute('SELECT * FROM quarantine WHERE id=?', (row['id'],)).fetchone()
                    if not q or q['checksum'] != row['expected']:
                        raise Conflict('Recovery package changed.')
                    envelope = json.loads(q['envelope'])
                    if fingerprint(envelope) != q['checksum'] or not proof(envelope['asset']):
                        raise Conflict('Recovery proof failed.')
                    if con.execute('SELECT 1 FROM assets WHERE id=?', (row['id'],)).fetchone():
                        raise Conflict('The image is already present.')
                else:
                    asset = con.execute('SELECT * FROM assets WHERE id=?', (row['id'],)).fetchone()
                    if not asset or fingerprint({'asset': dict(asset), 'meta': self.meta(row['id'], con)}) != row['expected']:
                        raise Conflict('An image changed. Preview again.')
            # Save full originals and metadata BEFORE any mutation, within the same transaction.
            snapshot_id = secrets.token_hex(12)
            records = [dict(r, metadata=self.meta(r['id'], con)) for r in con.execute('SELECT * FROM assets')]
            con.execute('INSERT INTO snapshots VALUES (?,?,?)', (snapshot_id, json.dumps(records), time.time()))
            results = []
            for row in plan['rows']:
                image_id = row['id']
                if action == 'restore':
                    q = con.execute('SELECT * FROM quarantine WHERE id=?', (image_id,)).fetchone()
                    envelope = json.loads(q['envelope'])
                    a = envelope['asset']
                    con.execute('INSERT INTO assets VALUES (?,?,?,?,?,?,?)',
                                tuple(a[k] if k != 'version' else a[k] + 1 for k in ('id', 'name', 'digest', 'content', 'version', 'status', 'rights')))
                    con.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', (image_id, encoded(envelope['meta'])))
                    con.execute('DELETE FROM quarantine WHERE id=?', (image_id,))
                else:
                    a = dict(con.execute('SELECT * FROM assets WHERE id=?', (image_id,)).fetchone())
                    after = deepcopy(row['after'])
                    if action == 'quarantine' or (action == 'merge' and after.get('quarantined')):
                        envelope = {'asset': a, 'meta': self.meta(image_id, con)}
                        con.execute('INSERT INTO quarantine VALUES (?,?,?,?)', (image_id, encoded(envelope), fingerprint(envelope), time.time()))
                        con.execute('DELETE FROM assets WHERE id=?', (image_id,))
                        con.execute('DELETE FROM metadata WHERE id=?', (image_id,))
                    else:
                        if action in ('derivatives', 'thumbnail'):
                            after = self._processed_meta(a, after, action)
                        if action == 'vocabulary':
                            old = json.loads(con.execute("SELECT value FROM config WHERE key='vocabulary'").fetchone()[0])
                            change = after.pop('vocabulary_change')
                            mode, tags = change['mode'], change['tags']
                            suggestions = json.loads(con.execute("SELECT value FROM config WHERE key='suggestions'").fetchone()[0])
                            if mode in ('add', 'promote'):
                                old = sorted(set(old + tags))
                            elif mode == 'remove':
                                old = [tag for tag in old if tag not in tags]
                            for tag in tags:
                                if mode == 'suggest':
                                    suggestions[tag] = sorted(set(suggestions.get(tag, []) + [image_id]))
                                elif mode in ('promote', 'discard'):
                                    suggestions.pop(tag, None)
                            con.execute("UPDATE config SET value=? WHERE key='vocabulary'", (encoded(old),))
                            con.execute("UPDATE config SET value=? WHERE key='suggestions'", (encoded(suggestions),))
                        status = after.pop('review_status', a['status'])
                        rights = after.pop('rights', a['rights'])
                        after['updated_at'] = time.time()
                        con.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', (image_id, encoded(after)))
                        con.execute('UPDATE assets SET version=version+1,status=?,rights=? WHERE id=?', (status, rights, image_id))
                results.append({'id': image_id, 'status': action + ' complete'})
            con.execute("UPDATE config SET value=CAST(value AS INTEGER)+1 WHERE key='generation'")
            receipt = {'id': key, 'action': action, 'status': 'complete', 'results': results, 'checkpoint': snapshot_id}
            con.execute('INSERT INTO changes VALUES (?,?,?,?,?)', (key, action, encoded(plan), encoded(receipt), time.time()))
        return receipt

    def _processed_meta(self, asset, metadata, action):
        with Image.open(io.BytesIO(base64.b64decode(asset['content']))) as original:
            oriented = ImageOps.exif_transpose(original)
            has_alpha = oriented.mode in ('RGBA', 'LA') or ('transparency' in oriented.info)
            pixels = oriented.convert('RGBA' if has_alpha else 'RGB')
            profile = oriented.info.get('icc_profile')
            if profile:
                alpha = pixels.getchannel('A') if has_alpha else None
                try:
                    pixels = ImageCms.profileToProfile(pixels.convert('RGB'), ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile('sRGB'), outputMode='RGB')
                    if alpha is not None:
                        pixels.putalpha(alpha)
                except (ImageCms.PyCMSError, OSError, ValueError):
                    pixels = oriented.convert('RGBA' if has_alpha else 'RGB')
            outputs = dict(metadata.get('renditions', {}))
            sizes = [('thumbnail', 240)] if action == 'thumbnail' else [('standard', 1600)] + ([('hero', 2560)] if pixels.width >= 2560 else [])
            for name, width in sizes:
                w = min(pixels.width, width)
                h = round(pixels.height * w / pixels.width)
                resized = pixels.resize((w, h), Image.Resampling.LANCZOS) if (w, h) != pixels.size else pixels.copy()
                for fmt in (['PNG'] if name == 'thumbnail' else ['WEBP', 'PNG']):
                    stream = io.BytesIO()
                    resized.save(stream, format=fmt, **({'quality': 82, 'method': 4} if fmt == 'WEBP' else {'optimize': True}))
                    data = stream.getvalue()
                    outputs[name + '.' + fmt.lower()] = {'content': base64.b64encode(data).decode(),
                            'digest': hashlib.sha256(data).hexdigest(), 'width': w, 'height': h,
                            'format': fmt, 'fileSize': len(data)}
            metadata['renditions'] = outputs
            if action == 'thumbnail':
                metadata['thumbnail'] = 'thumbnail.png'
        metadata.pop('planned_outputs', None)
        metadata.pop('original_dimensions', None)
        return metadata

    def change_history(self):
        with self.connect() as con:
            return [dict(json.loads(r['receipt']), created=r['created']) for r in con.execute('SELECT * FROM changes ORDER BY created DESC')]

    def integrity(self):
        records = self.records()
        mapped = []
        issues = []
        for a in records:
            m = a['metadata']
            mapped.append({'id': a['id'], 'fields': {'Filename': a['name'], 'Alt Text': m.get('alt', ''),
                'Tags': ','.join(m.get('tags', [])), 'Slug': a['id'], 'Location': m.get('category', 'Community') + '/' + a['name'],
                'High-Res Location': a['id'] if proof(a) else '', 'Source': m.get('source', ''), 'Status': a['status']}})
            if not proof(a):
                issues.append({'id': a['id'], 'kind': 'missing-or-invalid-original'})
            if not m.get('thumbnail') or m.get('thumbnail') not in m.get('renditions', {}):
                issues.append({'id': a['id'], 'kind': 'missing-thumbnail'})
            if len(m.get('alt', '').strip()) < 12 or not m.get('tags'):
                issues.append({'id': a['id'], 'kind': 'metadata-drift'})
            created = m.get('created_at')
            if not isinstance(created, (int, float)):
                issues.append({'id': a['id'], 'kind': 'unknown-age'})
            elif time.time() - created > (14 if a['status'] == 'pending-review' else 365) * 86400:
                issues.append({'id': a['id'], 'kind': 'aging-record'})
            for name, file in m.get('renditions', {}).items():
                try:
                    valid = hashlib.sha256(base64.b64decode(file['content'], validate=True)).hexdigest() == file['digest']
                except (ValueError, KeyError, TypeError):
                    valid = False
                if not valid:
                    issues.append({'id': a['id'], 'kind': 'invalid-rendition', 'rendition': name})
        duplicate_groups = {}
        for a in records:
            duplicate_groups.setdefault(a['digest'], []).append(a['id'])
        return {'complete': True, 'scorecard': build_integrity_scorecard(mapped),
                'issues': issues, 'duplicates': [ids for ids in duplicate_groups.values() if len(ids) > 1],
                'quarantined': self.quarantine_records(), 'checked': len(records)}

    def run_checks(self):
        result = self.integrity()
        result['check_sets'] = json.loads(self.value('check_sets'))
        if 'aging' not in result['check_sets']:
            result['issues'] = [i for i in result['issues'] if i['kind'] not in ('aging-record', 'unknown-age', 'metadata-drift')]
        if 'integrity' not in result['check_sets']:
            result.pop('scorecard', None)
        key = secrets.token_hex(12)
        with self.connect() as con:
            con.execute('INSERT INTO checks VALUES (?,?,?)', (key, encoded(result), time.time()))
        return dict(result, run_id=key)

    def check_history(self):
        with self.connect() as con:
            return [dict(id=r['id'], created=r['created'], result=json.loads(r['result'])) for r in con.execute('SELECT * FROM checks ORDER BY created DESC')]

    def checkpoints(self):
        with self.connect() as con:
            return [dict(id=r['id'], created=r['created'], records=len(json.loads(r['records']))) for r in con.execute('SELECT * FROM snapshots ORDER BY created DESC')]

    def settings(self):
        return {'vocabulary': json.loads(self.value('vocabulary')), 'guards': json.loads(self.value('guards')),
                'checks_due_hours': int(self.value('checks_due_hours')), 'scheduling': 'on-demand',
                'suggestions': self.suggested_tags(), 'check_sets': json.loads(self.value('check_sets')),
                'providers': [{'name': x, 'status': 'not connected in local demonstration'} for x in ('Pexels', 'Unsplash', 'Pixabay', 'Shutterstock')]}

    def save_settings(self, batch_size, due_hours, check_sets=None):
        if type(batch_size) is not int or not 1 <= batch_size <= 100 or type(due_hours) is not int or not 1 <= due_hours <= 8760:
            raise ValueError('Batch size must be 1–100 and check interval 1–8760 hours.')
        if check_sets is not None and (not isinstance(check_sets, list) or not check_sets or any(v not in ('health', 'integrity', 'aging') for v in check_sets)):
            raise ValueError('Select health, integrity or aging checks.')
        with self.connect() as con:
            if check_sets is not None:
                con.execute("UPDATE config SET value=? WHERE key='check_sets'", (encoded(sorted(set(check_sets))),))
            con.execute("UPDATE config SET value=? WHERE key='guards'", (encoded({'max_batch': batch_size, 'preview_required': True, 'checkpoint_required': True}),))
            con.execute("UPDATE config SET value=? WHERE key='checks_due_hours'", (str(due_hours),))
            con.execute("UPDATE config SET value=CAST(value AS INTEGER)+1 WHERE key='generation'")
        return self.settings()
