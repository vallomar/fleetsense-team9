"""Download the official TLC files listed in sources.json into data/raw."""
import json, pathlib, requests, concurrent.futures, hashlib
ROOT=pathlib.Path(__file__).parent
RAW=ROOT/'data/raw'
CHUNK=1<<20  # 1 MiB

def sha256_file(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for block in iter(lambda: f.read(CHUNK), b''): h.update(block)
 return h.hexdigest()

def get(item, raw=None):
 raw=raw or RAW
 url=item['url']; name=url.rsplit('/',1)[-1]; p=raw/name
 if not p.exists():
  # Stream to a .part file and rename only when complete, so an interrupted
  # download is never mistaken for a finished file on the next run.
  part=p.with_name(p.name+'.part')
  try:
   with requests.get(url,timeout=180,stream=True) as r:
    r.raise_for_status()
    with open(part,'wb') as f:
     for block in r.iter_content(chunk_size=CHUNK): f.write(block)
   part.replace(p)
  finally:
   part.unlink(missing_ok=True)
 return {'file':name,'bytes':p.stat().st_size,'sha256':sha256_file(p),'url':url}

if __name__=='__main__':
 RAW.mkdir(parents=True,exist_ok=True)
 sources=json.loads((ROOT/'sources.json').read_text())
 (ROOT/'sources.json').write_text(json.dumps(sources,indent=2))
 with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
  rows=list(ex.map(get,sources))
 (ROOT/'download_manifest.json').write_text(json.dumps(rows,indent=2))
 for r in rows: print(r['file'],r['bytes'])
