"""Live source acquisition, operation identity, cleanup, and privacy."""
from datetime import datetime
import io
import json
import ssl
import zipfile
import urllib.error
from pathlib import Path

import pytest

from vcfcf_migrator import source
from vcfcf_migrator.desktop import Bridge
from vcfcf_migrator.ui import PageState
from fixtures.make_export_fixture import build_export_zip


class Reply(io.BytesIO):
    pass


class Opener:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        if request.full_url.endswith('/auth/token/release'):
            return Reply(b'')
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return Reply(reply if isinstance(reply, bytes) else json.dumps(reply).encode())


def status(ident='new', start=2, state='FINISHED'):
    return dict(id=ident, startTime=start, state=state, errorCode='NONE')


def replies():
    return [dict(token='test-token'), status('old', 1),
            dict(scope='CUSTOM', contentTypes=list(source.CONTENT_TYPES)),
            status(), build_export_zip(), status()]


def client(responses):
    opener = Opener(responses)
    return source.Client('https://operations.example', opener=opener, poll_interval=0, timeout=.02), opener


def test_download_scope_auth_and_cleanup():
    responses = replies()
    expected = responses[4]
    c, opener = client(responses)
    snapshot = c.acquire('user', 'private-password', 'local', 'Export1!password')
    path = snapshot.path
    try:
        assert path.read_bytes() == expected
        assert path.stat().st_mode & 0o777 == 0o600
        assert c.token is None
        assert 'authSource' not in json.loads(opener.requests[0].data)
        assert opener.requests[2].get_header('Encryptionpassword') == 'Export1!password'
        assert all(r.get_header('Authorization') == 'OpsToken test-token' for r in opener.requests[1:])
    finally:
        snapshot.close()
    assert not path.exists()


@pytest.mark.parametrize('url', ['http://operations.example', 'https://user:pass@operations.example',
                                'https://operations.example/a', 'https://operations.example/?token=x',
                                'https://operations.example/#x', 'https://operations.example:bad'])
def test_address_validation(url):
    with pytest.raises(source.SourceError):
        source.endpoint(url)


def test_no_redirects():
    assert source.NoRedirects().redirect_request(None, None, 302, '', {}, 'https://elsewhere.example') is None


def test_running_export_is_not_replaced():
    c, opener = client([dict(token='test'), status(state='RUNNING')])
    with pytest.raises(source.SourceError, match='Another export is running'):
        c.acquire('user', 'pass')
    assert len(opener.requests) == 3
    assert c.token is None


@pytest.mark.parametrize('position,replacement', [
    (2, dict(scope='CUSTOM', contentTypes=[{}])),
    (3, status(state='FAILED')),
    (3, dict(state='FINISHED')),
    (4, b'not a zip'),
    (5, status('other', 3)),
])
def test_bad_operation_or_download_preserves_privacy(position, replacement, monkeypatch, tmp_path):
    values = replies()
    values[position] = replacement
    monkeypatch.setattr(source.tempfile, 'tempdir', str(tmp_path))
    c, _ = client(values)
    with pytest.raises(source.SourceError) as error:
        c.acquire('user', 'private-password')
    assert 'private-password' not in str(error.value)
    assert c.token is None
    assert not list(tmp_path.iterdir())


def test_replaced_running_operation_is_refused():
    values = replies()[:3] + [status(state='RUNNING'), status('replacement', 3)]
    c, opener = client(values)
    with pytest.raises(source.SourceError, match='replaced'):
        c.acquire('user', 'password')
    assert not any(r.full_url.endswith('/zip') for r in opener.requests)


def test_stale_finished_export_is_not_downloaded():
    class Stale(Opener):
        def open(self, request, timeout):
            if len(self.requests) >= 3:
                self.requests.append(request)
                return Reply(json.dumps(status('old', 1)).encode())
            return super().open(request, timeout)
    opener = Stale(replies()[:3])
    c = source.Client('https://operations.example', opener=opener, poll_interval=0, timeout=.01)
    with pytest.raises(source.SourceError, match='timed out'):
        c.acquire('user', 'password')
    assert not any(r.full_url.endswith('/zip') for r in opener.requests)


def test_tls_failure_is_sanitized():
    c, _ = client([urllib.error.URLError(ssl.SSLError('private-password'))])
    with pytest.raises(source.SourceError) as error:
        c.acquire('user', 'private-password')
    assert 'private-password' not in str(error.value)


def test_download_limit_cleans_up(monkeypatch, tmp_path):
    monkeypatch.setattr(source, 'MAX_DOWNLOAD', 3)
    monkeypatch.setattr(source.tempfile, 'tempdir', str(tmp_path))
    c, _ = client(replies())
    with pytest.raises(source.SourceError, match='download limit'):
        c.acquire('user', 'password')
    assert not list(tmp_path.iterdir())


def test_native_action_keeps_secrets_out_of_logs_and_preserves_inventory(monkeypatch, tmp_path):
    monkeypatch.setenv('VCFCF_MIGRATOR_CONFIG_DIR', str(tmp_path / 'config'))
    export = tmp_path / 'fixture.zip'
    export.write_bytes(build_export_zip())
    log = tmp_path / 'private.jsonl'
    state = PageState(str(export), log_cli=str(log), log_level_cli='debug')
    old = state.graph
    values = dict(address='https://private-host.example', username='private-user',
                  password='private-password', export_password='private-export-password')
    class Broken:
        def __init__(self, *args, **kwargs):
            raise ValueError('private-password')
    monkeypatch.setattr(source, 'Client', Broken)
    result = Bridge(state).act('/connect', values)
    assert state.graph is old
    assert state.conn['error'] and 'private' not in state.conn['error'][1]
    state.save_support_report(str(tmp_path / 'shared.jsonl'))
    state.log.close()
    combined = result['html'] + log.read_text() + (tmp_path / 'shared.jsonl').read_text()
    assert all(value not in combined for value in values.values())


def test_snapshot_lifetime_and_output_location(monkeypatch, tmp_path):
    monkeypatch.setenv('VCFCF_MIGRATOR_CONFIG_DIR', str(tmp_path / 'config'))
    state = PageState()
    # The fixture export refers to things it does not hold, so the app asks the
    # source about them before signing out. This source cannot answer: each
    # question gets no reply, which must leave the download unharmed.
    unanswered = [urllib.error.URLError('no route')] * source.LOOKUP_LIMIT
    c, _ = client(replies() + unanswered)
    monkeypatch.setattr(source, 'Client', lambda *a, **k: c)
    form = dict(address='https://operations.example', username='user', password='pass', export_password='pass')
    state.clock = lambda: datetime(2026, 11, 12, 13, 5, 42)
    state.connect_source(form)
    assert not form
    assert not state.conn['error'] and state.screen == 'choose'
    downloaded = Path(state.zip_path)
    assert downloaded.exists()
    # A downloaded export has no file name of its own: the bundle is named
    # after the server and when it was fetched, and goes to Downloads like
    # every other bundle.
    assert state.default_out() == str(state.download_directory()
                                      / 'operations.example-2026-11-12-1305-bundle.zip')
    assert 'kept only while the app is open' in state.note.text
    state.open_export('missing.zip')
    assert downloaded.exists() and state.source_snapshot is not None
    assert state.open_error['kind'] == 'unreadable'
    export = tmp_path / 'fixture.zip'
    export.write_bytes(build_export_zip())
    state.open_export(str(export))
    assert not downloaded.exists()
    assert state.source_snapshot is None
    state.log.close()


def test_nested_export_budget_includes_dashboard_owner_containers(monkeypatch, tmp_path):
    nested = io.BytesIO()
    with zipfile.ZipFile(nested, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('dashboard.json', b'x' * 10000)
    outer = tmp_path / 'source.zip'
    with zipfile.ZipFile(outer, 'w') as archive:
        archive.writestr('dashboards/owner', nested.getvalue())
    monkeypatch.setattr(source, 'MAX_EXPANDED', 1024)
    with pytest.raises(source.SourceError, match='expanded-size limit'):
        source.validate_size(outer)


def test_legacy_negotiation_only_replays_the_initial_get():
    values = replies()
    values.insert(1, urllib.error.HTTPError('https://operations.example', 401, 'Unauthorized', {}, io.BytesIO(b'')))
    c, opener = client(values)
    snapshot = c.acquire('user', 'password')
    snapshot.close()
    assert opener.requests[1].get_header('Authorization') == 'OpsToken test-token'
    assert opener.requests[2].get_header('Authorization') == 'vRealizeOpsToken test-token'
    exports = [r for r in opener.requests if r.full_url.endswith('/content/operations/export') and r.data]
    assert len(exports) == 1
    assert opener.requests[-1].full_url.endswith('/auth/token/release')
    assert opener.requests[-1].get_method() == 'POST'


def _unauthorized():
    return urllib.error.HTTPError('https://operations.example', 401, 'Unauthorized', {}, io.BytesIO(b''))


def test_a_refused_password_is_a_refused_sign_in():
    c, _opener = client([_unauthorized()])
    with pytest.raises(source.SignInRefused):
        c.acquire('user', 'wrong-password')


def test_a_401_after_the_token_was_issued_is_not_a_refused_password():
    values = replies()
    values[1:2] = [_unauthorized(), _unauthorized()]
    c, opener = client(values)
    with pytest.raises(source.SourceError) as caught:
        c.acquire('user', 'password')
    assert not isinstance(caught.value, source.SignInRefused)
    assert 'session expired' in str(caught.value)
    assert opener.requests[-1].full_url.endswith('/auth/token/release')


def test_release_failure_does_not_discard_successful_snapshot():
    class FailedRelease(Opener):
        def open(self, request, timeout):
            if request.full_url.endswith('/auth/token/release'):
                raise OSError('private response detail')
            return super().open(request, timeout)
    c = source.Client('https://operations.example', opener=FailedRelease(replies()), poll_interval=0)
    snapshot = c.acquire('user', 'password')
    try:
        assert snapshot.path.exists()
        assert c.token is None
    finally:
        snapshot.close()
