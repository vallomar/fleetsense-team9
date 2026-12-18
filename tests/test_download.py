"""download_data.get: complete files only, chunked hashing, no network."""
import hashlib
import pytest
import requests
import download_data


class FakeResponse:
    def __init__(self, chunks, fail_after=None, status=200):
        self.chunks, self.fail_after, self.status = chunks, fail_after, status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f'{self.status}')

    def iter_content(self, chunk_size):
        for i, c in enumerate(self.chunks):
            if self.fail_after is not None and i >= self.fail_after:
                raise requests.ConnectionError('connection dropped')
            yield c


def test_downloads_and_hashes(tmp_path, monkeypatch):
    monkeypatch.setattr(download_data.requests, 'get', lambda *a, **k: FakeResponse([b'ab', b'cd']))
    row = download_data.get({'url': 'https://example.test/x/f.parquet'}, raw=tmp_path)
    assert (tmp_path / 'f.parquet').read_bytes() == b'abcd'
    assert row == {'file': 'f.parquet', 'bytes': 4,
                   'sha256': hashlib.sha256(b'abcd').hexdigest(),
                   'url': 'https://example.test/x/f.parquet'}


def test_interrupted_download_leaves_no_file(tmp_path, monkeypatch):
    monkeypatch.setattr(download_data.requests, 'get',
                        lambda *a, **k: FakeResponse([b'ab', b'cd'], fail_after=1))
    with pytest.raises(requests.ConnectionError):
        download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_http_error_leaves_no_file(tmp_path, monkeypatch):
    monkeypatch.setattr(download_data.requests, 'get', lambda *a, **k: FakeResponse([], status=404))
    with pytest.raises(requests.HTTPError):
        download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_existing_file_is_not_downloaded_again(tmp_path, monkeypatch):
    (tmp_path / 'f.parquet').write_bytes(b'old')

    def boom(*a, **k):
        raise AssertionError('should not download')
    monkeypatch.setattr(download_data.requests, 'get', boom)
    row = download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert row['bytes'] == 3
