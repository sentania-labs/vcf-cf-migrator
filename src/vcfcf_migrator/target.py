"""Read-only, selection-scoped target evidence. No export or mutation routes.

Collection filters and response fields follow the VCF Operations API reference:
https://developer.broadcom.com/xapis/vcf-operations-api/latest/
Unknown routes, incomplete responses and duplicate names never establish absence.
"""
from __future__ import annotations

from dataclasses import dataclass
import time
from urllib.parse import urlencode

from . import insight, source, tasks


@dataclass(frozen=True)
class Question:
    key: str
    category: str
    kind: str
    name: str
    lookup: str
    sources: tuple = ()


@dataclass(frozen=True)
class Answer:
    question: Question
    status: str
    reason: str
    present: bool = False


LABELS = {'present': 'Present', 'absent': 'Not present',
          'disabled': 'Present but disabled', 'unknown': 'Could not be checked'}
CATEGORIES = {'owner': 'Dashboard owners', 'adapter': 'Adapters',
              'missing': 'Dependencies outside the export', 'metric': 'Super metrics'}
# Only routes with documented server-side filters are permitted. No inventory scan.
ROUTES = {
    'owner': ('/auth/users', 'username', 'users', 'username'),
    'adapter': ('/adapterkinds', 'adapterKindKey', 'adapter-kind', 'key'),
    'supermetric': ('/supermetrics', 'name', 'superMetrics', 'name'),
    'symptom': ('/symptomdefinitions', 'name', 'symptomDefinitions', 'name'),
    'alert': ('/alertdefinitions', 'name', 'alertDefinitions', 'name'),
}


def gap_key(gap):
    return 'missing:' + repr((gap.kind, gap.ident, gap.name))


def questions(state):
    """Every check names its subject and the selected content it affects."""
    if not state.selection:
        return []
    graph = state.graph
    grouped = {}

    def add(key, category, kind, name, lookup, parent):
        row = grouped.setdefault(key, [category, kind, name, lookup, []])
        if parent not in row[4]:
            row[4].append(parent)

    for key in state.selection.keys:
        node = graph.nodes[key]
        if node.kind == 'dashboard':
            if node.owner:
                name = graph.owner_names.get(node.owner, '')
                add('owner:' + node.owner, 'owner', 'owner', name or 'Unknown owner', name, key)
            for row in graph.dashboard_bindings.get(key, []):
                entry = row.get('entry')
                if not isinstance(entry, dict):
                    continue
                adapter = str(entry.get('adapterKindKey') or entry.get('adapterKind') or '')
                if row.get('family') == 'adapterKind' and not adapter:
                    adapter = str(entry.get('name') or '')
                if adapter not in tasks._NOT_SYSTEMS:
                    add('adapter:' + adapter, 'adapter', 'adapter',
                        tasks.SYSTEMS.get(adapter, adapter), adapter, key)
        if node.kind == 'supermetric':
            add('metric:' + key, 'metric', node.kind, node.name, node.name, key)
        for gap in graph.missing_for(key):
            if gap.kind == 'policy':
                continue
            name = insight.missing_thing(gap)[1]
            lookup = gap.name or (gap.ident if insight._is_name(gap.ident) else '')
            add(gap_key(gap), 'missing', gap.kind, name, lookup, key)
    return [Question(key, *row[:4], tuple(row[4])) for key, row in grouped.items()]


class Client(source.Client):
    """Reuse source TLS/authentication, constrain every request before sending."""

    def _request(self, path, data=None, extra_headers=None, refusable=False):
        route = path.split('?', 1)[0]
        authentication = route in ('/auth/token/acquire', '/auth/token/release')
        if not authentication and (data is not None or route not in
                {r[0] for r in ROUTES.values()} | {'/auth/sources', '/versions/current'}):
            raise source.SourceError('The target check refused an unsupported request.')
        try:
            return super()._request(path, data, extra_headers, refusable)
        except (source.Cancelled, source.CertificateProblem, source.SignInRefused):
            raise
        except source.SourceError as exc:
            message = str(exc)
            if '403' in message:
                message = 'The account cannot read this content on the target (HTTP 403).'
            elif '404' in message:
                message = 'The target does not provide this lookup (HTTP 404).'
            elif 'Connection failed' in message:
                message = 'Cannot reach the target. Check its address, certificate and network connection.'
            elif 'export' in message:
                message = 'The target could not complete the read-only request.'
            raise source.SourceError(message) from None

    def answer(self, question):
        route = ROUTES.get(question.kind)
        unknown = lambda reason: Answer(question, 'unknown', reason)
        if not question.lookup:
            return unknown('The export does not provide a name for an exact target lookup.')
        if route is None:
            return unknown('This content type has no verified name lookup in the target API.')
        path, parameter, collection, field = route
        query = {parameter: question.lookup}
        paged = question.kind in ('supermetric', 'symptom', 'alert')
        if paged:
            query.update(page=0, pageSize=1000)
        try:
            value = self._json(path + '?' + urlencode(query))
        except source.Cancelled:
            raise
        except source.SourceError as exc:
            # Source messages can mention export permissions. Describe the target read instead.
            reason = str(exc)
            if '403' in reason:
                reason = 'The account cannot read this content on the target (HTTP 403).'
            elif '404' in reason:
                reason = 'The target does not provide this lookup (HTTP 404).'
            return unknown(reason)
        rows = value.get(collection)
        if not isinstance(rows, list) or any(not isinstance(r, dict) or not isinstance(r.get(field), str)
                                             for r in rows):
            return unknown('The target returned an unreadable lookup response.')
        info = value.get('pageInfo')
        if info is not None:
            if not isinstance(info, dict) or type(info.get('totalCount')) is not int:
                return unknown('The target did not confirm a complete lookup response.')
            if info['totalCount'] != len(rows) or info.get('page', 0) != 0:
                return unknown('The target returned a partial lookup response.')
        elif paged and len(rows) >= 1000:
            return unknown('The target returned a partial lookup response.')
        matches = [r for r in rows if r[field] == question.lookup]
        if len(matches) > 1:
            return unknown('More than one target match has this exact name.')
        if not matches:
            return Answer(question, 'absent', 'No exact name match was returned.')
        if question.category == 'owner':
            enabled = matches[0].get('enabled')
            if enabled is False:
                return Answer(question, 'disabled', 'The target user account is disabled.', True)
            if enabled is not True:
                return Answer(question, 'unknown', 'The user is present. The target did not report whether '
                              'the account is enabled.', True)
        if question.category == 'metric':
            # The documented policy-settings response does not expose super-metric
            # activation. Presence must never be confused with effective policy state.
            return Answer(question, 'unknown', 'The super metric is present. The target API does not '
                          'provide verified policy activation for this check.', True)
        return Answer(question, 'present', 'Exact name match. Definition equivalence was not checked.', True)

    def check(self, username, password, auth_source, pending):
        try:
            self.authenticate(username, password, auth_source)
            deadline = time.monotonic() + 60
            result = []
            for q in pending:
                self._check_cancelled()
                if time.monotonic() >= deadline:
                    result.append(Answer(q, 'unknown', 'The target check reached its time limit.'))
                else:
                    result.append(self.answer(q))
            return result
        finally:
            self.release()
