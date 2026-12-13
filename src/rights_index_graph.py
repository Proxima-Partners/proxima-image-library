"""Bounded read-only Graph transport for a prebuilt authoritative rights index.

The index and catalog generation are published only by separately authorized
writers. This module performs no publication. Runtime use requires the accepted
index path and generation in configuration. Tests inject HTTP without network.
"""
import json
from urllib.parse import quote, urlparse
import requests
from src.rights_index import (IndexUnavailable, validate_index, lookup_index,
                              MAX_INDEX_BYTES, MAX_DOCUMENT_BYTES, MAX_TOTAL_BYTES,
                              MAX_DOCUMENTS, catalog_ids_for, sidecar_id, valid_path)


class BoundedGraphReader:
    def __init__(self,client,*,http_get=None,max_requests=32,max_pages=10,max_bytes=MAX_TOTAL_BYTES):
        self.client=client
        self.http_get=http_get or requests.get
        self.max_requests=max_requests;self.max_pages=max_pages;self.max_bytes=max_bytes
        self.requests=0;self.bytes=0
        if getattr(client,'GRAPH_BASE',None) != 'https://graph.microsoft.com/v1.0':
            raise IndexUnavailable('Only the approved Microsoft Graph origin is supported.')
        self.base='https://graph.microsoft.com/v1.0'
        self.drive=str(client.drive_id)

    def _read(self,url,limit):
        graph_origin=urlparse(self.base).netloc
        initial=urlparse(url)
        if (initial.scheme!='https' or initial.netloc!=graph_origin or initial.username
                or initial.password or not initial.path.startswith('/v1.0/') or initial.fragment):
            raise IndexUnavailable('Invalid Graph request origin.')
        headers={**self.client._headers(),'Cache-Control':'no-cache'}
        for hop in range(4):
            if self.requests>=self.max_requests:raise IndexUnavailable('Graph request limit reached.')
            parsed=urlparse(url)
            if parsed.scheme!='https' or not parsed.netloc or parsed.username or parsed.password:
                raise IndexUnavailable('Invalid Graph response URL.')
            self.requests+=1
            response=self.http_get(url,headers=headers,timeout=15,stream=True,allow_redirects=False)
            try:
                if response.status_code in (301,302,303,307,308):
                    target=response.headers.get('Location','')
                    host=urlparse(target).hostname or ''
                    if not (host==graph_origin or any(host.endswith('.'+suffix) for suffix in ('sharepoint.com','sharepointonline.com','1drv.com','storage.live.com'))):
                        raise IndexUnavailable('Unaccepted Graph content redirect.')
                    url=target
                    headers={'Cache-Control':'no-cache'} # Never forward Graph bearer to content hosts.
                    continue
                response.raise_for_status()
                declared=response.headers.get('Content-Length')
                if declared and (int(declared)>limit or self.bytes+int(declared)>self.max_bytes):
                    raise IndexUnavailable('Graph response exceeds byte limit.')
                chunks=[];length=0
                for chunk in response.iter_content(chunk_size=65536):
                    length+=len(chunk);self.bytes+=len(chunk)
                    if length>limit or self.bytes>self.max_bytes:raise IndexUnavailable('Graph response exceeds byte limit.')
                    chunks.append(chunk)
                return b''.join(chunks)
            finally:
                response.close()
        raise IndexUnavailable('Graph redirect limit reached.')

    def read_file(self,path,limit=MAX_DOCUMENT_BYTES):
        if not valid_path(path):raise IndexUnavailable('Invalid metadata path.')
        return self._read(f'{self.base}/drives/{quote(self.drive,safe="")}/root:/{quote(path,safe="/")}:/content',limit)

    def metadata_pages(self,folder):
        if not valid_path(folder):raise IndexUnavailable('Invalid metadata folder.')
        url=f'{self.base}/drives/{quote(self.drive,safe="")}/root:/{quote(folder,safe="/")}:/children?$top=200'
        collection_path=urlparse(url).path
        count=0
        for page in range(self.max_pages):
            data=json.loads(self._read(url,MAX_DOCUMENT_BYTES))
            if not isinstance(data,dict) or not isinstance(data.get('value'),list):raise IndexUnavailable('Invalid Graph page.')
            count+=len(data['value'])
            if count>MAX_DOCUMENTS:raise IndexUnavailable('Metadata item limit reached.')
            yield data['value']
            url=data.get('@odata.nextLink')
            if not url:return
            if not isinstance(url,str):raise IndexUnavailable('Invalid Graph pagination link.')
            parsed=urlparse(url)
            if (parsed.scheme!='https' or parsed.netloc!='graph.microsoft.com'
                    or parsed.path!=collection_path or parsed.params or parsed.fragment
                    or parsed.username or parsed.password):
                raise IndexUnavailable('Graph pagination changed the metadata collection.')
        raise IndexUnavailable('Graph page limit reached before inventory completed.')


class GraphRightsIndex:
    def __init__(self,config,client,*,reader=None):
        self.config=config;self.reader=reader or BoundedGraphReader(client)
        self.path=getattr(config,'RIGHTS_INDEX_PATH','')
        self.generation=getattr(config,'RIGHTS_INDEX_GENERATION','')
        root=(getattr(config,'SHAREPOINT_IMAGE_FOLDER','') or '').strip('/')
        self.folder=root+'/Metadata' if root else 'Metadata'
        if not self.path or not valid_path(self.path) or not self.generation:
            raise IndexUnavailable('An accepted rights index path and generation are required.')
        if self.path!=self.folder+'/_rights-index.json':
            raise IndexUnavailable('Index must use the accepted metadata index location.')

    def lookup(self,location,area=None):
        raw=self.reader.read_file(self.path,MAX_INDEX_BYTES)
        value=validate_index(raw,self.generation)
        names,legacy=lookup_index(value,location,area,expected_generation=self.generation)
        identity_key=(area or '*')+'\x00'+location
        if identity_key not in value['aliases'] and not legacy:
            raise IndexUnavailable('Image identity is absent from the authoritative inventory.')
        if not names and not legacy:raise IndexUnavailable('Image identity is absent from the authoritative inventory.')
        if names:catalog_ids_for(value,names)
        return value,names,legacy

    def read_sidecar(self,name):
        if not sidecar_id(name):raise IndexUnavailable('Invalid sidecar ID.')
        value=json.loads(self.reader.read_file(self.folder+'/'+name,MAX_DOCUMENT_BYTES))
        if not isinstance(value,dict) or value.get('slug',name[:-5])!=name[:-5]:raise IndexUnavailable('Sidecar identity changed.')
        value['_access_slug']=name[:-5]
        return value


def build_from_reader(reader,folder,generation,*,catalog_records,legacy_paths=(),current_generation):
    """Prepare a complete index in memory, without uploading or publishing it.

    The caller supplies catalog records from the same accepted generation and
    configures the reader's total request/page/byte budget for this offline or
    separately authorized inventory. Any unfinished page or changed generation
    aborts construction. No partial index is returned.
    """
    from src.rights_index import build_index
    def documents():
        for page in reader.metadata_pages(folder):
            for item in page:
                if not isinstance(item,dict) or not isinstance(item.get('name'),str):
                    raise IndexUnavailable('Incomplete metadata identity inventory.')
                name=item['name']
                if name=='_rights-index.json' or not name.endswith('.json'):
                    continue
                if not sidecar_id(name):raise IndexUnavailable('Invalid metadata identity.')
                document=json.loads(reader.read_file(folder+'/'+name))
                yield name,document
    value=build_index(documents(),generation,complete=True,catalog_records=catalog_records,legacy_paths=legacy_paths)
    if current_generation()!=generation:raise IndexUnavailable('Source changed during inventory.')
    return value
