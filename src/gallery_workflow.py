"""Durable gallery picks and exact approval. HTTP adapters provide authentication.

Each callback receives an idempotency key. An exception is an unknown outcome,
never a confirmed failure. Process interruption leaves the same unknown outcome.
"""
import copy
import fcntl
import hashlib
import json
import os
import secrets
import time
from contextlib import contextmanager
from pathlib import Path


class GalleryConflict(ValueError):
    pass


class GalleryStore:
    def __init__(self, path, ttl=3600, clock=time.time):
        self.path = Path(path)
        self.ttl = ttl
        self.clock = clock

    @contextmanager
    def _state(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix('.lock').open('a+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = json.loads(self.path.read_text()) if self.path.exists() else {}
            before = json.dumps(data, sort_keys=True)
            yield data
            if json.dumps(data, sort_keys=True) == before:
                return
            temporary = self.path.with_suffix('.tmp')
            with temporary.open('w') as stream:
                os.chmod(temporary, 0o600)
                json.dump(data, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)

    def _get(self, data, token):
        session = data.get(token)
        if not session or self.clock() >= session['expires_at']:
            raise KeyError('Gallery expired. Ask Pete to reopen your picks.')
        return session

    def create(self, candidates, article_title='', **context):
        if not isinstance(candidates, list) or not candidates or len(candidates) > 500:
            raise GalleryConflict('Provide between 1 and 500 candidates.')
        unique = {}
        for candidate in candidates:
            if not isinstance(candidate, dict):
                raise GalleryConflict('Each candidate must be an image record.')
            if not any(candidate.get(key) for key in ('id', 'slug', 'location', 'download_url')):
                raise GalleryConflict('Each candidate needs a stable source identity.')
            item = copy.deepcopy(candidate)
            # Retain unavailable items so removing a preview cannot shift identity.
            identity = {k: item.get(k) for k in ('id', 'slug', 'location', 'library', 'download_url')}
            key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:24]
            item['candidate_id'] = key
            unique[key] = item
        token = secrets.token_urlsafe(24)
        session = dict(token=token, article_title=article_title, candidates=list(unique.values()),
                       selected_ids=[], version=1, expires_at=self.clock()+self.ttl,
                       approval=None, receipt={}, context=context)
        with self._state() as data:
            data[token] = session
        return copy.deepcopy(session)

    def get(self, token):
        with self._state() as data:
            return copy.deepcopy(self._get(data, token))

    def reopen(self, token):
        """HTTP adapter must verify conversation ownership before reopening."""
        with self._state() as data:
            session = data.get(token)
            if not session:
                raise KeyError('Saved picks not found.')
            session['expires_at'] = self.clock() + self.ttl
            session['version'] += 1
            session['approval'] = None
            return copy.deepcopy(session)

    def _selection(self, session, candidate_ids):
        if (not isinstance(candidate_ids, list) or not candidate_ids
                or any(not isinstance(key, str) for key in candidate_ids)):
            raise GalleryConflict('Select candidate IDs from this gallery.')
        ids = list(dict.fromkeys(candidate_ids))
        known = {item['candidate_id'] for item in session['candidates']}
        if not ids or not set(ids) <= known:
            raise GalleryConflict('Select current candidates from this gallery.')
        return ids

    def save_selection(self, token, candidate_ids, expected_version):
        with self._state() as data:
            session = self._get(data, token)
            if session['version'] != expected_version:
                raise GalleryConflict('Picks changed. Review the current selection.')
            if any(r['status'] == 'unknown' for r in session['receipt'].values()):
                raise GalleryConflict('Check unknown outcomes before changing picks.')
            session['selected_ids'] = self._selection(session, candidate_ids)
            session['version'] += 1
            session['approval'] = None
            return copy.deepcopy(session)

    def approve(self, token, candidate_ids, expected_version, actor):
        if not actor:
            raise PermissionError('An authorized operator is required.')
        with self._state() as data:
            session = self._get(data, token)
            ids = self._selection(session, candidate_ids)
            if session['version'] != expected_version or ids != session['selected_ids']:
                raise GalleryConflict('Review the saved picks before approving.')
            if any(r['status'] == 'unknown' for r in session['receipt'].values()):
                raise GalleryConflict('Check unknown outcomes before approving another change.')
            session['approval'] = dict(id=secrets.token_urlsafe(20), actor=actor,
                                       candidate_ids=ids, version=session['version'])
            return copy.deepcopy(session['approval'])

    def execute(self, token, approval_id, actor, catalog_callback):
        # Reserve each item durably before handing it to a potentially remote writer.
        snapshot = self.get(token)
        for item in snapshot['candidates']:
            key = item['candidate_id']
            with self._state() as data:
                session = self._get(data, token)
                approval = session.get('approval') or {}
                if (approval.get('id') != approval_id or approval.get('actor') != actor
                        or approval.get('version') != session['version']):
                    raise PermissionError('Current exact approval is required.')
                if key not in approval['candidate_ids'] or key in session['receipt']:
                    continue
                if item.get('type') == 'internal' or item.get('library') == 'internal':
                    session['receipt'][key] = dict(status='already_present', candidate_id=key)
                    continue
                session['receipt'][key] = dict(status='unknown', candidate_id=key,
                                              operation_id=token+':'+key)
            try:
                result = catalog_callback(copy.deepcopy(item), token+':'+key)
                status = result.get('status')
                if status not in {'added', 'held', 'failed'}:
                    raise ValueError('Writer did not confirm the outcome.')
            except Exception:
                # Keep reservation. The writer may already have committed.
                continue
            with self._state() as data:
                session = self._get(data, token)
                session['receipt'][key].update(result)
        return self.get(token)

    def retry_failed(self, token, candidate_ids):
        with self._state() as data:
            session = self._get(data, token)
            ids = self._selection(session, candidate_ids)
            if any(session['receipt'].get(key, {}).get('status') != 'failed' for key in ids):
                raise GalleryConflict('Only confirmed failures can be retried.')
            for key in ids:
                del session['receipt'][key]
            session['version'] += 1
            session['approval'] = None
            return copy.deepcopy(session)
