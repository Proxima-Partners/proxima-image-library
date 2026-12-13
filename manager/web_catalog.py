"""Shared synthetic authority for web, Manager and MCP acceptance.

Only disposable demo catalogs are supported. Real SharePoint remains unchanged.
The file tree is a replaceable projection of the catalog's verified originals.
"""
import base64
import hashlib
import json
from pathlib import Path
from manager.service import Manager
from src.catalog_contract import record_version


class ManagerCatalog:
    def __init__(self, manager, image_folder):
        if not isinstance(manager, Manager):
            raise TypeError('An isolated Manager catalog is required')
        self.manager = manager
        self.image_folder = Path(image_folder)

    def _record(self, asset, metadata):
        return {'id': asset['id'], 'fields': {
            'Filename': asset['id']+'.webp', 'Location': 'Community/'+asset['id']+'.webp',
            'Slug': asset['id'], 'Alt Text': metadata.get('alt') or asset['name'],
            'Tags': ', '.join(metadata.get('tags', [])), 'Status': asset['status'],
            'Source': metadata.get('source', 'Internal'), '_Version': asset['version'],
            '_Rights': asset['rights']}}

    def get_all_records(self):
        return [self._record(a, a['metadata']) for a in self.manager.records()]

    def get_records(self, limit=100):
        return self.get_all_records()[:limit]

    def can_deliver(self, location):
        stem = Path(location).stem
        asset = next((a for a in self.manager.assets() if a['id'] == stem), None)
        return bool(asset and asset['status'] == 'approved' and asset['rights'] in {'web', 'web-and-print'})

    def patch_fields_if_status(self, record_id, fields, expected_status, expected_version=None):
        with self.manager.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            raw = con.execute('SELECT * FROM assets WHERE id=?', (record_id,)).fetchone()
            if raw is None:
                return False
            asset = dict(raw)
            metadata = self.manager.meta(record_id, con)
            record = self._record(asset, metadata)
            if asset['status'] != expected_status:
                return False
            if expected_version is not None and record_version(record['fields']) != expected_version:
                return False
            if 'Status' in fields:
                if fields['Status'] not in ('approved', 'rejected', 'archived', 'pending-review'):
                    raise ValueError('Unknown review status')
                con.execute('UPDATE assets SET status=? WHERE id=?', (fields['Status'], record_id))
            if 'Alt Text' in fields:
                metadata['alt'] = fields['Alt Text']
            if 'Tags' in fields:
                metadata['tags'] = [t.strip() for t in fields['Tags'].split(',') if t.strip()]
            con.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', (record_id, json.dumps(metadata)))
            con.execute('UPDATE assets SET version=version+1 WHERE id=?', (record_id,))
            con.execute("UPDATE config SET value=CAST(value AS INTEGER)+1 WHERE key='generation'")
        return True

    def patch_fields(self, record_id, fields):
        record = next((r for r in self.get_all_records() if r['id'] == record_id), None)
        return bool(record and self.patch_fields_if_status(record_id, fields,
                    record['fields']['Status'], record_version(record['fields'])))

    def materialize(self):
        from src.image_processor import generate_web_derivatives
        from src.image_metadata import write_metadata
        for asset in self.manager.assets():
            content = base64.b64decode(asset['content'], validate=True)
            if hashlib.sha256(content).hexdigest() != asset['digest']:
                raise ValueError('Original checksum mismatch')
            processed = generate_web_derivatives(content)
            original_format = processed['original']['format'].lower().replace('jpeg', 'jpg')
            slug = asset['id']
            metadata = {'slug': slug, 'qualityTier': 'hero-ready' if processed['hero'] else 'standard-only'}
            channels = ['web', 'print'] if asset['rights'] == 'web-and-print' else ['web'] if asset['rights'] == 'web' else []
            metadata['rights'] = {'approvedChannels': channels,
                                  'expiration': 'perpetual',
                                  'verification': {'status': 'verified' if channels else 'unverified',
                                                   'verifiedBy': 'synthetic-reviewer', 'verifiedOn': '2026-12-12',
                                                   'evidence': 'Synthetic local catalog'}}
            for key, area, variant, extension in [
                    ('original', 'High-Res', dict(processed['original'], bytes=content), original_format),
                    ('standard', 'WebP', processed['standard'], 'webp'),
                    ('hero', 'Hero', processed['hero'], 'webp')]:
                if not variant:
                    continue
                path = 'Community/'+slug+'.'+extension
                dest = self.image_folder/area/path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(variant['bytes'])
                metadata[key] = {k: v for k, v in variant.items() if k != 'bytes'}
                metadata[key]['location'] = path
                png = processed.get(key+'_png')
                if png:
                    png_path = 'Community/'+slug+'.png'
                    png_dest = self.image_folder/('Hero-PNG' if key == 'hero' else 'PNG')/png_path
                    png_dest.parent.mkdir(parents=True, exist_ok=True)
                    png_dest.write_bytes(png['bytes'])
                    metadata[key]['png'] = {k: v for k, v in png.items() if k != 'bytes'}
                    metadata[key]['png']['location'] = png_path
            write_metadata(metadata, storage_mode='local', image_folder=str(self.image_folder))
