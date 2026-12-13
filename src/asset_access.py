"""Fresh recorded-rights decisions for existing image delivery paths.

No cache or implicit credentials are used here. Callers inject the Graph client.
A legacy asset with no rights metadata keeps its previous behavior; this is not
an assertion that its rights have been verified. Explicit recorded rights apply
on every request. Unknown or unreadable metadata cannot grant permission.
"""
import json
import re
import hashlib
import time
from datetime import date
from pathlib import Path, PurePosixPath

_MAX_DOCUMENT = 2 * 1024 * 1024
_MAX_DOCUMENTS = 10000
_MAX_TOTAL_BYTES = 32 * 1024 * 1024
_AREAS = {'standard': 'WebP', 'hero': 'Hero', 'original': 'High-Res'}


def rights_denial(rights, *, channel='web', today=None, allow_legacy=False):
    if rights is None:
        return None if allow_legacy else 'Usage rights have not been recorded. Request rights review.'
    if not isinstance(rights, dict):
        return 'Recorded usage rights are invalid. Request rights review.'
    verification = rights.get('verification')
    if verification is None and not allow_legacy:
        return 'Usage rights have not been verified. Request rights review.'
    if verification is not None:
        if not isinstance(verification, dict):
            return 'Rights verification is invalid. Request review.'
        status = str(verification.get('status', '')).lower()
        if status != 'verified':
            return 'This image is awaiting rights verification or its permission was withdrawn.'
        if not all(isinstance(verification.get(field),str) and verification[field].strip()
                   for field in ('verifiedBy','verifiedOn','evidence')):
            return 'Recorded rights verification is incomplete. Request rights review.'
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',verification['verifiedOn']):
            return 'The rights verification date is invalid. Request review.'
        try:
            date.fromisoformat(verification['verifiedOn'])
        except ValueError:
            return 'The rights verification date is invalid. Request review.'
    channels = rights.get('approvedChannels')
    if not isinstance(channels, list) or channel not in channels:
        return 'This image is not approved for the requested channel.'
    restrictions = rights.get('restrictions')
    if restrictions:
        # Free text restrictions need human review, not guessed interpretation.
        return 'This image has usage restrictions. Request rights review.'
    expiration = rights.get('expiration')
    if expiration == 'perpetual':
        return None
    if not isinstance(expiration, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', expiration):
        return 'The image permission expiry is unknown. Request rights review.'
    try:
        expiry = date.fromisoformat(expiration)
    except ValueError:
        return 'The recorded permission expiry is invalid.'
    if expiry < (today or date.today()):
        return 'The permission to use this image has expired.'
    return None


def _safe_location(location):
    if not isinstance(location, str) or not location or '\\' in location or '\x00' in location:
        return False
    path = PurePosixPath(location)
    return not path.is_absolute() and '..' not in path.parts and path.parts != ('.',)


def _matches(metadata, location, area):
    has_pointers = False
    for key, expected_area in _AREAS.items():
        variant = metadata.get(key)
        if not isinstance(variant, dict):
            continue
        if variant.get('location'):
            has_pointers = True
        if variant.get('location') == location and (not area or area == expected_area):
            return True
        png = variant.get('png')
        png_area = {'standard': 'PNG', 'hero': 'Hero-PNG'}.get(key)
        if isinstance(png, dict) and png.get('location'):
            has_pointers = True
        if isinstance(png, dict) and png.get('location') == location and (not area or area == png_area):
            return True
    return not has_pointers and PurePosixPath(location).stem in {metadata.get('slug'),metadata.get('_access_slug')}


def _decode(raw):
    if not isinstance(raw, (str, bytes)) or len(raw) > _MAX_DOCUMENT:
        raise ValueError('Invalid metadata size')
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('Invalid metadata document')
    return value


def _local_inventory(root):
    """Bounded file-stat inventory. This does not read rights documents."""
    folder = root / 'Metadata'
    if folder.exists() and (folder.resolve() != folder or not folder.is_dir()):
        raise ValueError('Invalid metadata directory')
    paths, stamps, total = [], [], 0
    if folder.exists():
        for path in folder.iterdir():
            if path.suffix != '.json':
                continue
            if len(paths) >= _MAX_DOCUMENTS or path.is_symlink():
                raise ValueError('Invalid or excessive metadata inventory')
            stat = path.stat()
            if not path.is_file() or stat.st_size > _MAX_DOCUMENT:
                raise ValueError('Invalid metadata file')
            total += stat.st_size
            if total > _MAX_TOTAL_BYTES:
                raise ValueError('Metadata inventory byte limit reached')
            paths.append(path)
            stamps.append((path.name,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns,stat.st_ino))
    generation = hashlib.sha256(json.dumps(sorted(stamps)).encode()).hexdigest()
    return paths,generation


def _local_index(root):
    from src.rights_index import RightsIndex, validate_index
    paths,generation = _local_inventory(root)
    index = RightsIndex(root / '.rights-index.json')
    rebuild = not index.path.exists()
    if not rebuild:
        value = index.read()
        # Corruption never triggers an automatic permissive legacy fallback.
        validate_index(value,value.get('generation'),now=value.get('built_at'))
        rebuild = value['generation'] != generation or (value['expires_at'] is not None and time.time() >= value['expires_at'])
    if rebuild:
        def documents():
            for path in paths:
                yield path.name,_decode(path.read_bytes())
        value = index.rebuild(documents(),generation,complete=True,
                              current_generation=lambda:_local_inventory(root)[1])
    return value,generation


def _catalog_binding_matches(record,metadata,name,location):
    fields=record.get('fields')
    if not isinstance(fields,dict) or fields.get('Status')!='approved' or fields.get('Slug')!=name[:-5]:
        return False
    pointers=[]
    for key,field in (('standard','Location'),('original','High-Res Location')):
        variant=metadata.get(key)
        pointer=variant.get('location') if isinstance(variant,dict) else None
        current=fields.get(field)
        if pointer:
            pointers.append(pointer)
        if pointer and pointer!=current:
            return False
    if not pointers and location not in {fields.get('Location'),fields.get('High-Res Location')}:
        return False
    return True


def denial_for_location(location, config, get_sp_client, *, area=None, channel='web', today=None,
                        on_recorded=None,read_catalog_items=None):
    """Read only matched fresh rights after an authoritative identity lookup.

    Local file-stat fingerprints permit a complete automatic offline rebuild.
    Hosted mode requires an accepted prebuilt index plus fresh catalog approval.
    Unmapped hosted paths require an explicit complete-inventory legacy entry.
    """
    if not _safe_location(location):
        return 'Invalid image path.'
    allow_legacy = getattr(config,'ALLOW_LEGACY_UNVERIFIED_DELIVERY',False) is True
    try:
        if config.STORAGE_MODE == 'sharepoint':
            from src.rights_index_graph import GraphRightsIndex
            from src.rights_index import catalog_ids_for
            transport = GraphRightsIndex(config,get_sp_client())
            value,names,legacy = transport.lookup(location,area)
            if names:
                ids = catalog_ids_for(value,names)
                if read_catalog_items is None:
                    return 'Current catalog approval could not be verified.'
                records=read_catalog_items(ids)
                if not isinstance(records,list) or len(records)!=len(ids):
                    return 'Current catalog approval could not be verified.'
                records_by_id={}
                for record in records:
                    if not isinstance(record,dict) or record.get('id') not in ids or record.get('id') in records_by_id:
                        return 'Current catalog approval could not be verified.'
                    records_by_id[record['id']]=record
            if not names and not allow_legacy:
                return 'Usage rights have not been recorded. Request rights review.'
            documents = [(name,transport.read_sidecar(name)) for name in names]
            for name,metadata in documents:
                for record_id in value['catalog_ids'][name]:
                    if not _catalog_binding_matches(records_by_id[record_id],metadata,name,location):
                        return 'The catalog identity or approval changed. Prepare a new preview.'
            verify_generation = None
        else:
            from src.rights_index import lookup_index
            root = Path(config.IMAGE_FOLDER).resolve()
            value,generation = _local_index(root)
            names,legacy = lookup_index(value,location,area,expected_generation=generation)
            documents = []
            for name in names:
                path = root / 'Metadata' / name
                if path.is_symlink():
                    raise ValueError('Invalid sidecar path')
                metadata = _decode(path.read_bytes())
                metadata['_access_slug'] = name[:-5]
                documents.append((name,metadata))
            if not names and not allow_legacy:
                return 'Usage rights have not been recorded. Request rights review.'
            verify_generation = lambda:_local_inventory(root)[1] == generation
        for name,metadata in documents:
            if not _matches(metadata,location,area):
                return 'The image identity changed. Rebuild the rights index.'
            if metadata.get('rights') is not None and on_recorded is not None:
                on_recorded()
            denial = rights_denial(metadata.get('rights'),channel=channel,today=today,allow_legacy=allow_legacy)
            if denial:
                return denial
        if verify_generation is not None and not verify_generation():
            return 'The library changed during verification. Try again.'
    except Exception:
        return 'Current usage rights could not be verified. Try again or request review.'
    return None
