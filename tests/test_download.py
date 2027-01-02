"""download_data.get: complete files only, chunked hashing, no network."""
import hashlib
import pytest
import requests
import download_data


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    # retries back off with time.sleep; tests must not wait for real
    monkeypatch.setattr(download_data.time, 'sleep', lambda s: None)


class FakeResponse:
    def __init__(self, chunks, fail_after=None, status=200, headers=None):
        self.chunks, self.fail_after, self.status = chunks, fail_after, status
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @property
    def status_code(self):
        return self.status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f'{self.status}', response=self)

    def iter_content(self, chunk_size):
        for i, c in enumerate(self.chunks):
            if self.fail_after is not None and i >= self.fail_after:
                raise requests.ConnectionError('connection dropped')
            yield c


def test_downloads_and_hashes(tmp_path, monkeypatch):
    monkeypatch.setattr(download_data.requests, 'get', lambda *a, **k: FakeResponse([b'PAR1', b'PAR1']))
    row = download_data.get({'url': 'https://example.test/x/f.parquet'}, raw=tmp_path)
    assert (tmp_path / 'f.parquet').read_bytes() == b'PAR1PAR1'
    assert row == {'file': 'f.parquet', 'bytes': 8,
                   'sha256': hashlib.sha256(b'PAR1PAR1').hexdigest(),
                   'url': 'https://example.test/x/f.parquet'}


def test_interrupted_download_leaves_no_file(tmp_path, monkeypatch):
    monkeypatch.setattr(download_data.requests, 'get',
                        lambda *a, **k: FakeResponse([b'PAR1', b'PAR1'], fail_after=1))
    with pytest.raises(requests.ConnectionError):
        download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_http_error_leaves_no_file(tmp_path, monkeypatch):
    monkeypatch.setattr(download_data.requests, 'get', lambda *a, **k: FakeResponse([], status=404))
    with pytest.raises(requests.HTTPError):
        download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_existing_file_is_not_downloaded_again(tmp_path, monkeypatch):
    (tmp_path / 'f.parquet').write_bytes(b'PAR1oldPAR1')
    (tmp_path / 'z.csv').write_bytes(b'old')

    def boom(*a, **k):
        raise AssertionError('should not download')
    monkeypatch.setattr(download_data.requests, 'get', boom)
    row = download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert row['bytes'] == 11
    assert download_data.get({'url': 'https://example.test/z.csv'}, raw=tmp_path)['bytes'] == 3


def test_existing_parquet_that_is_not_parquet_is_downloaded_again(tmp_path, monkeypatch, capsys):
    (tmp_path / 'f.parquet').write_bytes(b'<html>Access Denied</html>')
    calls = []
    monkeypatch.setattr(download_data.requests, 'get', flaky([FakeResponse([b'PAR1', b'PAR1'])], calls))
    row = download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert calls == [1]
    assert (tmp_path / 'f.parquet').read_bytes() == b'PAR1PAR1'
    assert row['bytes'] == 8
    assert 'not a Parquet file' in capsys.readouterr().out


def flaky(responses, calls):
    def fake_get(*a, **k):
        calls.append(1)
        return responses[len(calls) - 1]
    return fake_get


def test_transient_failure_is_retried(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(download_data.requests, 'get', flaky(
        [FakeResponse([b'PAR1', b'PAR1'], fail_after=1), FakeResponse([], status=503), FakeResponse([b'PAR1', b'PAR1'])], calls))
    row = download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert len(calls) == 3
    assert row['bytes'] == 8
    assert sorted(x.name for x in tmp_path.iterdir()) == ['f.parquet']


def test_gives_up_after_the_last_try(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(download_data.requests, 'get', flaky([FakeResponse([], status=502)] * download_data.TRIES, calls))
    with pytest.raises(requests.HTTPError):
        download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert len(calls) == download_data.TRIES
    assert list(tmp_path.iterdir()) == []


def test_too_many_requests_is_retried_after_the_wait_the_server_asks(tmp_path, monkeypatch):
    calls, waits = [], []
    monkeypatch.setattr(download_data.time, 'sleep', waits.append)
    monkeypatch.setattr(download_data.requests, 'get', flaky(
        [FakeResponse([], status=429, headers={'Retry-After': '12'}), FakeResponse([b'PAR1', b'PAR1'])], calls))
    row = download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert len(calls) == 2 and row['bytes'] == 8
    assert waits == [12]


def test_retry_wait_caps_the_server_wait_and_falls_back_to_the_backoff():
    def err(status, headers):
        return requests.HTTPError(str(status), response=FakeResponse([], status=status, headers=headers))
    assert download_data.retry_wait(err(503, {'Retry-After': '86400'}), 1) == download_data.MAX_RETRY_AFTER
    # an HTTP date, or no header, uses the doubling backoff
    assert download_data.retry_wait(err(429, {'Retry-After': 'Wed, 21 Oct 2026 07:28:00 GMT'}), 2) == download_data.BACKOFF * 2
    assert download_data.retry_wait(requests.ConnectionError('dropped'), 3) == download_data.BACKOFF * 4


def test_client_error_is_not_retried(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(download_data.requests, 'get', flaky([FakeResponse([], status=404)] * 3, calls))
    with pytest.raises(requests.HTTPError):
        download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert len(calls) == 1


class CutResponse(FakeResponse):
    """The body stops early: requests raises ChunkedEncodingError, not ConnectionError."""
    def iter_content(self, chunk_size):
        yield b'ab'
        raise requests.exceptions.ChunkedEncodingError('Connection broken: IncompleteRead')


def test_body_cut_short_is_retried(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(download_data.requests, 'get', flaky([CutResponse([]), FakeResponse([b'PAR1', b'PAR1'])], calls))
    row = download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert len(calls) == 2
    assert row['bytes'] == 8
    assert sorted(x.name for x in tmp_path.iterdir()) == ['f.parquet']


def test_changed_files_names_a_revised_source_only():
    committed = [{'file': 'a.parquet', 'sha256': '1'}, {'file': 'b.parquet', 'sha256': '2'}]
    rows = [{'file': 'b.parquet', 'sha256': 'X'}, {'file': 'a.parquet', 'sha256': '1'},
            {'file': 'c.parquet', 'sha256': '3'}]  # c is new, not a change
    assert download_data.changed_files(rows, committed) == ['b.parquet']
    assert download_data.changed_files(committed, committed) == []
    assert download_data.changed_files(rows, []) == []


def test_body_shorter_than_content_length_is_retried(tmp_path, monkeypatch):
    calls = []
    short = FakeResponse([b'PAR1'], headers={'Content-Length': '8'})
    whole = FakeResponse([b'PAR1', b'PAR1'], headers={'Content-Length': '8'})
    monkeypatch.setattr(download_data.requests, 'get', flaky([short, whole], calls))
    row = download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert len(calls) == 2
    assert row['bytes'] == 8
    assert sorted(x.name for x in tmp_path.iterdir()) == ['f.parquet']


def test_body_always_short_leaves_no_file(tmp_path, monkeypatch):
    monkeypatch.setattr(download_data.requests, 'get',
                        lambda *a, **k: FakeResponse([b'ab'], headers={'Content-Length': '10'}))
    with pytest.raises(requests.exceptions.ChunkedEncodingError, match='2 of 10'):
        download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_compressed_body_is_not_checked_against_content_length(tmp_path, monkeypatch):
    gz = FakeResponse([b'abcdef'], headers={'Content-Length': '3', 'Content-Encoding': 'gzip'})
    monkeypatch.setattr(download_data.requests, 'get', lambda *a, **k: gz)
    row = download_data.get({'url': 'https://example.test/z.csv'}, raw=tmp_path)
    assert row['bytes'] == 6


def test_html_page_instead_of_parquet_is_refused(tmp_path, monkeypatch):
    page = FakeResponse([b'<html><body>Access Denied</body></html>'])
    monkeypatch.setattr(download_data.requests, 'get', lambda *a, **k: page)
    with pytest.raises(ValueError, match='did not send a Parquet file'):
        download_data.get({'url': 'https://example.test/f.parquet'}, raw=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_parquet_check_reads_both_ends(tmp_path):
    for body, ok in [(b'PAR1xxxxPAR1', True), (b'PAR1', False), (b'PAR1xxxxxxxx', False), (b'', False)]:
        (tmp_path / 'f.parquet').write_bytes(body)
        assert download_data.is_parquet(tmp_path / 'f.parquet') is ok, body
