"""Download the official TLC files listed in sources.json into data/raw."""
import json, pathlib, requests, concurrent.futures, hashlib, time
ROOT=pathlib.Path(__file__).parent
RAW=ROOT/'data/raw'
CHUNK=1<<20  # 1 MiB
# A dropped connection, a 5xx from the CDN or a 429 (too many requests) is usually
# gone on the next try; any other 4xx (wrong URL, file withdrawn) is not, so it fails at once.
TRIES=3
BACKOFF=5  # seconds; doubles after each failed try
MAX_RETRY_AFTER=300  # seconds; a longer Retry-After is capped so a run never sleeps for hours

def transient(err):
 # ChunkedEncodingError is the connection breaking in the middle of the body
 # (a short read); it is not a ConnectionError, so it used to fail at once.
 if isinstance(err,(requests.ConnectionError,requests.Timeout,requests.exceptions.ChunkedEncodingError)): return True
 resp=getattr(err,'response',None)
 return isinstance(err,requests.HTTPError) and resp is not None and (resp.status_code>=500 or resp.status_code==429)

def retry_wait(err, attempt):
 """Seconds to wait before the next try: the server's Retry-After when it gives a number of
 seconds (as a 429 or 503 often does), capped at MAX_RETRY_AFTER, else the doubling backoff."""
 resp=getattr(err,'response',None)
 after=str((getattr(resp,'headers',None) or {}).get('Retry-After','')).strip()
 if after.isdigit(): return min(int(after),MAX_RETRY_AFTER)
 return BACKOFF*2**(attempt-1)

def sha256_file(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for block in iter(lambda: f.read(CHUNK), b''): h.update(block)
 return h.hexdigest()

def is_parquet(p):
 size=p.stat().st_size
 if size<8: return False
 with open(p,'rb') as f:
  start=f.read(4); f.seek(size-4); end=f.read(4)
 return start==end==b'PAR1'

def get(item, raw=None):
 raw=raw or RAW
 url=item['url']; name=url.rsplit('/',1)[-1]; p=raw/name
 # A .parquet saved before the PAR1 check existed may be an HTML error page that
 # the CDN sent with a 200; keeping it would fail much later, inside DuckDB.
 if name.endswith('.parquet') and p.exists() and not is_parquet(p):
  print(f'{name}: the file on disk is not a Parquet file; downloading it again',flush=True)
  p.unlink()
 for attempt in range(1,TRIES+1):
  if p.exists(): break
  # Stream to a .part file and rename only when complete, so an interrupted
  # download is never mistaken for a finished file on the next run.
  part=p.with_name(p.name+'.part')
  try:
   with requests.get(url,timeout=180,stream=True) as r:
    r.raise_for_status()
    with open(part,'wb') as f:
     for block in r.iter_content(chunk_size=CHUNK): f.write(block)
    # requests does not check the body against Content-Length when streaming: a
    # connection closed early can end the loop quietly and leave a short file.
    # With Content-Encoding (gzip) the length counts the compressed bytes, so skip it.
    headers=getattr(r,'headers',None) or {}
    expected=headers.get('Content-Length')
    got=part.stat().st_size
    if expected is not None and expected.isdigit() and headers.get('Content-Encoding','identity')=='identity' and got!=int(expected):
     raise requests.exceptions.ChunkedEncodingError(f'got {got} of {expected} bytes')
    # A CDN or a proxy can answer 200 with an HTML error page; a Parquet file
    # starts and ends with PAR1, so anything else is refused before it is saved.
    if name.endswith('.parquet') and not is_parquet(part):
     with open(part,'rb') as f: head=f.read(16)
     raise ValueError(f'{name}: the server did not send a Parquet file (it starts with {head!r})')
   part.replace(p)
  except requests.RequestException as err:
   if attempt==TRIES or not transient(err): raise
   wait=retry_wait(err,attempt)
   print(f'{name}: {err}; retrying in {wait}s ({attempt}/{TRIES})',flush=True)
   time.sleep(wait)
  finally:
   part.unlink(missing_ok=True)
 return {'file':name,'bytes':p.stat().st_size,'sha256':sha256_file(p),'url':url}

def changed_files(rows, committed):
 """Files whose checksum differs from the committed manifest (new files are not changes).

 The TLC sometimes republishes a month with corrected rows. Writing the new checksums over the
 committed ones would hide that every number in reports/ came from the old file."""
 old={r['file']:r['sha256'] for r in committed}
 return sorted(r['file'] for r in rows if r['file'] in old and old[r['file']]!=r['sha256'])

if __name__=='__main__':
 RAW.mkdir(parents=True,exist_ok=True)
 sources=json.loads((ROOT/'sources.json').read_text())
 with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
  rows=list(ex.map(get,sources))
 manifest=ROOT/'download_manifest.json'
 changed=changed_files(rows,json.loads(manifest.read_text())) if manifest.exists() else []
 if changed:
  raise SystemExit('download_manifest.json left as it is; these files differ from the committed '
                   f'checksums (the source was revised?): {", ".join(changed)}. Review the change '
                   'before updating the manifest and rebuilding the reports.')
 manifest.write_text(json.dumps(rows,indent=2))
 for r in rows: print(r['file'],r['bytes'])
