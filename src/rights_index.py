"""Complete, versioned reverse index of asset paths to rights sidecars.

Only identity mappings are cached. Rights documents are read fresh on delivery.
Index publication is atomic and rebuilds reject an obsolete source generation.
"""
import fcntl
import hashlib
import json
import os
import re
import time
from pathlib import Path, PurePosixPath
from contextlib import contextmanager

SCHEMA = 1
MAX_DOCUMENTS = 10000
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 32 * 1024 * 1024
MAX_INDEX_BYTES = 16 * 1024 * 1024
MAX_AGE = 3600
AREAS = {'standard': 'WebP', 'hero': 'Hero', 'original': 'High-Res'}


class IndexUnavailable(ValueError):
    pass


def valid_path(value):
    return (isinstance(value,str) and 0<len(value)<=2048 and '\\' not in value
            and '\x00' not in value and not PurePosixPath(value).is_absolute()
            and '..' not in PurePosixPath(value).parts and value != '.')


def sidecar_id(value):
    return isinstance(value,str) and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,127}\.json',value)


def encoded(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()


def _digest(value):
    return hashlib.sha256(encoded({k:v for k,v in value.items() if k!='digest'})).hexdigest()


def _key(location,area=None):
    return (area or '*')+'\x00'+location


def build_index(documents,generation,*,complete=False,legacy_paths=(),catalog_records=(),now=None,ttl=None):
    """documents yields (safe sidecar filename, parsed document) pairs."""
    if not complete or not isinstance(generation,str) or not generation or len(generation)>256:
        raise IndexUnavailable('A complete inventory and source generation are required.')
    if ttl is not None and (isinstance(ttl,bool) or not isinstance(ttl,(int,float)) or not 0<ttl<=MAX_AGE):
        raise IndexUnavailable('Invalid index validity interval.')
    aliases,stems,seen={}, {}, set()
    total=0
    for count,(name,document) in enumerate(documents,1):
        if count>MAX_DOCUMENTS or not sidecar_id(name) or name in seen or not isinstance(document,dict):
            raise IndexUnavailable('Invalid or incomplete metadata inventory.')
        raw=encoded(document);total+=len(raw)
        if len(raw)>MAX_DOCUMENT_BYTES or total>MAX_TOTAL_BYTES:
            raise IndexUnavailable('Metadata inventory exceeds its byte limit.')
        seen.add(name)
        slug=name[:-5]
        if document.get('slug',slug)!=slug:
            raise IndexUnavailable('Sidecar identity conflicts with its filename.')
        stems.setdefault(slug,[]).append(name)
        for key,area in AREAS.items():
            variant=document.get(key)
            if variant is None: continue
            if not isinstance(variant,dict): raise IndexUnavailable('Invalid variant metadata.')
            loc=variant.get('location')
            if loc:
                if not valid_path(loc):raise IndexUnavailable('Invalid variant path.')
                for kind in (area,None): aliases.setdefault(_key(loc,kind),[]).append(name)
            png=variant.get('png')
            if png is not None:
                if key=='original' or not isinstance(png,dict): raise IndexUnavailable('Invalid PNG variant.')
                loc=png.get('location')
                if loc:
                    if not valid_path(loc):raise IndexUnavailable('Invalid PNG variant path.')
                    for kind in ({'standard':'PNG','hero':'Hero-PNG'}[key],None):aliases.setdefault(_key(loc,kind),[]).append(name)
    legacy=[]
    for value in legacy_paths:
        if not isinstance(value,dict) or not valid_path(value.get('location')):
            raise IndexUnavailable('Invalid explicit legacy inventory.')
        legacy.append(_key(value['location'],value.get('area')))
        if len(legacy)>MAX_DOCUMENTS:raise IndexUnavailable('Legacy inventory exceeds limit.')
    catalog_ids={name:[] for name in seen}
    for count,record in enumerate(catalog_records,1):
        if count>MAX_DOCUMENTS or not isinstance(record,dict) or not isinstance(record.get('id'),str):
            raise IndexUnavailable('Invalid catalog inventory.')
        fields=record.get('fields',{})
        if not isinstance(fields,dict):raise IndexUnavailable('Invalid catalog fields.')
        canonical=set(stems.get(str(fields.get('Slug','')),[]))
        matched=set(canonical)
        pointer_groups=[]
        for field in ('Location','High-Res Location'):
            location=fields.get(field)
            if isinstance(location,str):
                if location and not valid_path(location):raise IndexUnavailable('Invalid catalog variant path.')
                pointers=set(aliases.get(_key(location),[]))
                if pointers:
                    pointer_groups.append(pointers)
                    if canonical and not canonical & pointers:
                        raise IndexUnavailable('Catalog slug conflicts with its variant pointer.')
                    matched.update(pointers)
                if canonical and location:
                    area='WebP' if field=='Location' else 'High-Res'
                    for kind in (area,None):
                        aliases.setdefault(_key(location,kind),[]).extend(canonical)
        if not canonical and pointer_groups and not set.intersection(*pointer_groups):
            raise IndexUnavailable('Catalog pointers identify different assets.')
        for name in matched:catalog_ids[name].append(record['id'])
    timestamp=time.time() if now is None else now
    result=dict(schema=SCHEMA,generation=generation,complete=True,built_at=timestamp,validity='generation' if ttl is None else 'timed',expires_at=None if ttl is None else timestamp+ttl,
                aliases={key:sorted(set(values)) for key,values in aliases.items()},stems=stems,
                sidecars=sorted(seen),legacy=sorted(set(legacy)),catalog_ids={key:sorted(set(values)) for key,values in catalog_ids.items()})
    result['digest']=_digest(result)
    if len(encoded(result))>MAX_INDEX_BYTES:raise IndexUnavailable('Index exceeds byte limit.')
    return result


def validate_index(value,expected_generation,*,now=None):
    if isinstance(value,(bytes,str)):
        if len(value)>MAX_INDEX_BYTES:raise IndexUnavailable('Index exceeds byte limit.')
        try:value=json.loads(value)
        except (ValueError,TypeError) as error:raise IndexUnavailable('Invalid index JSON.') from error
    if not isinstance(value,dict) or value.get('schema')!=SCHEMA or value.get('complete') is not True:
        raise IndexUnavailable('A complete supported index is required.')
    if not isinstance(expected_generation,str) or not expected_generation or value.get('generation')!=expected_generation:
        raise IndexUnavailable('Index generation changed. Rebuild the index.')
    timestamp=time.time() if now is None else now
    try:
        built=value['built_at']
        if isinstance(built,bool) or not isinstance(built,(int,float)) or not built<=timestamp:
            raise IndexUnavailable('Index construction time is invalid.')
        if value.get('validity')=='generation':
            if value.get('expires_at') is not None:
                raise IndexUnavailable('Invalid generation-bound index interval.')
        elif value.get('validity')=='timed':
            expires=value.get('expires_at')
            if isinstance(expires,bool) or not isinstance(expires,(int,float)) or not 0 < expires-built <= MAX_AGE or not timestamp<expires:
                raise IndexUnavailable('Index is stale.')
        else:
            raise IndexUnavailable('Invalid index validity policy.')
        if value.get('digest')!=_digest(value):raise IndexUnavailable('Index checksum is invalid.')
        names=value['sidecars']
        if not isinstance(names,list) or len(names)>MAX_DOCUMENTS or len(names)!=len(set(names)) or not all(sidecar_id(n) for n in names):
            raise IndexUnavailable('Invalid sidecar inventory.')
        for group in ('aliases','stems'):
            if not isinstance(value[group],dict):raise IndexUnavailable('Invalid alias inventory.')
            for key,items in value[group].items():
                if not isinstance(key,str) or not isinstance(items,list) or not items or not set(items)<=set(names):
                    raise IndexUnavailable('Invalid alias reference.')
        if not isinstance(value.get('catalog_ids'),dict) or set(value['catalog_ids'])!=set(names):
            raise IndexUnavailable('Missing catalog identity inventory.')
        for ids in value['catalog_ids'].values():
            if not isinstance(ids,list) or not all(isinstance(i,str) and 0<len(i)<=256 for i in ids):
                raise IndexUnavailable('Invalid catalog identity.')
        if not isinstance(value['legacy'],list) or not all(isinstance(k,str) for k in value['legacy']):
            raise IndexUnavailable('Invalid legacy inventory.')
    except (KeyError,TypeError,OverflowError) as error:
        raise IndexUnavailable('Invalid index structure.') from error
    return value


def lookup_index(value,location,area=None,*,expected_generation,now=None):
    value=validate_index(value,expected_generation,now=now)
    if not valid_path(location):raise IndexUnavailable('Invalid image path.')
    names=set(value['stems'].get(PurePosixPath(location).stem,[]))
    names.update(value['aliases'].get(_key(location,area),[]))
    if area is None: names.update(value['aliases'].get(_key(location),[]))
    legacy=_key(location,area) in value['legacy'] or _key(location) in value['legacy']
    return sorted(names),legacy


def catalog_ids_for(value,names):
    result=set()
    for name in names:
        ids=value.get('catalog_ids',{}).get(name,[])
        if not ids:raise IndexUnavailable('Matched sidecar has no accepted catalog identity.')
        result.update(ids)
    if len(result)>8:raise IndexUnavailable('Too many catalog identities for one asset.')
    return sorted(result)


class RightsIndex:
    def __init__(self,path):self.path=Path(path)

    @contextmanager
    def locked(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.path.with_suffix('.lock').open('a+') as stream:
            fcntl.flock(stream,fcntl.LOCK_EX)
            yield

    def read(self):
        if self.path.is_symlink() or self.path.stat().st_size>MAX_INDEX_BYTES:
            raise IndexUnavailable('Invalid index file.')
        return json.loads(self.path.read_bytes())

    def rebuild(self,documents,generation,*,complete=False,current_generation=None,**kwargs):
        # Build and publish under one lock. A second process never sees a partial file.
        with self.locked():
            value=build_index(documents,generation,complete=complete,**kwargs)
            if current_generation is not None and current_generation()!=generation:
                raise IndexUnavailable('Source changed during index construction.')
            temporary=self.path.with_suffix('.tmp')
            with temporary.open('wb') as stream:
                os.chmod(temporary,0o600);stream.write(encoded(value));stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,self.path)
            return value

    def lookup(self,location,area=None,*,expected_generation,now=None):
        return lookup_index(self.read(),location,area,expected_generation=expected_generation,now=now)
