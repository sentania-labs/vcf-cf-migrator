"""Acquire a private Operations export snapshot with session-only credentials.

The API exposes the latest export, not an operation-specific download URL.
Require a new operation after acceptance and an unchanged ID before and after
its download. The account must not be used for another export concurrently.

Three things here follow ideas from Brock Peterson's VCF Operations dashboard
exporter (see ACKNOWLEDGEMENTS.md; the ideas, none of the code): waiting when
the server reports the export finished a moment before the ZIP can be
fetched, carrying on without a content type an older build does not know,
and asking the source about references the export leaves unexplained while
the session is still open.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
import re
import socket
import ssl
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

REQUIRED_TYPES = (
    'DASHBOARDS', 'VIEW_DEFINITIONS', 'SUPER_METRICS', 'CUSTOM_GROUPS',
    'SYMPTOM_DEFINITIONS', 'ALERT_DEFINITIONS', 'RECOMMENDATION_DEFINITIONS',
    'REPORT_DEFINITIONS', 'NOTIFICATION_RULES', 'OUTBOUND_SETTINGS', 'PAYLOAD_TEMPLATES',
)
# Asked for as well, and given up one at a time when the source refuses the
# request: CUSTOM_PROFILES is in the 8.10 API reference and not in the 8.6
# one, so an older build does not know it. Oldest first; the newest is given
# up first when the refusal does not say which type it is about.
OPTIONAL_TYPES = ('CONFIG_FILES', 'CUSTOM_PROFILES')
CONTENT_TYPES = REQUIRED_TYPES + OPTIONAL_TYPES
# What each optional type is called when a person is told it was left out.
TYPE_NAMES = {'CONFIG_FILES': 'configuration files', 'CUSTOM_PROFILES': 'custom profiles'}
MAX_DOWNLOAD = 256 * 1024 * 1024
MAX_EXPANDED = 1024 * 1024 * 1024
# How long to keep asking for a ZIP the server has reported finished and is
# not handing over yet, and the error it answers with meanwhile.
ZIP_READY_WAIT = 60
ZIP_NOT_READY = 1517
# Asking the source about references the export does not satisfy: how many,
# for how long in all, and how long any one answer may take.
LOOKUP_LIMIT = 200
LOOKUP_SECONDS = 60
LOOKUP_TIMEOUT = 10
# Where the source answers for one object of each kind, by its identifier.
LOOKUP_PATHS = {
    'supermetric': '/supermetrics/',
    'customprofile': '/resources/profiles/',
    'symptom': '/symptomdefinitions/',
    'alert': '/alertdefinitions/',
    'recommendation': '/recommendations/',
}
_UUID = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')


class SourceError(Exception):
    """A safe message that contains no response body, URL, or credentials."""


class CertificateProblem(SourceError):
    """The server's certificate could not be verified. Told apart from every
    other failure so the sign-in screen can offer the two ways past it."""


class SignInRefused(SourceError):
    """The server answered, and did not accept the user name or password."""


class Cancelled(SourceError):
    """The person cancelled. Nothing was loaded."""


class _SessionEnded(Exception):
    """The source answered 401 while asking about references. Internal."""


class _Refused(Exception):
    """The server answered 400 or 422, with what it said about why.

    Internal: the text is read for a content type name or an error code and
    never shown, logged or passed on.
    """

    def __init__(self, code, text):
        super().__init__('refused')
        self.code = code
        self.text = text

    @property
    def not_ready(self):
        return bool(re.search(r'apiErrorCode\W{0,6}%d\b' % ZIP_NOT_READY, self.text))


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Snapshot:
    def __init__(self):
        self._directory = tempfile.TemporaryDirectory(prefix='vcfcf-source-')
        self.path = Path(self._directory.name) / 'operations-export.zip'

    def close(self):
        self._directory.cleanup()


def endpoint(value):
    try:
        parsed = urllib.parse.urlsplit(value.strip())
        port = parsed.port
    except ValueError:
        raise SourceError('Type a valid HTTPS address of VCF Operations.') from None
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment
            or parsed.path.rstrip('/') not in ('', '/suite-api', '/suite-api/api')):
        raise SourceError('Use the HTTPS VCF Operations address without credentials, query, or page path.')
    return urllib.parse.urlunsplit(('https', parsed.netloc, '/suite-api/api', '', ''))


def validate_size(path):
    """Bound expanded content across nested Operations containers before parsing."""
    remaining = MAX_EXPANDED

    def check(archive, depth):
        nonlocal remaining
        members = archive.infolist()
        remaining -= sum(member.file_size for member in members)
        if remaining < 0:
            raise SourceError('The export exceeds the expanded-size limit. Export less content.')
        for member in members:
            if member.is_dir():
                continue
            with archive.open(member) as stream:
                prefix = stream.read(4)
                if prefix not in (b'PK\x03\x04', b'PK\x05\x06'):
                    continue
                if depth >= 4:
                    raise SourceError('The export contains too many nested archives. Use a manual export.')
                payload = prefix + stream.read()
            with zipfile.ZipFile(io.BytesIO(payload)) as nested:
                check(nested, depth + 1)

    with zipfile.ZipFile(path) as archive:
        check(archive, 0)


def tls_context(ca_file='', ignore_ssl=False):
    """Create the TLS policy used by every Operations request."""
    if ignore_ssl:
        return ssl._create_unverified_context()
    try:
        return ssl.create_default_context(cafile=ca_file or None)
    except (OSError, ssl.SSLError):
        raise SourceError('The certificate authority file cannot be read. Select a valid PEM file.') from None


class Client:
    def __init__(self, address, ca_file='', opener=None, progress=None,
                 timeout=300, poll_interval=1, ignore_ssl=False, request_timeout=30,
                 cancelled=None):
        self.base = endpoint(address)
        # Asked between requests, between polls and between downloaded chunks.
        # A request already on the wire runs to its own timeout.
        self.cancelled = cancelled or (lambda: False)
        self.token = None
        self.auth_scheme = 'OpsToken'
        self.try_legacy = True
        self.progress = progress or (lambda text: None)
        self.request_timeout = request_timeout
        self.timeout = timeout
        self.poll_interval = poll_interval
        # The optional content types this source refused, for the person to be told.
        self.dropped_types = ()
        # kind -> whether the source answers at all where that kind is looked up
        self._lookup_routes = {}
        context = tls_context(ca_file, ignore_ssl)
        self.opener = opener or urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=context), NoRedirects())

    def _check_cancelled(self):
        if self.cancelled():
            raise Cancelled('Cancelled. Nothing was downloaded.')

    def _request(self, path, data=None, extra_headers=None, refusable=False):
        """*refusable* hands a 400 or 422 back as ``_Refused`` with the
        server's reason, for the two requests that can act on it."""
        if path != '/auth/token/release':
            self._check_cancelled()
        headers = {'Accept': 'application/json', 'Content-Type': 'application/json'}
        if self.token:
            headers['Authorization'] = self.auth_scheme + ' ' + self.token
        headers.update(extra_headers or {})
        request = urllib.request.Request(self.base + path, headers=headers,
                                         data=json.dumps(data).encode() if data is not None else None)
        try:
            return self.opener.open(request, timeout=self.request_timeout)
        except urllib.error.HTTPError as exc:
            code = exc.code
            text = ''
            if refusable and code in (400, 422):
                try:
                    text = exc.read(64 * 1024).decode('utf-8', 'replace')
                except (OSError, ValueError):
                    text = ''
            exc.close()
            if refusable and code in (400, 422):
                raise _Refused(code, text) from None
            if (code == 401 and self.token and self.try_legacy
                    and path == '/content/operations/export' and data is None):
                # Negotiate only on the first read, never retry an export POST.
                self.try_legacy = False
                self.auth_scheme = 'vRealizeOpsToken'
                return self._request(path)
            messages = {
                401: 'Authentication failed (HTTP 401) or the session expired. Check the credentials and the authentication source.',
                403: 'VCF Operations refused the request (HTTP 403). Check the export permissions and whether another content job is running.',
                404: 'This VCF Operations does not offer the content export API (HTTP 404).',
                429: 'VCF Operations is busy (HTTP 429). Wait before connecting again.',
            }
            if code == 401 and path == '/auth/token/acquire':
                raise SignInRefused(messages[401]) from None
            raise SourceError(messages.get(code, 'VCF Operations could not complete the request. The export was not retried.')) from None
        except (urllib.error.URLError, ssl.SSLError, OSError, socket.timeout) as exc:
            reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise CertificateProblem('Certificate verification failed. Select a trusted certificate authority file or check the server certificate.') from None
            raise SourceError('Connection failed. Check the address, the certificate authority file, the network and the availability of the source. If an export had started, check its status before retrying.') from None

    def _json(self, path, data=None, extra_headers=None, refusable=False):
        try:
            with self._request(path, data, extra_headers, refusable) as response:
                raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError('oversized response')
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError('unexpected response')
            return value
        except SourceError:
            raise
        except (ValueError, OSError, UnicodeError):
            raise SourceError('VCF Operations returned an unreadable response. Nothing was changed.') from None

    def _status(self):
        status = self._json('/content/operations/export')
        if status.get('state') not in ('NOT_INITIALIZED', 'INITIALIZED', 'RUNNING', 'FAILED', 'FINISHED'):
            raise SourceError('VCF Operations returned an unknown export state. Use a manually downloaded ZIP.')
        return status

    @staticmethod
    def _identity(status):
        ident, started = status.get('id'), status.get('startTime')
        if not isinstance(ident, str) or not ident or not isinstance(started, int) or isinstance(started, bool):
            raise SourceError('VCF Operations did not identify the export reliably. Use a manually downloaded ZIP.')
        return ident, started

    def login_sources(self):
        value = self._json('/auth/sources').get('sources')
        if not isinstance(value, list):
            raise SourceError('VCF Operations returned an unreadable list of authentication sources.')
        return [item['name'] for item in value if isinstance(item, dict)
                and isinstance(item.get('name'), str) and item['name']]

    def authenticate(self, username, password, auth_source=''):
        credentials = {'username': username, 'password': password}
        # Normalize only the built-in Local/blank aliases. Directory and SSO
        # names come from the server or manual entry and must travel verbatim.
        if auth_source and auth_source.strip().lower() not in ('', 'local'):
            credentials['authSource'] = auth_source
        try:
            result = self._json('/auth/token/acquire', credentials)
        finally:
            credentials.clear()
        token = result.get('token')
        if not isinstance(token, str) or not token:
            raise SourceError('VCF Operations did not return a usable session token.')
        self.token = token
        result.clear()

    def release(self):
        if self.token:
            try:
                with self._request('/auth/token/release', data={}):
                    pass
            except Exception:
                pass
        self.token = None

    def test_connection(self, username, password, auth_source=''):
        if not username or not password:
            raise SourceError('Type the user name and password.')
        try:
            self.authenticate(username, password, auth_source)
            self._json('/versions/current')
        finally:
            self.release()

    def _pause(self):
        """Wait one poll interval, in short steps so a cancel is noticed."""
        deadline = time.monotonic() + self.poll_interval
        while True:
            self._check_cancelled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(remaining, 0.2))

    def _request_export(self, extra):
        """Ask for the export, giving up an optional content type the source
        refuses and nothing else.

        A 400 means the request was turned down before any job began, so
        asking again with a shorter list cannot start two exports. Everything
        else about the answer is held to exactly what was asked, as before.
        """
        wanted = list(CONTENT_TYPES)
        dropped = []
        refused = 'VCF Operations did not accept the requested content scope. Use a manual export.'
        while True:
            try:
                accepted = self._json('/content/operations/export',
                                      {'scope': 'CUSTOM', 'contentTypes': list(wanted)}, extra,
                                      refusable=True)
                break
            except _Refused as exc:
                optional = [item for item in wanted if item in OPTIONAL_TYPES]
                if not optional:
                    raise SourceError(refused) from None
                # A refusal that names one optional type is about that type. One
                # that names several is usually listing the values it accepts,
                # so it settles nothing and the newest goes first.
                named = [item for item in optional if item in exc.text]
                for item in (named if len(named) == 1 else optional[-1:]):
                    wanted.remove(item)
                    dropped.append(item)
        types = accepted.get('contentTypes')
        if (accepted.get('scope') != 'CUSTOM' or not isinstance(types, list)
                or not all(isinstance(item, str) for item in types)):
            raise SourceError(refused)
        # A build can also take the request and leave out a type it does not
        # know. That is the same outcome, said the same way.
        left_out = set(wanted) - set(types)
        if set(types) - set(wanted) or not left_out <= set(OPTIONAL_TYPES):
            raise SourceError(refused)
        dropped.extend(item for item in wanted if item in left_out)
        self.dropped_types = tuple(item for item in OPTIONAL_TYPES if item in dropped)

    def _open_zip(self):
        """The export ZIP, waiting a bounded time for a server that reported
        the export finished a moment before the file can be fetched."""
        deadline = time.monotonic() + min(self.timeout, ZIP_READY_WAIT)
        while True:
            try:
                return self._request('/content/operations/export/zip', refusable=True)
            except _Refused as exc:
                if not exc.not_ready:
                    raise SourceError('VCF Operations could not complete the request. The export was not retried.') from None
                if time.monotonic() >= deadline:
                    raise SourceError('VCF Operations reported the export finished but did not hand over the file in time. '
                                      'Wait a minute, then try again.') from None
                self._pause()

    def _probe(self, path):
        """``(status, document)`` for one question to the source. Never
        raises for an answer the source gave; 0 means no answer came."""
        headers = {'Accept': 'application/json'}
        if self.token:
            headers['Authorization'] = self.auth_scheme + ' ' + self.token
        request = urllib.request.Request(self.base + path, headers=headers)
        try:
            with self.opener.open(request, timeout=min(self.request_timeout, LOOKUP_TIMEOUT)) as response:
                raw = response.read(256 * 1024 + 1)
            try:
                document = json.loads(raw) if len(raw) <= 256 * 1024 else None
            except ValueError:
                document = None
            return 200, document if isinstance(document, dict) else None
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            return code, None
        except (urllib.error.URLError, ssl.SSLError, OSError, socket.timeout, ValueError):
            return 0, None

    def _explain_one(self, kind, ident):
        """``(verdict, name)`` for one reference, or ``None`` when the source
        gave no usable answer. Raises ``_SessionEnded`` when the session ended.

        ``builtin``: the source has it, and an export of custom content left
        it out. ``gone``: the source says there is no such thing. ``object``:
        it is an object the source watches, not content. ``profile``: the
        source has a capacity profile of this id that the export does not hold.
        """
        if kind == 'customgroup':
            # A widget fixed to a container by name. The name filter takes one name.
            code, document = self._probe('/resources?pageSize=20&name=' + urllib.parse.quote(ident, safe=''))
            if code == 401:
                raise _SessionEnded()
            found = document.get('resourceList') if code == 200 and document is not None else None
            if not isinstance(found, list):
                return None
            for item in found:
                key = item.get('resourceKey') if isinstance(item, dict) else None
                if isinstance(key, dict) and key.get('name') == ident:
                    return 'object', ''
            # Nothing at all by that name is an answer. Other names coming
            # back is not: the filter may match loosely, and the one wanted
            # may be on a later page.
            return ('gone', '') if not found else None
        path = LOOKUP_PATHS.get(kind)
        if path is None or (kind in ('supermetric', 'customprofile') and not _UUID.match(ident)):
            return None
        code, document = self._probe(path + urllib.parse.quote(ident, safe=''))
        if code == 401:
            raise _SessionEnded()
        if code == 200 and document is not None:
            name = document.get('name')
            name = name.strip() if isinstance(name, str) else ''
            # The profile reference describes itself as listing custom
            # profiles, so one found there is a profile the target needs, not
            # one to assume it has.
            return ('profile' if kind == 'customprofile' else 'builtin'), name
        if code == 404 and kind != 'customprofile' and self._route_answers(kind):
            # For a profile, "no such profile" does not tell a deleted one
            # from one that comes with the product, so that stays as the
            # export left it. For the rest, "not found" counts only from a
            # source that is seen to answer at that address at all: a build or
            # a proxy that does not serve it would say the same of everything.
            return 'gone', ''
        return None

    def _route_answers(self, kind):
        """Whether the source lists this kind where one of it is looked up."""
        if kind not in self._lookup_routes:
            code, document = self._probe(LOOKUP_PATHS[kind].rstrip('/') + '?pageSize=1')
            if code == 401:
                raise _SessionEnded()
            self._lookup_routes[kind] = code == 200 and document is not None
        return self._lookup_routes[kind]

    def explain(self, references):
        """Ask the source about references the export does not satisfy.

        *references* is ``[(kind, identifier)]``. Returns ``(answers,
        unanswered)``: ``answers`` maps a reference to ``(verdict, name)``.
        Bounded in count and in time, read-only, and never a reason to fail:
        a reference with no answer is simply left as it was.
        """
        answers = {}
        deadline = time.monotonic() + LOOKUP_SECONDS
        for asked, (kind, ident) in enumerate(references):
            if asked >= LOOKUP_LIMIT or time.monotonic() >= deadline or not self.token:
                break
            self._check_cancelled()
            try:
                answer = self._explain_one(kind, ident)
            except _SessionEnded:
                break
            if answer is not None:
                answers[(kind, ident)] = answer
        return answers, len(references) - len(answers)

    def acquire(self, username, password, auth_source='', export_password='', inspect=None):
        """Sign in, export, download, and release the session.

        *inspect*, when given, is called with the snapshot after the download
        has been checked and before the session is released.
        """
        snapshot = None
        try:
            self.progress('Authenticating')
            self.authenticate(username, password, auth_source)
            try:
                previous = self._status()
            finally:
                self.try_legacy = False
            if previous['state'] in ('INITIALIZED', 'RUNNING'):
                raise SourceError('Another export is running. Wait for it to finish before connecting.')
            previous_id = self._identity(previous) if previous['state'] != 'NOT_INITIALIZED' else None
            self.progress('Requesting content export')
            extra = {'EncryptionPassword': export_password} if export_password else {}
            try:
                self._request_export(extra)
            finally:
                extra.clear()
            deadline = time.monotonic() + self.timeout
            identity = None
            self.progress('Waiting for Operations export')
            while time.monotonic() < deadline:
                current = self._status()
                if current['state'] == 'NOT_INITIALIZED':
                    self._pause()
                    continue
                candidate = self._identity(current)
                if identity is None:
                    if previous_id and (candidate[0] == previous_id[0] or candidate[1] <= previous_id[1]):
                        self._pause()
                        continue
                    identity = candidate
                if candidate != identity:
                    raise SourceError('Another export replaced this one. Nothing was loaded. Try again when no other export uses this account.')
                if current['state'] == 'FAILED' or current.get('errorCode', 'NONE') != 'NONE' or current.get('errorMessages'):
                    raise SourceError('VCF Operations could not export the content. Check the content job on the source and the export password.')
                if current['state'] == 'FINISHED':
                    break
                self._pause()
            else:
                raise SourceError('Export timed out. The job may still be running on the source. Check it before retrying.')
            self.progress('Downloading content export')
            snapshot = Snapshot()
            try:
                with self._open_zip() as response, snapshot.path.open('xb') as target:
                    snapshot.path.chmod(0o600)
                    count = 0
                    while True:
                        self._check_cancelled()
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        count += len(chunk)
                        if count > MAX_DOWNLOAD:
                            raise SourceError('The export exceeds the 256 MiB download limit. Download it manually.')
                        target.write(chunk)
                after = self._status()
                if self._identity(after) != identity or after['state'] != 'FINISHED':
                    raise SourceError('The export changed during download. Nothing was loaded.')
                validate_size(snapshot.path)
                self.progress('Loading downloaded content')
            except SourceError:
                raise
            except (OSError, ValueError, zipfile.BadZipFile):
                raise SourceError('The export download was incomplete or invalid. Nothing was changed.') from None
            if inspect is not None:
                # The caller reads the export here, while the session is still
                # held, so it can ask about what the export does not explain.
                inspect(snapshot)
            return snapshot
        except Exception:
            if snapshot is not None:
                snapshot.close()
            raise
        finally:
            self.release()
