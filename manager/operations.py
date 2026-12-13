"""Read-side filters, duplicate candidates, tasks and audit exports for Manager."""
import base64
import hmac
import secrets
import csv
import hashlib
import io
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image, ImageOps
from src.maintenance_helpers import collect_duplicate_snapshot, build_image_hash_duplicate_groups

CATEGORIES = ['Headshots', 'Community', 'Locations', 'Situations', 'Graphics', 'Banners']
CHECKS = ('health', 'integrity', 'aging')


def perceptual_hash(content):
    import base64
    with Image.open(io.BytesIO(base64.b64decode(content))) as source:
        pixels = ImageOps.exif_transpose(source).convert('L').resize((9, 8), Image.Resampling.LANCZOS)
        bits = 0
        for y in range(8):
            for x in range(8):
                bits = (bits << 1) | int(pixels.getpixel((x, y)) > pixels.getpixel((x + 1, y)))
        return f'{bits:016x}'


def date_boundary(raw, end=False):
    if raw in (None, ''):
        return None
    try:
        value = datetime.strptime(raw, '%Y-%m-%d').replace(tzinfo=timezone.utc).timestamp()
    except (ValueError, TypeError) as error:
        raise ValueError('Dates must use YYYY-MM-DD.') from error
    return value + (86400 if end else 0)


def safe_csv(value):
    text = str(value if value is not None else '')
    return "'" + text if text[:1] in '=+-@\t\r' else text


class SimulatedAnalysis:
    """Offline provider seam with the same complete() shape as image analysis."""
    def complete(self, *, image_data, media_type, prompt, model, max_tokens):
        details = json.loads(prompt)
        title = Path(details['filename']).stem.replace('_', ' ').replace('-', ' ')
        tags = details['vocabulary'][:2]
        return 'CATEGORY: Community\nALT: Simulated description for ' + title[:80] + '.\nTAGS: ' + ', '.join(tags)


class Operations:
    def metadata_regeneration_preview(self, ids, *, fields=('alt', 'tags'), missing_only=True):
        """Analyze only requested missing values, then sign the exact proposed output.

        Only an explicitly injected local adapter is used. This method never
        initializes a hosted model client or reads model-provider settings.
        """
        from manager.service import Conflict
        if not isinstance(ids, list) or not ids or any(not isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('Choose unique image IDs for metadata analysis.')
        if not isinstance(fields, (list, tuple)) or not fields or any(f not in ('alt', 'tags', 'category') for f in fields):
            raise ValueError('Choose descriptions, tags or categories to generate.')
        if type(missing_only) is not bool:
            raise ValueError('Choose whether to fill missing values only.')
        if len(ids) > json.loads(self.value('guards'))['max_batch']:
            raise ValueError('The selected batch exceeds the configured limit.')
        generation = self.value('generation')
        assets = {a['id']: a for a in self.records()}
        vocabulary = json.loads(self.value('vocabulary'))
        canonical_tags = {tag.casefold(): tag for tag in vocabulary}
        rows, skipped = [], []
        for image_id in ids:
            asset = assets.get(image_id)
            if asset is None:
                raise ValueError('An image no longer exists. Refresh your selection.')
            meta = asset['metadata']
            chosen = [f for f in fields if not missing_only or not meta.get(f)]
            if not chosen:
                skipped.append(image_id)
                continue
            from manager.maintenance import proof, encoded
            if not proof(asset):
                raise ValueError('Verified original bytes are required for image analysis.')
            raw_bytes = base64.b64decode(asset['content'], validate=True)
            with Image.open(io.BytesIO(raw_bytes)) as image:
                mime = Image.MIME[image.format]
            prompt = json.dumps({'filename': asset['name'], 'vocabulary': vocabulary,
                                 'categories': CATEGORIES, 'requested_fields': chosen})
            try:
                text = self.analysis_adapter.complete(image_data=asset['content'], media_type=mime,
                    prompt=prompt, model='simulated-local-metadata', max_tokens=600)
            except Exception as error:
                raise ValueError('The local analysis adapter failed. No changes were made.') from error
            if not isinstance(text, str):
                raise ValueError('The local analysis adapter returned invalid metadata.')
            parsed = {}
            for line in text.splitlines():
                key, separator, value = line.partition(':')
                if separator:
                    parsed[key.strip().upper()] = value.strip()
            output = {}
            if 'alt' in chosen:
                alt = parsed.get('ALT', '')
                if not 1 <= len(alt) <= 125:
                    raise ValueError('Generated descriptions must be 1–125 characters.')
                output['alt'] = alt
            if 'tags' in chosen:
                tags = [t.strip() for t in parsed.get('TAGS', '').split(',') if t.strip()]
                if not tags or any(t.casefold() not in canonical_tags for t in tags):
                    raise ValueError('Generated tags must belong to the approved vocabulary.')
                output['tags'] = sorted(set(canonical_tags[t.casefold()] for t in tags))
            category = None
            if 'category' in chosen:
                category = parsed.get('CATEGORY', '')
                if category not in CATEGORIES:
                    raise ValueError('The generated category is not approved.')
            # Reuse the versioned metadata preview contract, retaining exact
            # existing values for every field not requested by the operator.
            preview_options = output if output else {'alt': meta.get('alt', '')}
            part = self.maintenance_preview('metadata', [image_id], preview_options)
            row = part['plan']['rows'][0]
            if category is not None:
                row['after']['category'] = category
            rows.append(row)
        if self.value('generation') != generation:
            raise Conflict('The library changed during analysis. Preview again.')
        if not rows:
            return {'plan': None, 'approval': None, 'skipped': skipped,
                    'summary': 'The requested metadata is already complete. No changes are proposed.'}
        from manager.maintenance import encoded
        plan = {'action': 'metadata', 'rows': rows, 'generation': generation,
                'expires': int(time.time()) + 900, 'nonce': secrets.token_hex(12),
                'analysis': {'simulated': True, 'missing_only': missing_only, 'fields': list(fields)}}
        return {'plan': plan, 'approval': hmac.new(self.secret, encoded(plan).encode(), hashlib.sha256).hexdigest(),
                'skipped': skipped, 'summary': 'Review the exact simulated metadata before applying changes.'}

    def filtered_records(self, filters=None):
        f = filters or {}
        if not isinstance(f, dict):
            raise ValueError('Filters must be an object.')
        start, end = date_boundary(f.get('after')), date_boundary(f.get('before'), True)
        if start is not None and end is not None and start >= end:
            raise ValueError('The starting date must precede the ending date.')
        result = []
        for a in self.records():
            m = a['metadata']
            if f.get('category') and m.get('category') != f['category']:
                continue
            if f.get('status') and a['status'] != f['status']:
                continue
            if f.get('tag') and f['tag'] not in m.get('tags', []):
                continue
            if f.get('queued') in (True, 'true', '1') and not m.get('queue'):
                continue
            created = m.get('created_at')
            if (start is not None or end is not None) and not isinstance(created, (int, float)):
                continue
            if start is not None and created < start:
                continue
            if end is not None and created >= end:
                continue
            if f.get('query') and f['query'].casefold() not in ' '.join([a['name'], m.get('alt', ''), *m.get('tags', [])]).casefold():
                continue
            result.append(a)
        return result

    def filtered_export(self, filters=None):
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(['ID', 'Filename', 'Alt Text', 'Tags', 'Category', 'Slug', 'Location',
                         'HighResLocation', 'Source', 'Status', 'Rights', 'Version', 'Created', 'Correction queue'])
        for a in self.filtered_records(filters):
            m = a['metadata']
            writer.writerow([safe_csv(v) for v in [a['id'], a['name'], m.get('alt', ''),
                ','.join(m.get('tags', [])), m.get('category', ''), a['id'], m.get('category', '') + '/' + a['name'],
                a['id'] + '/original', m.get('source', ''), a['status'], a['rights'], a['version'],
                datetime.fromtimestamp(m['created_at'], timezone.utc).isoformat() if m.get('created_at') else '', bool(m.get('queue'))]])
        return stream.getvalue()

    def duplicate_candidates(self):
        rows = []
        for a in self.records():
            m = a['metadata']
            try:
                image_hash = perceptual_hash(a['content'])
            except Exception:
                image_hash = ''
            rows.append({'id': a['id'], 'filename': a['name'], 'slug': a['id'],
                         'alt_text': m.get('alt', ''), 'tags': ','.join(m.get('tags', [])),
                         'image_hash': image_hash})
        return build_image_hash_duplicate_groups(rows)

    def suggested_tags(self):
        return json.loads(self.value('suggestions'))

    def audit(self, filters=None):
        f = filters or {}
        start, end = date_boundary(f.get('after')), date_boundary(f.get('before'), True)
        entries = []
        for item in self.change_history():
            if f.get('action') and item['action'] != f['action']:
                continue
            if f.get('image_id') and not any(r['id'] == f['image_id'] for r in item['results']):
                continue
            if start is not None and item['created'] < start:
                continue
            if end is not None and item['created'] >= end:
                continue
            entries.append(dict(item, operator='Local demo administrator'))
        return entries

    def audit_export(self, filters=None):
        stream = io.StringIO(); writer = csv.writer(stream)
        writer.writerow(['Operation', 'Action', 'Operator', 'Created UTC', 'Images', 'Outcome', 'Checkpoint'])
        for a in self.audit(filters):
            writer.writerow([safe_csv(v) for v in [a['id'], a['action'], a['operator'],
                datetime.fromtimestamp(a['created'], timezone.utc).isoformat(),
                ','.join(r['id'] for r in a['results']), a['status'], a['checkpoint']]])
        return stream.getvalue()

    def due_status(self):
        history = self.check_history()
        latest = history[0]['created'] if history else None
        hours = int(self.value('checks_due_hours'))
        return {'due': latest is None or time.time() >= latest + hours * 3600,
                'last_checked': latest, 'due_at': latest + hours * 3600 if latest else None,
                'check_sets': json.loads(self.value('check_sets'))}

    def import_task(self, data):
        if isinstance(data, dict) and data.get('schema_version') == 1 and data.get('type') == 'image-library-task':
            from manager.web_catalog import ManagerCatalog
            from src.catalog_contract import record_version
            if data.get('action') != 'review' or not isinstance(data.get('records'), list):
                raise ValueError('This website task action is not supported.')
            source_task_id = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:24]
            catalog = ManagerCatalog(self, self.root / 'unused-projection')
            assets = {a['id']: a for a in self.records()}
            refs = []
            for reference in data['records']:
                if not isinstance(reference, dict) or not isinstance(reference.get('id'), str):
                    raise ValueError('Each website task reference needs an image ID.')
                image_id = reference['id']
                current = assets.get(image_id)
                expected = reference.get('expected_version')
                matching = False
                if current:
                    record = catalog._record(current, current['metadata'])
                    matching = (isinstance(expected, str) and expected == record_version(record['fields'])
                                and reference.get('expected_status') == record['fields']['Status']
                                and reference.get('location') == record['fields']['Location'])
                refs.append({'id': image_id, 'version': current['version'] if matching else 0,
                             'source_expected_version': expected, 'source_expected_status': reference.get('expected_status'),
                             'source_location': reference.get('location')})
            data = {'schema': 'proxima.library.task.v1', 'title': 'Review images saved from the website',
                    'action': 'compare', 'records': refs, 'origin': 'image-library-task',
                    'source_created_at': data.get('created_at'), 'source_task_id': source_task_id}
        if not isinstance(data, dict) or data.get('schema') != 'proxima.library.task.v1':
            raise ValueError('Choose a valid Image Library task JSON file.')
        if data.get('action') not in ('compare', 'metadata', 'rights', 'thumbnail', 'reset', 'normalize', 'queue'):
            raise ValueError('This task action is not supported.')
        if not isinstance(data.get('title'), str) or not 1 <= len(data['title']) <= 200:
            raise ValueError('The task needs a title of at most 200 characters.')
        refs = data.get('records')
        if not isinstance(refs, list) or not refs or len(refs) > 100:
            raise ValueError('The task must reference 1–100 existing images.')
        existing = {a['id']: a for a in self.assets()}
        seen = set()
        conflicts = []
        for ref in refs:
            if not isinstance(ref, dict) or not isinstance(ref.get('id'), str) or type(ref.get('version')) is not int:
                raise ValueError('Every task reference needs an image ID and version.')
            if ref['id'] in seen:
                raise ValueError('The task contains duplicate image IDs.')
            seen.add(ref['id'])
            current = existing.get(ref['id'])
            if not current:
                conflicts.append({'id': ref['id'], 'reason': 'missing image'})
            elif current['version'] != ref['version']:
                conflicts.append({'id': ref['id'], 'reason': 'image changed', 'current_version': current['version']})
        key = data.get('source_task_id') or hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:24]
        with self.connect() as con:
            con.execute('INSERT OR IGNORE INTO tasks VALUES (?,?,?,?)', (key, json.dumps(data), 'pending', time.time()))
        return {'id': key, 'title': data['title'], 'conflicts': conflicts,
                'unchanged_ids': [ref['id'] for ref in refs if ref['id'] not in {c['id'] for c in conflicts}],
                'catalog_changes': 0}

    def tasks(self):
        with self.connect() as con:
            stored = [dict(r) for r in con.execute('SELECT * FROM tasks ORDER BY created DESC')]
        existing = {a['id']: a for a in self.assets()}
        for row in stored:
            data = json.loads(row.pop('value'))
            row.update(data)
            row['conflicts'] = [ref['id'] for ref in data['records'] if ref['id'] not in existing or existing[ref['id']]['version'] != ref['version']]
        return stored

    def finish_task(self, task_id):
        with self.connect() as con:
            result = con.execute('UPDATE tasks SET status=? WHERE id=?', ('resolved', task_id))
            if result.rowcount != 1:
                raise ValueError('Task not found.')
        return {'resolved': task_id, 'catalog_changes': 0}
