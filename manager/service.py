"""Durable synthetic catalog with read-only scans and version-bound approvals.

No Graph credentials, network adapters or production mutations are supported.
"""
import base64
import csv
import hashlib
import hmac
import io
import json
import secrets
import sqlite3
import time
from pathlib import Path


class Conflict(ValueError):
    pass


from manager.maintenance import Maintenance


class Manager(Maintenance):
    def __init__(self, directory, analysis_adapter=None):
        from manager.operations import SimulatedAnalysis
        self.analysis_adapter = analysis_adapter if analysis_adapter is not None else SimulatedAnalysis()
        self.root = Path(directory).resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = self.root / 'demo.sqlite3'
        with self.connect() as con:
            con.executescript('''
                CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS assets (id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    digest TEXT NOT NULL, content TEXT NOT NULL, version INTEGER NOT NULL,
                    status TEXT NOT NULL, rights TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, status TEXT NOT NULL,
                    plan TEXT NOT NULL, results TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS snapshots (id TEXT PRIMARY KEY, records TEXT NOT NULL,
                    created REAL NOT NULL);
            ''')
            con.execute('INSERT OR IGNORE INTO config VALUES (?,?)', ('secret', secrets.token_hex(32)))
            con.execute('INSERT OR IGNORE INTO config VALUES (?,?)', ('generation', '0'))
        with self.connect() as con:
            columns = {r[1] for r in con.execute('PRAGMA table_info(jobs)')}
            for name, declaration in [('cancel_requested', 'INTEGER NOT NULL DEFAULT 0'), ('runner', 'TEXT'), ('lease_until', 'REAL NOT NULL DEFAULT 0')]:
                if name not in columns:
                    con.execute('ALTER TABLE jobs ADD COLUMN ' + name + ' ' + declaration)
        self.secret = self.value('secret').encode()
        self.initialize_maintenance()

    def connect(self):
        con = sqlite3.connect(self.db, timeout=10)
        con.row_factory = sqlite3.Row
        return con

    def value(self, key):
        with self.connect() as con:
            return con.execute('SELECT value FROM config WHERE key=?', (key,)).fetchone()[0]

    def assets(self):
        with self.connect() as con:
            return [dict(r) for r in con.execute('SELECT * FROM assets ORDER BY name,id')]

    def seed(self):
        from PIL import Image
        fixtures = []
        for name, color in [('Community dinner.png', '#707f84'), ('Trail entrance.png', '#8c9e81')]:
            out = io.BytesIO()
            Image.new('RGB', (120, 80), color).save(out, format='PNG')
            fixtures.append({'name': name, 'content': base64.b64encode(out.getvalue()).decode()})
        if not self.assets():
            for f in fixtures:
                self._seed_one(f)
        return fixtures

    def _seed_one(self, file):
        data = base64.b64decode(file['content'])
        with self.connect() as con:
            con.execute('INSERT OR IGNORE INTO assets VALUES (?,?,?,?,?,?,?)',
                        ('demo-' + hashlib.sha256(data).hexdigest()[:12], file['name'],
                         hashlib.sha256(data).hexdigest(), file['content'], 1, 'approved', 'web'))
            metadata = self.meta('demo-' + hashlib.sha256(data).hexdigest()[:12], con)
            metadata['created_at'] = time.time()
            con.execute('INSERT OR IGNORE INTO metadata VALUES (?,?)', ('demo-' + hashlib.sha256(data).hexdigest()[:12], json.dumps(metadata)))

    def scan(self, files):
        """Pure read operation. No history, file, counter or database writes."""
        from PIL import Image
        if not isinstance(files, list) or not 1 <= len(files) <= 100:
            raise ValueError('Choose between 1 and 100 images.')
        known = {a['digest']: a for a in self.assets()}
        seen = set()
        items = []
        for idx, file in enumerate(files):
            if not isinstance(file, dict):
                raise ValueError('Invalid file.')
            name = Path(str(file.get('name', ''))).name[:240]
            if not name:
                raise ValueError('Every file needs a name.')
            try:
                content = base64.b64decode(file.get('content', ''), validate=True)
            except Exception as exc:
                raise ValueError('Invalid file content.') from exc
            if not content or len(content) > 20 * 1024 * 1024:
                raise ValueError('Each image must be between 1 byte and 20 MiB.')
            try:
                with Image.open(io.BytesIO(content)) as image:
                    if image.format not in ('JPEG', 'PNG', 'WEBP', 'GIF'):
                        raise ValueError('Unsupported image format.')
                    width, height = image.size
                    image.verify()
            except Exception as exc:
                raise ValueError(f'{name} is not a supported image.') from exc
            digest = hashlib.sha256(content).hexdigest()
            match = known.get(digest)
            duplicate = bool(match or digest in seen)
            items.append({'key': str(idx), 'name': name, 'digest': digest,
                          'content': file['content'], 'width': width, 'height': height,
                          'duplicate': duplicate, 'existing_id': match['id'] if match else None,
                          'existing_name': match['name'] if match else None})
            seen.add(digest)
        return {'items': items, 'generation': self.value('generation'), 'changes': 0}

    def preview(self, scan, selected):
        if not isinstance(scan, dict) or not isinstance(scan.get('items'), list) or 'generation' not in scan or not isinstance(selected, list) or not all(isinstance(v, str) for v in selected):
            raise ValueError('Scan and selection are required.')
        if not selected or len(selected) != len(set(selected)):
            raise ValueError('Choose unique images to import.')
        fresh = self.scan(scan['items'])
        if scan['generation'] != fresh['generation']:
            raise Conflict('The library changed. Scan again before importing.')
        chosen = [i for i in fresh['items'] if i['key'] in selected]
        if len(chosen) != len(selected) or any(i['duplicate'] for i in chosen):
            raise ValueError('Only new images can be imported. Duplicate originals stay unchanged.')
        plan = {'items': chosen, 'generation': fresh['generation'], 'expires': int(time.time()) + 900,
                'nonce': secrets.token_hex(12)}
        raw = json.dumps(plan, sort_keys=True, separators=(',', ':'))
        return {'plan': plan, 'approval': hmac.new(self.secret, raw.encode(), hashlib.sha256).hexdigest(),
                'summary': f'{len(chosen)} new pending-review records. No source files will be removed.'}

    def execute(self, plan, approval, confirm=False, pause_after=None, start=True):
        if confirm is not True:
            raise ValueError('Confirm the exact import first.')
        if not isinstance(plan, dict):
            raise ValueError('A reviewed plan is required.')
        raw = json.dumps(plan, sort_keys=True, separators=(',', ':'))
        expected = hmac.new(self.secret, raw.encode(), hashlib.sha256).hexdigest()
        if not isinstance(approval, str) or not hmac.compare_digest(expected, approval):
            raise ValueError('The reviewed selection changed. Preview again.')
        job_id = hashlib.sha256(raw.encode()).hexdigest()[:24]
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            previous = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if previous:
                return self.job(job_id)
            if plan['expires'] < time.time():
                raise Conflict('This approval expired. Preview again.')
            if str(plan['generation']) != con.execute("SELECT value FROM config WHERE key='generation'").fetchone()[0]:
                raise Conflict('The library changed. Scan and preview again.')
            con.execute('INSERT INTO jobs (id,status,plan,results,created) VALUES (?,?,?,?,?)',
                        (job_id, 'paused' if start else 'queued', raw, '[]', time.time()))
        return self.resume(job_id, pause_after=pause_after) if start else self.job(job_id)

    def resume(self, job_id, pause_after=None, on_boundary=None):
        """Commit each item with its receipt, then honor cancellation at that boundary.

        A short renewable ownership lease prevents concurrent resume requests.
        A reclaimed lease is checked before each write, so an older runner cannot
        continue after another process takes ownership.
        """
        owner = secrets.token_hex(16)
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if row is None:
                raise ValueError('Job not found.')
            if row['status'] == 'complete':
                return self.job(job_id)
            if row['runner'] and row['lease_until'] > time.time():
                raise Conflict('This import is already running. Check its outcome before resuming.')
            con.execute('UPDATE jobs SET status=?,cancel_requested=0,runner=?,lease_until=? WHERE id=?',
                        ('running', owner, time.time() + 30, job_id))
        count = 0
        try:
            while True:
                with self.connect() as con:
                    con.execute('BEGIN IMMEDIATE')
                    row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
                    if row['runner'] != owner:
                        raise Conflict('Another runner owns this import. Check its outcome.')
                    if row['cancel_requested']:
                        con.execute('UPDATE jobs SET status=?,runner=NULL,lease_until=0 WHERE id=?', ('cancelled', job_id))
                        break
                    plan, results = json.loads(row['plan']), json.loads(row['results'])
                    if len(results) == len(plan['items']):
                        con.execute('UPDATE jobs SET status=?,runner=NULL,lease_until=0 WHERE id=?', ('complete', job_id))
                        break
                    if pause_after is not None and count >= pause_after:
                        con.execute('UPDATE jobs SET status=?,runner=NULL,lease_until=0 WHERE id=?', ('paused', job_id))
                        break
                    item = plan['items'][len(results)]
                    existing = con.execute('SELECT id FROM assets WHERE digest=?', (item['digest'],)).fetchone()
                    if existing:
                        results.append({'name': item['name'], 'id': existing[0], 'status': 'already present'})
                    else:
                        image_id = 'demo-' + item['digest'][:12]
                        con.execute('INSERT INTO assets VALUES (?,?,?,?,?,?,?)',
                                    (image_id, item['name'], item['digest'], item['content'], 1,
                                     'pending-review', 'needs-review'))
                        metadata = self.meta(image_id, con)
                        metadata['created_at'] = time.time()
                        con.execute('INSERT OR IGNORE INTO metadata VALUES (?,?)', (image_id, json.dumps(metadata)))
                        results.append({'name': item['name'], 'id': image_id, 'status': 'saved'})
                        con.execute("UPDATE config SET value=CAST(value AS INTEGER)+1 WHERE key='generation'")
                    complete = len(results) == len(plan['items'])
                    con.execute('UPDATE jobs SET status=?,results=?,runner=?,lease_until=? WHERE id=?',
                                ('complete' if complete else 'running', json.dumps(results),
                                 None if complete else owner, 0 if complete else time.time() + 30, job_id))
                count += 1
                if on_boundary is not None:
                    on_boundary(job_id, len(results))
                if complete:
                    break
        finally:
            with self.connect() as con:
                con.execute('UPDATE jobs SET status=CASE WHEN cancel_requested=1 THEN ? ELSE ? END,runner=NULL,lease_until=0 WHERE id=? AND runner=?',
                            ('cancelled', 'paused', job_id, owner))
        return self.job(job_id)

    def cancel(self, job_id):
        """Request a stop; confirm cancellation only with no item being committed."""
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if row is None:
                raise ValueError('Job not found.')
            if row['status'] == 'complete':
                return self.job(job_id)
            active = row['runner'] and row['lease_until'] > time.time()
            con.execute('UPDATE jobs SET cancel_requested=1,status=? WHERE id=?',
                        ('cancel-requested' if active else 'cancelled', job_id))
        return self.job(job_id)

    def job(self, job_id):
        with self.connect() as con:
            row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row is None:
            raise ValueError('Job not found.')
        data = dict(row)
        data['results'] = json.loads(data['results'])
        active_runner = bool(data.get('runner') and data.get('lease_until', 0) > time.time())
        data['can_resume'] = data['status'] != 'complete' and not active_runner
        data.pop('runner', None)
        data.pop('lease_until', None)
        data['cancel_requested'] = bool(data['cancel_requested'])
        data['remaining'] = len(json.loads(data.pop('plan'))['items']) - len(data['results'])
        return data

    def jobs(self):
        with self.connect() as con:
            ids = [r[0] for r in con.execute('SELECT id FROM jobs ORDER BY created DESC')]
        return [self.job(i) for i in ids]

    def review(self, image_id, version, status):
        if status not in ('approved', 'archived', 'pending-review'):
            raise ValueError('Choose a valid review status.')
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            result = con.execute('UPDATE assets SET status=?,version=version+1 WHERE id=? AND version=?',
                                 (status, image_id, version))
            if result.rowcount != 1:
                raise Conflict('This image changed. Reload before reviewing.')
            con.execute("UPDATE config SET value=CAST(value AS INTEGER)+1 WHERE key='generation'")

    def snapshot(self):
        key = secrets.token_hex(12)
        with self.connect() as con:
            con.execute('INSERT INTO snapshots VALUES (?,?,?)', (key, json.dumps(self.records()), time.time()))
        return key

    def restore_copy(self, key):
        with self.connect() as con:
            record = con.execute('SELECT records FROM snapshots WHERE id=?', (key,)).fetchone()
        if not record:
            raise ValueError('Checkpoint not found.')
        from tempfile import TemporaryDirectory
        from manager.maintenance import proof
        records = json.loads(record[0])
        if not all(proof(r) for r in records):
            raise ValueError('Checkpoint original checksum proof failed.')
        with TemporaryDirectory(prefix='proxima-manager-restore-') as temporary:
            target = Path(temporary)
            recovered = sqlite3.connect(target / 'recovered.sqlite3')
            try:
                recovered.execute('CREATE TABLE records (id TEXT PRIMARY KEY, record TEXT NOT NULL)')
                for asset in records:
                    filename = hashlib.sha256(asset['id'].encode()).hexdigest() + '.original'
                    data = base64.b64decode(asset['content'], validate=True)
                    (target / filename).write_bytes(data)
                    if hashlib.sha256((target / filename).read_bytes()).hexdigest() != asset['digest']:
                        raise ValueError('Restored original checksum mismatch.')
                    recovered.execute('INSERT INTO records VALUES (?,?)', (asset['id'], json.dumps(asset, sort_keys=True)))
                recovered.commit()
                copy = [json.loads(r[0]) for r in recovered.execute('SELECT record FROM records ORDER BY id')]
                if sorted(records, key=lambda r: r['id']) != copy:
                    raise ValueError('Restored catalog comparison failed.')
            finally:
                recovered.close()
        return {'target': 'isolated recovery rehearsal', 'records': records, 'live_changes': 0,
                'original_checksums_verified': len(records), 'catalog_verified': True,
                'temporary_recovery_removed': True}

    def health(self):
        records = self.assets()
        broken = []
        for item in records:
            if hashlib.sha256(base64.b64decode(item['content'])).hexdigest() != item['digest']:
                broken.append(item['id'])
        return {'complete': True, 'records': len(records), 'broken': broken,
                'rights_held': sum(a['rights'] == 'needs-review' for a in records)}

    def export(self, status=''):
        return self.filtered_export({'status': status})
