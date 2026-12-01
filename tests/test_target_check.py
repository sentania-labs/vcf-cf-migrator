"""Read-only evidence and reversible decisions through the public window actions."""
import io
import json
from pathlib import Path
import sys
import threading
from urllib.error import HTTPError

import pytest

from vcfcf_migrator import source, target, dependencies, tasks
from vcfcf_migrator.ui import PageState, dispatch, can_go
from test_ui_text import check_page

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import demo_export


class Opener:
    def __init__(self, response):
        self.response = response
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        if request.full_url.endswith('/acquire'):
            value = {'token': 'synthetic-token'}
        elif request.full_url.endswith('/release'):
            value = {}
        else:
            value = self.response
        if isinstance(value, Exception):
            raise value
        return io.BytesIO(json.dumps(value).encode())


def question(kind='supermetric', category='missing', name='Synthetic growth'):
    return target.Question('check', category, kind, name, name)


@pytest.mark.parametrize('response,status', [
    ({'superMetrics': [{'name': 'Synthetic growth'}]}, 'present'),
    ({'superMetrics': []}, 'absent'),
    ({'superMetrics': [{'name': 'Synthetic growth extra'}]}, 'absent'),
    ({'superMetrics': [{'name': 'Synthetic growth'}, {'name': 'Synthetic growth'}]}, 'unknown'),
    ({'superMetrics': [{'name': 'Synthetic growth'}], 'pageInfo': {'totalCount': 2}}, 'unknown'),
    ({'superMetrics': [{'id': 'no-name'}]}, 'unknown'),
    ({}, 'unknown'),
    pytest.param(HTTPError('https://example.invalid', 403, 'forbidden', {}, io.BytesIO(b'')), 'unknown', id='forbidden'),
    pytest.param(HTTPError('https://example.invalid', 404, 'unsupported', {}, io.BytesIO(b'')), 'unknown', id='unsupported'),
])
def test_exact_complete_name_answers(response, status):
    opener = Opener(response)
    client = target.Client('https://target.example', opener=opener)
    answers = client.check('synthetic-user', 'synthetic-password', '', [question()])
    assert answers[0].status == status
    assert client.token is None
    assert [(r.get_method(), r.full_url.split('/api')[-1].split('?')[0]) for r in opener.requests] == [
        ('POST', '/auth/token/acquire'), ('GET', '/supermetrics'), ('POST', '/auth/token/release')]
    assert 'name=Synthetic+growth' in opener.requests[1].full_url


def test_present_metric_is_present_with_enabled_state_caveat():
    client = target.Client('https://target.example', opener=Opener({'superMetrics': [{'name': 'Synthetic growth'}]}))
    answer = client.answer(question(category='metric'))
    assert answer.status == 'present'
    assert 'Enabled state not checked: the API does not report it' in answer.reason


def test_disabled_user_is_not_approved():
    client = target.Client('https://target.example', opener=Opener({'users': [{'username': 'admin', 'enabled': False}]}))
    assert client.answer(question('owner', 'owner', 'admin')).status == 'disabled'


def test_unverified_routes_and_unnamed_references_do_not_scan_target():
    opener = Opener({})
    client = target.Client('https://target.example', opener=opener)
    assert client.answer(question('configfile')).status == 'unknown'
    assert client.answer(question(name='')).status == 'unknown'
    assert not opener.requests
    with pytest.raises(source.SourceError):
        client._json('/content/operations/export', {})
    with pytest.raises(source.SourceError):
        client._json('/supermetrics', {'name': 'mutation'})
    assert not opener.requests


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv('VCFCF_MIGRATOR_CONFIG_DIR', str(tmp_path / 'settings'))
    path = tmp_path / 'demo.zip'
    path.write_bytes(demo_export.build_export())
    state = PageState(str(path))
    node = next(n for n in state.graph.nodes.values() if n.name == 'Datastore Health')
    state.toggle(node.key, True)
    yield state
    state.close_source()
    state.log.close()


def test_found_dependency_settles_only_that_gap_and_undo_restores_it(state, tmp_path):
    assert state.open_issues()
    q = next(q for q in target.questions(state) if q.category == 'missing' and q.kind == 'supermetric')
    state.target_answers[q.key] = target.Answer(q, 'present', 'Exact name match.')
    state.target_host, state.target_when = 'target.example', '2026-12-01 09:00 CST'
    state._memo.clear()
    assert not state.open_issues()
    assert state.accepted_missing()
    assert 'target.example' in tasks.blocks_text(state.report_blocks())
    assert not any(t.id.startswith('confirm-') for t in state.tasks())
    state.save_folder = tmp_path
    state.save()
    assert state.save_state == 'saved'
    assert 'Target check' in state.save_files()[1].read_text()
    dispatch(state, '/target-undo', {'key': q.key})
    assert state.open_issues() and not state.accepted_missing()
    assert state.stale
    assert 'Answer undone' in tasks.blocks_text(state.report_blocks())


def test_skip_is_optional_and_screen_strings_follow_terms(state):
    assert can_go(state, 'check')
    baseline = [(t.id, t.title) for t in state.tasks()]
    dispatch(state, '/go', {'to': 'check'})
    assert not check_page(state.render(), 'check form')
    dispatch(state, '/go', {'to': 'owner'})
    assert baseline == [(t.id, t.title) for t in state.tasks()]
    q = target.questions(state)[0]
    for status in target.LABELS:
        state.target_answers = {q.key: target.Answer(q, status, 'Synthetic answer.')}
        state.target_form = False
        state.screen = 'check'
        assert not check_page(state.render(), status)
    state.screen = 'review'
    for tab in ('dependencies', 'after', 'decisions'):
        state.review_tab = tab
        assert not check_page(state.render(), tab)


def test_graph_has_real_routes_and_missing_dependencies(state):
    picture = dependencies.project(state)
    gap = next(b for b in picture.boxes.values() if b.gap and b.kind == 'supermetric')
    assert gap.attention and gap.state == 'missing'
    assert all(picture.boxes[k].attention for k in gap.route)
    assert all((a, b) in picture.edges for a, b in zip(gap.route, gap.route[1:]))
    state.dep_focus = gap.key
    html = dependencies.render(state)
    assert gap.name in html and 'Keep' in html
    dispatch(state, '/dependency', {'clear': '1'})
    assert state.dep_focus == ''
    assert 'Close dependency details' not in dependencies.render(state)


def test_dependency_box_ids_stay_distinct_for_names_differing_in_punctuation():
    assert dependencies._node_id('view:Foo (Prod)') != dependencies._node_id('view:Foo [Prod]')
    assert dependencies._node_id('a') == dependencies._node_id('a')


def test_missing_user_activation_is_unknown():
    client = target.Client('https://target.example', opener=Opener({'users': [{'username': 'admin'}]}))
    answer = client.answer(question('owner', 'owner', 'admin'))
    assert answer.status == 'unknown'


def test_partial_owner_answers_shorten_only_answered_tasks(state):
    state.owner_mode = 'source'
    dashboard = next(n for n in state.graph.nodes.values() if n.name == 'NOC Wallboard')
    state.toggle(dashboard.key, True)
    owner = next(q for q in target.questions(state) if q.category == 'owner' and q.name == 'dana.reyes')
    state.target_answers[owner.key] = target.Answer(owner, 'present', 'Enabled exact match.')
    state._memo.clear()
    users = next(t for t in state.tasks() if t.id == 'users')
    assert 'dana.reyes' not in users.title and 'admin' in users.title
    state.screen = 'owner'
    assert 'Present on target' in state.render()
    dispatch(state, '/target-undo', {'key': owner.key})
    assert 'dana.reyes' in next(t for t in state.tasks() if t.id == 'users').title


@pytest.mark.parametrize('outcome', ['authentication', 'certificate', 'cancelled', 'success'])
def test_retry_keeps_previous_evidence_until_results_are_applied(state, tmp_path, monkeypatch, outcome):
    pending = target.questions(state)
    gap = next(q for q in pending if q.category == 'missing' and q.kind == 'supermetric')
    owner = next(q for q in pending if q.category == 'owner')
    previous = {q.key: target.Answer(q, 'present', 'Exact name match.') for q in (gap, owner)}
    state.target_answers = dict(previous)
    state.target_undone = {owner.key}
    state.target_host, state.target_when = 'previous.example', '2026-12-01 09:00 CST'
    state.owner_mode = 'source'
    state._memo.clear()
    state.save_folder = tmp_path
    state.save()
    assert state.save_state == 'saved' and not state.stale
    before = tasks.blocks_text(state.report_blocks())
    assert not state.open_issues() and state.accepted_missing()

    started, finish = threading.Event(), threading.Event()
    replacement = [target.Answer(gap, 'absent', 'No exact name match.'),
                   target.Answer(owner, 'present', 'Enabled exact match.')]

    def check(client, **credentials):
        started.set()
        assert finish.wait(5), 'The test did not release the target check'
        if outcome == 'authentication':
            raise source.SignInRefused('Authentication failed (HTTP 401).')
        if outcome == 'certificate':
            raise source.CertificateProblem('The target certificate is not trusted.')
        return replacement

    monkeypatch.setattr(target.Client, 'check', check)
    state.background = True
    dispatch(state, '/go', {'to': 'check'})
    dispatch(state, '/target-answer', {'retry': '1'})
    dispatch(state, '/target-check', {'address': 'https://replacement.example',
                                    'username': 'synthetic-user', 'password': 'synthetic-password'})
    job = state.job
    try:
        assert started.wait(5) and job is not None
        # A retry in flight is not a new completed check, even for another address.
        assert state.target_answers == previous
        assert state.target_undone == {owner.key}
        assert tasks.blocks_text(state.report_blocks()) == before
        assert state.save_state == 'saved' and not state.stale
        if outcome == 'cancelled':
            dispatch(state, '/cancel-job', {})
    finally:
        finish.set()
        if job is not None:
            assert job.done.wait(5), 'The target check did not finish'

    if outcome == 'success':
        assert state.target_answers == {a.question.key: a for a in replacement}
        assert not state.target_undone
        assert state.target_host == 'replacement.example'
        assert state.target_when != '2026-12-01 09:00 CST'
        assert any(issue.hard for issue in state.open_issues())
        assert not state.accepted_missing()
        assert not any(t.id == 'users' for t in state.tasks())
        assert state.stale and state.save_state == 'ready'
        assert 'replacement.example' in tasks.blocks_text(state.report_blocks())
    else:
        assert state.target_answers == previous
        assert state.target_undone == {owner.key}
        assert state.target_host == 'previous.example'
        assert state.target_when == '2026-12-01 09:00 CST'
        assert not state.open_issues() and state.accepted_missing()
        assert any(t.id == 'users' for t in state.tasks())
        assert tasks.blocks_text(state.report_blocks()) == before
        assert state.save_state == 'saved' and not state.stale
