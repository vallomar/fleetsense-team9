"""The committed source list, download manifest and load counts must tell one story.

These files are the provenance trail for every number in reports/: if a URL,
checksum or month is added to one and not the others, the trail breaks quietly.
"""
import csv
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
OFFICIAL = 'https://d37ci6vzurychx.cloudfront.net/'


def sources():
    return json.loads((ROOT / 'sources.json').read_text())


def manifest():
    return {r['file']: r for r in json.loads((ROOT / 'download_manifest.json').read_text())}


def test_every_source_is_an_official_https_url():
    for item in sources():
        assert item['url'].startswith(OFFICIAL), item['url']


def test_no_source_is_listed_twice():
    names = [s['url'].rsplit('/', 1)[-1] for s in sources()]
    assert len(names) == len(set(names))


def test_manifest_covers_exactly_the_sources():
    assert sorted(s['url'].rsplit('/', 1)[-1] for s in sources()) == sorted(manifest())
    for name, row in manifest().items():
        assert re.fullmatch(r'[0-9a-f]{64}', row['sha256']), name
        assert row['url'].endswith('/' + name)


def test_loaded_files_match_downloaded_checksums():
    m = manifest()
    with open(ROOT / 'reports' / 'quality_counts.csv', newline='') as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 12
    for r in rows:
        assert r['sha256'] == m[r['file']]['sha256'], r['file']
        assert int(r['rows_in']) == int(r['rows_loaded']) + int(r['rows_quarantined']), r['file']
