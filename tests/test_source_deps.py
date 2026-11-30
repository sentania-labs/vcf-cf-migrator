"""Custom profiles and configuration files as dependencies, and the three
source download changes: waiting for a ZIP that is not ready yet, carrying on
without a content type the source refuses, and asking the source about
references the export does not satisfy.

Every export here is invented (``tools/demo_export.py``). The layouts mirror
real exports: ``customprofiles.xml`` and the ``Profiles|...`` metric key from
a 9.0.2 export, the three configuration file folders and the manifest counts
from four exports, ``configfiledescriptions.json`` from an 8.18.7 one, and
``resInteractionMode`` from a published dashboard export.
"""
from __future__ import annotations

import io
import json
import sys
import urllib.error
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

import demo_export  # noqa: E402
from pages import visible  # noqa: E402
from vcfcf_migrator import bundle as _bundle  # noqa: E402
from vcfcf_migrator import containers as _containers  # noqa: E402
from vcfcf_migrator import graph as _graph  # noqa: E402
from vcfcf_migrator import insight as _insight  # noqa: E402
from vcfcf_migrator import selection as _selection  # noqa: E402
from vcfcf_migrator import source  # noqa: E402
from vcfcf_migrator import tasks as _tasks  # noqa: E402
from vcfcf_migrator.export_reader import read_export, read_members  # noqa: E402
from vcfcf_migrator.ui import PageState, answers_sentence, dispatch  # noqa: E402

MEDIUM = demo_export.PROFILES['medium']
HARDWARE = f"dashboard:{demo_export.D['hardware']}@{demo_export.ADMIN}"


def _members(drop=(), extra=None) -> dict:
    """The demo export's members, optionally without some and with others."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(demo_export.build_export())) as archive:
        for name in archive.namelist():
            if not name.endswith('/') and not name.startswith(tuple(drop)):
                out[name] = archive.read(name)
    out.update(extra or {})
    if drop:
        manifest = json.loads(out['configuration.json'])
        for prefix, key in (('reskndmetric', 'configFiles'), ('customprofiles', 'customProfiles')):
            if any(item.startswith(prefix) for item in drop):
                manifest.pop(key, None)
        out['configuration.json'] = json.dumps(manifest).encode()
    return out


def _gaps(graph, key=HARDWARE):
    return {(gap.kind, gap.ident): gap for gap in graph.missing_for(key)}


@pytest.fixture
def export_path(tmp_path):
    path = tmp_path / 'demo.zip'
    path.write_bytes(demo_export.build_export())
    return path


# ---------------------------------------------------------------------------
# Reading

def test_both_kinds_are_listed_and_nothing_of_theirs_is_left_uninspected(export_path):
    export = read_export(export_path)
    counts = export.counts()
    assert counts['customprofile'] == 2 and counts['configfile'] == 4
    assert export.carried == ['policies.xml']
    graph = _graph.build_graph(read_members(export_path).data)
    assert graph.counts()['customprofile'] == 2 and graph.counts()['configfile'] == 4
    assert graph.unknown_members == ['policies.xml']
    assert {'customprofile', 'configfile'} <= graph.complete_types


def test_custom_profiles_are_recognised_by_content_not_by_member_name():
    members = _members()
    members['profiles-renamed.xml'] = members.pop('customprofiles.xml')
    found, unknown = _containers.discover(members)
    profiles = [c for c in found if 'customprofile' in c.kinds]
    assert [c.member for c in profiles] == ['profiles-renamed.xml']
    assert [(e.name, e.ident) for e in profiles[0].entries()][0] == ('Medium VM', MEDIUM)
    # policies.xml names profiles by reference in an element of the same tag.
    assert 'policies.xml' in unknown


def test_a_file_in_a_folder_no_export_has_shown_is_not_guessed_at():
    members = _members(extra={'somefolder/notes.txt': b'x', 'reskndmetric/deeper/a.xml': b'<a/>'})
    found, unknown = _containers.discover(members)
    carried = {c.member for c in found if 'configfile' in c.kinds}
    assert carried == set(demo_export.CONFIG_FILES)
    assert {'somefolder/notes.txt', 'reskndmetric/deeper/a.xml'} <= set(unknown)


# ---------------------------------------------------------------------------
# Edges and closure

def test_a_dashboard_pulls_in_its_custom_profile_and_its_metric_configuration(export_path):
    graph = _graph.build_graph(read_members(export_path).data)
    assert f'customprofile:{MEDIUM}' in graph.edges[HARDWARE]
    assert 'configfile:reskndmetric/host-kpis.xml' in graph.edges[HARDWARE]
    closed = _selection.close(graph, [HARDWARE])
    assert f'customprofile:{MEDIUM}' in closed.keys
    assert 'configfile:reskndmetric/host-kpis.xml' in closed.keys
    # Nothing points at these, so nothing drags them in.
    assert 'configfile:solutionconfig/maintenance_windows.xml' not in closed.keys
    assert f"customprofile:{demo_export.PROFILES['large']}" not in closed.keys


def test_a_view_reaches_a_custom_profile_through_a_column():
    column = ('<Item><Value><Property name="attributeKey" value="Profiles|capacityRemainingProfile_'
              f'{MEDIUM}"/></Value></Item>')
    view = f'<ViewDef id="e0000050-0000-4000-8000-000000000050"><Title>Fit</Title>{column}</ViewDef>'
    refs = _graph._view_refs(view.encode())
    assert [(r.kind, r.ident, r.uuid_only) for r in refs] == [('customprofile', MEDIUM, True)]


def _metric_config(*keys) -> bytes:
    """A metric configuration in the shape real exports write it."""
    metrics = ''.join(f'<Metric attrkey="{key}" label="" unit="" yellow="50" orange="75" red="90" />'
                      for key in keys)
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><AdapterKinds><AdapterKind '
            f'adapterKindKey="VMWARE"><ResourceKind resourceKindKey="HostSystem">{metrics}'
            '</ResourceKind></AdapterKind></AdapterKinds>').encode()


def test_a_metric_configuration_brings_the_super_metric_and_profile_it_lists():
    """Review finding on the pull request: a carried configuration file that
    lists a super metric left that super metric behind, and nothing said so."""
    headroom, large = demo_export.S['headroom'], demo_export.PROFILES['large']
    members = _members(extra={'reskndmetric/host-kpis.xml': _metric_config(
        'cpu|usage_average', f'Super Metric|sm_{headroom}', f'Profiles|capacityRemainingProfile_{large}')})
    graph = _graph.build_graph(members)
    config = 'configfile:reskndmetric/host-kpis.xml'
    assert graph.edges[config] == [f'supermetric:{headroom}', f'customprofile:{large}']
    # Through the dashboard that uses the file, and on its own.
    for picked in ([HARDWARE], [config]):
        closed = _selection.close(graph, picked)
        assert f'supermetric:{headroom}' in closed.keys and f'customprofile:{large}' in closed.keys
    # An ordinary metric is not a reference, and the other files are not read for any.
    assert graph.edges['configfile:reskndmetric/cluster-kpis.xml'] == []
    other = _members(extra={'solutionconfig/maintenance_windows.xml': _metric_config(
        f'Super Metric|sm_{headroom}')})
    assert _graph.build_graph(other).edges['configfile:solutionconfig/maintenance_windows.xml'] == []


def test_a_metric_configuration_that_lists_a_super_metric_the_export_lacks_stops_the_bundle():
    """The same answer a view column gets: the bundle would carry a file
    that names something it does not hold."""
    absent = '50000404-0000-4000-8000-000000000404'
    graph = _graph.build_graph(_members(extra={
        'reskndmetric/host-kpis.xml': _metric_config(f'Super Metric|sm_{absent}')}))
    config = 'configfile:reskndmetric/host-kpis.xml'
    gap = graph.missing_for(config)[0]
    assert (gap.kind, gap.ident, gap.classification) == ('supermetric', absent, 'blocking')
    with pytest.raises(_selection.MissingDependency):
        _selection.refuse_missing_dependencies(graph, _selection.close(graph, [HARDWARE]))
    assert HARDWARE in _insight.build(graph).blocked


def test_a_metric_configuration_that_is_not_xml_is_carried_and_said_to_be_unread(tmp_path):
    members = _members(extra={'reskndmetric/host-kpis.xml': b'not xml at all'})
    graph = _graph.build_graph(members)
    config = 'configfile:reskndmetric/host-kpis.xml'
    assert graph.edges[config] == []
    assert any('metric configuration: a file that is not XML' in note.text for note in graph.notes_for(config))
    assert 'unread' in [c.code for c in _insight.catches(graph, graph.nodes[config])]
    selection = _selection.close(graph, [config])
    out = tmp_path / 'bundle.zip'
    _bundle.build_bundle(members, list(members), graph, selection, out,
                         next(n for n in members if n.endswith('L.v1')))
    with zipfile.ZipFile(out) as archive:
        assert archive.read('reskndmetric/host-kpis.xml') == b'not xml at all'


def test_a_profile_id_quoted_in_a_description_is_not_a_reference():
    dashboard = {'id': 'd', 'name': 'n', 'widgets': [{
        'id': 'w', 'type': 'Scoreboard', 'title': 'T',
        'config': {'description': f'see Profiles|capacityRemainingProfile_{MEDIUM}'}}]}
    refs = _graph._dashboard_refs(json.dumps(dashboard).encode(), [])
    assert not [r for r in refs if r.kind == 'customprofile']


def test_only_a_text_widget_names_a_text_file():
    def refs(kind):
        doc = {'id': 'd', 'name': 'n', 'widgets': [{'id': 'w', 'type': kind, 'title': 'T',
                                                   'config': {'locationFile': 'notes.txt'}}]}
        return [r.kind for r in _graph._dashboard_refs(json.dumps(doc).encode(), [])]
    assert refs('TextDisplay') == ['widgetfile'] and refs('Geo') == []


# ---------------------------------------------------------------------------
# What is not in the export

def test_what_the_export_does_not_hold_is_flagged_and_does_not_stop_the_bundle(export_path):
    graph = _graph.build_graph(read_members(export_path).data)
    gaps = _gaps(graph)
    assert gaps[('customprofile', demo_export.PROFILE_BUILT_IN)].classification == 'profile_not_carried'
    assert gaps[('configfile', 'reskndmetric/fan-kpis')].classification == 'config_not_carried'
    assert gaps[('widgetfile', 'shift-handover.txt')].classification == 'manual_file'
    assert not [gap for gap in gaps.values() if _graph.is_missing_dependency(gap)]
    badges = [catch.badge for catch in _insight.catches(graph, graph.nodes[HARDWARE])]
    assert badges == ['Uses a capacity profile to check', 'One widget may show nothing',
                      'Shows a text file you copy by hand']
    assert all(catch.task for catch in _insight.catches(graph, graph.nodes[HARDWARE]))


def test_an_export_without_configuration_files_says_so_and_does_not_refuse():
    """With none in the export nothing says whether the file is the person's
    own or one every instance has. It is said, with what to do, and the
    bundle is not refused: one published dashboard is enough evidence to
    follow this field and not enough to stop someone's work on it."""
    graph = _graph.build_graph(_members(drop=('reskndmetric/', 'topowidget/', 'solutionconfig/',
                                              'configfiledescriptions')))
    assert 'configfile' not in graph.complete_types
    gaps = _gaps(graph)
    for name in ('reskndmetric/host-kpis', 'reskndmetric/fan-kpis'):
        assert gaps[('configfile', name)].classification == 'config_not_carried'
    selection = _selection.close(graph, [HARDWARE])
    _selection.refuse_missing_dependencies(graph, selection)
    assert HARDWARE not in _insight.build(graph).blocked
    catch = next(c for c in _insight.catches(graph, graph.nodes[HARDWARE]) if c.code == 'config-unknown')
    assert catch.badge == 'Uses 2 configuration files to check'
    assert 'This export holds no configuration files' in catch.text
    assert 'make the export again with configuration files ticked' in catch.text
    assert 'Host Hardware: a required configuration file host-kpis is missing from the export. This export ' \
           'holds no configuration files' in _selection.render(graph, selection)


def test_what_a_bundle_cannot_carry_is_said_at_review_and_in_the_report(export_path, config_dir):
    """"Everything it needs is inside" is never claimed past these."""
    state = PageState(str(export_path))
    dispatch(state, '/select', {'key': HARDWARE, 'on': '1'})
    assert _insight.outside(state.graph, state.selection.keys) == [
        'Host Hardware: a capacity profile it uses (not a custom profile in this export)',
        'Host Hardware: configuration file "fan-kpis" (not among the exported files)',
        'Host Hardware: text file "shift-handover.txt" (not part of an export)']
    dispatch(state, '/go', {'to': 'review'})
    page = visible(state.render())
    assert ('3 things it uses are not something a bundle can carry; they are under "Good to know" below, '
            'and what to do about each is on your checklist.') in page
    report = _tasks.blocks_text(state.report_blocks())
    assert 'Used, and not something a bundle can carry (3)' in report
    assert '  - Host Hardware: text file "shift-handover.txt" (not part of an export)' in report
    state.log.close()


def test_the_profile_task_names_every_profile_and_every_policy():
    """Nothing the person has to act on is cut to "and N more"."""
    count = 40
    profiles = ''.join(
        f'<CustomProfile name="Size {n:02d}" profileId="30000{n:03d}-0000-4000-8000-000000000000"/>'
        for n in range(count))
    used = ''.join(f'<CustomProfile profileId="30000{n:03d}-0000-4000-8000-000000000000"/>'
                   for n in range(count))
    members = _members(extra={
        'customprofiles.xml': ('<customProfileContent><CustomProfiles>' + profiles
                               + '</CustomProfiles></customProfileContent>').encode(),
        'policies.xml': ('<PolicyContent><Policies><Policy key="p" name="Production"><PolicySettings '
                         'adapterKind="VMWARE" resourceKind="ClusterComputeResource"><CustomProfileSettings>'
                         + used + '</CustomProfileSettings></PolicySettings></Policy></Policies>'
                         '</PolicyContent>').encode()})
    graph = _graph.build_graph(members)
    keys = [n.key for n in graph.nodes.values() if n.kind == 'customprofile']
    task = next(t for t in _tasks.build_tasks(graph, _selection.close(graph, keys)) if t.id == 'profile')
    text = ' '.join(task.steps)
    assert task.title == 'Switch on 40 custom profiles' and ' more' not in text
    for n in range(count):
        assert f'Size {n:02d}' in text
    assert sum('was switched on in the policy Production' in step for step in task.steps) == count


def test_the_bulk_add_button_says_how_many_it_adds(export_path, config_dir):
    state = PageState(str(export_path))
    dispatch(state, '/filter', {'f': 'configfile'})
    assert 'Add all 4 of these' in visible(state.render())
    dispatch(state, '/filter', {'f': 'dashboard'})
    page = visible(state.render())
    addable = len(state.addable())
    assert 0 < addable < 9 and f'Add {addable} of these 9' in page
    dispatch(state, '/add-shown', {})
    assert len([k for k in state.picked if k.startswith('dashboard:')]) == addable
    state.log.close()


def test_what_the_export_holds_is_said_from_what_is_in_it_not_from_the_count():
    """A contents list that disagrees with the files must not make the app
    say the export holds no configuration files when it holds four."""
    members = _members()
    manifest = json.loads(members['configuration.json'])
    manifest['configFiles'] += 1
    del manifest['customProfiles']
    members['configuration.json'] = json.dumps(manifest).encode()
    graph = _graph.build_graph(members)
    assert not {'configfile', 'customprofile'} & graph.complete_types
    texts = ' '.join(c.text for c in _insight.catches(graph, graph.nodes[HARDWARE]))
    assert 'holds no configuration files' not in texts and 'holds no custom profiles' not in texts
    assert 'holds the source’s configuration files without that one' in texts
    assert 'holds no configuration files' not in _selection.render(
        graph, _selection.close(graph, [HARDWARE]))


def test_an_export_without_custom_profiles_flags_the_reference_without_refusing():
    """An instance with no custom profiles exports no member at all, so
    refusing would refuse a bundle no export could ever satisfy."""
    graph = _graph.build_graph(_members(drop=('customprofiles',)))
    gaps = _gaps(graph)
    assert gaps[('customprofile', MEDIUM)].classification == 'profile_not_carried'
    _selection.refuse_missing_dependencies(graph, _selection.close(graph, [HARDWARE]))
    text = _insight.catches(graph, graph.nodes[HARDWARE])[0].text
    assert 'This export holds no custom profiles' in text


# ---------------------------------------------------------------------------
# The bundle

def test_the_bundle_carries_both_byte_for_byte_with_the_counts_right(export_path, tmp_path):
    members = read_members(export_path)
    graph = _graph.build_graph(members.data)
    selection = _selection.close(graph, [HARDWARE])
    out = tmp_path / 'bundle.zip'
    result = _bundle.build_bundle(members.data, members.order, graph, selection, out, members.marker,
                                  members.directories, members.directory_order)
    with zipfile.ZipFile(out) as archive:
        names = archive.namelist()
        written = {name: archive.read(name) for name in names if not name.endswith('/')}
    assert written['reskndmetric/host-kpis.xml'] == members.data['reskndmetric/host-kpis.xml']
    assert 'reskndmetric/' in names and names.index('reskndmetric/') < names.index('reskndmetric/host-kpis.xml')
    assert not [n for n in written if n.startswith(('topowidget/', 'solutionconfig/'))]
    assert 'reskndmetric/cluster-kpis.xml' not in written
    manifest = json.loads(written['configuration.json'])
    assert manifest['configFiles'] == 1 and manifest['customProfiles'] == 1
    source_docs = _containers.documents(members.data)
    for key, raw in _containers.documents(written).items():
        assert raw == source_docs[key]
    kinds = {key[1] for key in _containers.documents(written)}
    assert {'customprofile', 'configfile'} <= kinds
    # The profile left behind is gone from the rebuilt container; the wrappers are not.
    assert b'Large database VM' not in written['customprofiles.xml']
    assert written['customprofiles.xml'].count(b'<CustomProfile ') == 1
    assert b'<customProfileContent>' in written['customprofiles.xml']
    assert json.loads(written['configfiledescriptions.json']) == {
        'reskndmetric.host-kpis.xml': 'KPI list for Host Hardware'}
    assert result.counts['customprofile'] == 1 and result.counts['configfile'] == 1


def test_a_select_everything_bundle_counts_what_the_source_counted(export_path, tmp_path):
    members = read_members(export_path)
    graph = _graph.build_graph(members.data)
    selection = _selection.select_all(graph, include_unfinished=True)
    out = tmp_path / 'all.zip'
    _bundle._write_bundle(members.data, members.order, graph, selection, out, members.marker,
                          members.directories, members.directory_order, keep_ownership=True)
    with zipfile.ZipFile(out) as archive:
        manifest = json.loads(archive.read('configuration.json'))
        for name in demo_export.CONFIG_FILES:
            assert archive.read(name) == members.data[name]
    original = json.loads(members.data['configuration.json'])
    assert (manifest['configFiles'], manifest['customProfiles']) == (
        original['configFiles'], original['customProfiles'])


def test_no_descriptions_member_is_written_for_files_that_have_none(export_path, tmp_path):
    members = read_members(export_path)
    graph = _graph.build_graph(members.data)
    selection = _selection.close(graph, ['configfile:topowidget/rack-layout.xml'])
    out = tmp_path / 'one.zip'
    _bundle.build_bundle(members.data, members.order, graph, selection, out, members.marker)
    with zipfile.ZipFile(out) as archive:
        assert 'configfiledescriptions.json' not in archive.namelist()
        assert 'topowidget/rack-layout.xml' in archive.namelist()


# ---------------------------------------------------------------------------
# The checklist

def test_a_carried_custom_profile_gets_the_policy_task(export_path):
    members = read_members(export_path)
    graph = _graph.build_graph(members.data)
    tasks = _tasks.build_tasks(graph, _selection.close(graph, [HARDWARE]))
    task = next(t for t in tasks if t.id == 'profile')
    assert task.title == 'Switch on 1 custom profile'
    assert task.why.startswith('A custom profile does nothing until a policy uses it.')
    assert any('tick Medium VM' in step for step in task.steps)
    # A real export identifies a policy by key, and says which kind of
    # object the profile was switched on for.
    assert task.steps[-1] == ('On the source, Medium VM was switched on in the policy '
                              'Production (for ClusterComputeResource).')
    assert task.know == '1 custom profile does nothing until a policy uses it'
    assert not [t for t in _tasks.build_tasks(graph, _selection.close(
        graph, ['configfile:topowidget/rack-layout.xml'])) if t.id == 'profile']


# ---------------------------------------------------------------------------
# The window

def test_the_window_lists_both_kinds_and_says_what_a_dashboard_needs(export_path, config_dir):
    state = PageState(str(export_path))
    page = visible(state.render())
    assert 'Custom profiles' in page and 'Configuration files' in page
    dispatch(state, '/focus', {'key': HARDWARE})
    page = visible(state.render())
    for words in ('Needs 4 other things', 'Medium VM', 'host-kpis.xml',
                  'Uses a capacity profile to check.', 'One widget may show nothing.',
                  'Shows a text file you copy by hand.', 'Not a custom profile in this export',
                  'Not among the exported files', 'Not part of an export',
                  'Also listed, in amber: 3 things that are not in this export but do not stop this moving.'):
        assert words in page, words
    assert 'Not in this export' not in page.replace('Not a custom profile in this export', '')
    dispatch(state, '/select', {'key': HARDWARE, 'on': '1'})
    titles = [issue.title for issue in state.issues()]
    assert 'Host Hardware: uses a capacity profile to check' in titles
    assert '1 custom profile does nothing until a policy uses it' in titles
    assert not state.open_issues()
    state.log.close()


# ---------------------------------------------------------------------------
# The source download

class Reply(io.BytesIO):
    pass


class Opener:
    """Answers in order, except for the questions asked by path."""

    def __init__(self, replies, answers=None):
        self.replies = list(replies)
        self.answers = answers or {}
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        path = request.full_url.split('/suite-api/api', 1)[1]
        if path == '/auth/token/release':
            return Reply(b'')
        for prefix, reply in self.answers.items():
            if path.startswith(prefix):
                break
        else:
            reply = self.replies.pop(0)
        if isinstance(reply, int):
            reply = _http(reply)
        if isinstance(reply, Exception):
            raise reply
        return Reply(reply if isinstance(reply, bytes) else json.dumps(reply).encode())


def _http(code, body=b'{}'):
    return urllib.error.HTTPError('https://operations.example', code, 'refused', {}, io.BytesIO(body))


def _not_ready():
    return _http(400, json.dumps({'message': 'not ready', 'httpStatusCode': 400,
                                  'apiErrorCode': 1517}).encode())


def _status(ident='new', start=2, state='FINISHED'):
    return dict(id=ident, startTime=start, state=state, errorCode='NONE')


def _accepted(types=source.CONTENT_TYPES):
    return dict(scope='CUSTOM', contentTypes=list(types))


def _client(replies, answers=None, timeout=5):
    opener = Opener(replies, answers)
    return source.Client('https://operations.example', opener=opener, poll_interval=0,
                         timeout=timeout), opener


def _asked_for(opener):
    return [json.loads(r.data)['contentTypes'] for r in opener.requests
            if r.full_url.endswith('/content/operations/export') and r.data]


def test_the_export_asks_for_configuration_files_and_custom_profiles():
    c, opener = _client([dict(token='t'), _status('old', 1), _accepted(), _status(),
                         demo_export.build_export(), _status()])
    c.acquire('user', 'pass').close()
    assert _asked_for(opener) == [list(source.CONTENT_TYPES)]
    assert {'CONFIG_FILES', 'CUSTOM_PROFILES'} <= set(source.CONTENT_TYPES)
    assert c.dropped_types == ()


def test_a_type_the_source_names_in_its_refusal_is_dropped_and_said():
    without = [t for t in source.CONTENT_TYPES if t != 'CUSTOM_PROFILES']
    refusal = _http(400, b'{"message": "No enum constant ContentType.CUSTOM_PROFILES"}')
    c, opener = _client([dict(token='t'), _status('old', 1), refusal, _accepted(without), _status(),
                         demo_export.build_export(), _status()])
    c.acquire('user', 'pass').close()
    assert _asked_for(opener) == [list(source.CONTENT_TYPES), without]
    assert c.dropped_types == ('CUSTOM_PROFILES',)


def test_an_unexplained_refusal_gives_up_the_newest_type_first_then_the_other():
    one = [t for t in source.CONTENT_TYPES if t != 'CUSTOM_PROFILES']
    both = list(source.REQUIRED_TYPES)
    c, opener = _client([dict(token='t'), _status('old', 1), 400, 400, _accepted(both), _status(),
                         demo_export.build_export(), _status()])
    c.acquire('user', 'pass').close()
    assert _asked_for(opener) == [list(source.CONTENT_TYPES), one, both]
    assert c.dropped_types == ('CONFIG_FILES', 'CUSTOM_PROFILES')


def test_a_refusal_of_the_required_types_is_still_a_refusal():
    c, opener = _client([dict(token='t'), _status('old', 1), 400, 400, 400])
    with pytest.raises(source.SourceError, match='did not accept the requested content scope'):
        c.acquire('user', 'pass')
    assert len(_asked_for(opener)) == 3 and c.token is None


def test_a_source_that_quietly_leaves_an_optional_type_out_is_said_too():
    without = [t for t in source.CONTENT_TYPES if t != 'CUSTOM_PROFILES']
    c, _ = _client([dict(token='t'), _status('old', 1), _accepted(without), _status(),
                    demo_export.build_export(), _status()])
    c.acquire('user', 'pass').close()
    assert c.dropped_types == ('CUSTOM_PROFILES',)


@pytest.mark.parametrize('types', [
    [t for t in source.CONTENT_TYPES if t != 'DASHBOARDS'],
    list(source.CONTENT_TYPES) + ['POLICIES'],
])
def test_anything_else_about_the_accepted_scope_is_as_strict_as_before(types):
    c, _ = _client([dict(token='t'), _status('old', 1), _accepted(types)])
    with pytest.raises(source.SourceError, match='did not accept the requested content scope'):
        c.acquire('user', 'pass')


def test_a_zip_that_is_not_ready_yet_is_waited_for():
    c, opener = _client([dict(token='t'), _status('old', 1), _accepted(), _status(),
                         _not_ready(), _not_ready(), demo_export.build_export(), _status()])
    snapshot = c.acquire('user', 'pass')
    try:
        assert snapshot.path.read_bytes() == demo_export.build_export()
    finally:
        snapshot.close()
    assert sum(r.full_url.endswith('/zip') for r in opener.requests) == 3


def test_the_wait_for_the_zip_is_bounded(monkeypatch):
    monkeypatch.setattr(source, 'ZIP_READY_WAIT', 0.05)

    class NeverReady(Opener):
        def open(self, request, timeout):
            if request.full_url.endswith('/zip'):
                self.requests.append(request)
                raise _not_ready()
            return super().open(request, timeout)

    opener = NeverReady([dict(token='t'), _status('old', 1), _accepted(), _status()])
    c = source.Client('https://operations.example', opener=opener, poll_interval=0, timeout=5)
    with pytest.raises(source.SourceError, match='did not hand over the file in time'):
        c.acquire('user', 'pass')
    assert c.token is None and sum(r.full_url.endswith('/zip') for r in opener.requests) > 1


def test_any_other_refusal_of_the_zip_is_not_retried():
    c, opener = _client([dict(token='t'), _status('old', 1), _accepted(), _status(),
                         _http(400, b'{"apiErrorCode": 1500}')])
    with pytest.raises(source.SourceError, match='No automatic export retry was made'):
        c.acquire('user', 'pass')
    assert sum(r.full_url.endswith('/zip') for r in opener.requests) == 1


UUID_A = '50000077-0000-4000-8000-000000000077'
UUID_B = '50000078-0000-4000-8000-000000000078'


def test_the_source_is_asked_while_the_session_is_still_held():
    seen = {}

    def inspect(snapshot):
        seen['token'] = c.token
        seen['answers'] = c.explain([('supermetric', UUID_A), ('symptom', 'SymptomDefinition-x y')])

    c, opener = _client([dict(token='t'), _status('old', 1), _accepted(), _status(),
                         demo_export.build_export(), _status()],
                        answers={'/supermetrics/': {'id': UUID_A, 'name': 'Stock Headroom'},
                                 '/symptomdefinitions?': {'symptomDefinitions': []},
                                 '/symptomdefinitions/': 404})
    c.acquire('user', 'pass', inspect=inspect).close()
    assert seen['token'] == 't' and c.token is None
    answers, unanswered = seen['answers']
    assert answers == {('supermetric', UUID_A): ('builtin', 'Stock Headroom'),
                       ('symptom', 'SymptomDefinition-x y'): ('gone', '')}
    assert unanswered == 0
    paths = [r.full_url.split('/suite-api/api', 1)[1] for r in opener.requests]
    assert '/symptomdefinitions/SymptomDefinition-x%20y' in paths
    assert paths.index('/supermetrics/' + UUID_A) < paths.index('/auth/token/release')
    assert all(r.get_method() == 'GET' for r in opener.requests if '/supermetrics/' in r.full_url)


def test_each_kind_of_answer():
    listed = {'resourceList': [{'identifier': 'r1', 'resourceKey': {
        'name': 'Cluster West', 'adapterKindKey': 'VMWARE', 'resourceKindKey': 'ClusterComputeResource'}}]}
    c, opener = _client([], answers={'/resources/profiles/': {'id': UUID_A, 'name': 'Medium VM'},
                                     '/resources?pageSize=20&name=Cluster%20East': {'resourceList': []},
                                     '/resources?': listed, '/alertdefinitions/': 500,
                                     '/recommendations?': {'recommendations': []},
                                     '/recommendations/': 404})
    c.token = 't'
    answers, unanswered = c.explain([
        ('customprofile', UUID_A), ('customgroup', 'Cluster West'), ('customgroup', 'Cluster East'),
        ('customgroup', 'Cluster'), ('alert', 'AlertDefinition-1'),
        ('recommendation', 'Recommendation-1'), ('supermetric', 'Named Not Numbered'), ('view', UUID_B)])
    # A profile the source has is one the target needs, never "built in". A
    # name that only other objects answer to is no answer: the filter may
    # match loosely and the one wanted may be on a later page.
    assert answers == {('customprofile', UUID_A): ('profile', 'Medium VM'),
                       ('customgroup', 'Cluster West'): ('object', ''),
                       ('customgroup', 'Cluster East'): ('gone', ''),
                       ('recommendation', 'Recommendation-1'): ('gone', '')}
    assert unanswered == 4
    assert any('name=Cluster%20West' in r.full_url for r in opener.requests)


def test_not_found_counts_only_from_a_source_seen_to_answer_there():
    """A build or a proxy that does not serve the address says "not found"
    of everything, and that must not turn every missing thing into deleted."""
    c, opener = _client([], answers={'/supermetrics': 404})
    c.token = 't'
    references = [('supermetric', UUID_A), ('supermetric', UUID_B)]
    assert c.explain(references) == ({}, 2)
    assert sum('pageSize=1' in r.full_url for r in opener.requests) == 1   # asked once, remembered


def test_a_refusal_that_lists_the_accepted_types_drops_only_the_newest():
    """A server that rejects one value often names every value it accepts."""
    without = [t for t in source.CONTENT_TYPES if t != 'CUSTOM_PROFILES']
    body = ('{"message": "Cannot deserialize \\"CUSTOM_PROFILES\\": not one of the values accepted '
            'for Enum class: [DASHBOARDS, CONFIG_FILES, SUPER_METRICS]"}').encode()
    c, opener = _client([dict(token='t'), _status('old', 1), _http(400, body), _accepted(without),
                         _status(), demo_export.build_export(), _status()])
    c.acquire('user', 'pass').close()
    assert _asked_for(opener) == [list(source.CONTENT_TYPES), without]
    assert c.dropped_types == ('CUSTOM_PROFILES',)


def test_no_such_custom_profile_is_not_taken_for_deleted():
    """The profile reference lists custom profiles only, so a profile that
    comes with the product may answer "not found" as well."""
    c, _ = _client([], answers={'/resources/profiles/': 404})
    c.token = 't'
    assert c.explain([('customprofile', UUID_A)]) == ({}, 1)


def test_asking_is_bounded_and_never_a_reason_to_fail(monkeypatch):
    monkeypatch.setattr(source, 'LOOKUP_LIMIT', 3)
    c, opener = _client([], answers={'/supermetrics/': urllib.error.URLError('down')})
    c.token = 't'
    references = [('supermetric', f'5000{n:04d}-0000-4000-8000-000000000000') for n in range(10)]
    assert c.explain(references) == ({}, 10)
    assert len(opener.requests) == 3
    # A session that ended stops the asking at once.
    c, opener = _client([], answers={'/supermetrics/': 401})
    c.token = 't'
    assert c.explain(references) == ({}, 10) and len(opener.requests) == 1
    monkeypatch.setattr(source, 'LOOKUP_SECONDS', -1)
    c, opener = _client([], answers={'/supermetrics/': {'name': 'x'}})
    c.token = 't'
    assert c.explain(references) == ({}, 10) and not opener.requests


# ---------------------------------------------------------------------------
# What the answers change

def test_a_source_answer_replaces_missing_with_what_is_true():
    graph = _graph.build_graph(_members())
    datastore = next(n.key for n in graph.nodes.values() if n.name == 'Datastore Growth per Day')
    gap = next(g for g in graph.missing_for(datastore) if g.kind == 'supermetric')
    assert _graph.is_missing_dependency(gap)
    assert ('supermetric', gap.ident) in _graph.unresolved_references(graph)
    assert ('customprofile', demo_export.PROFILE_BUILT_IN) in _graph.unresolved_references(graph)
    # A view, a dashboard, a file: nothing the source can be asked about by id.
    assert not [r for r in _graph.unresolved_references(graph)
                if r[0] not in _graph.ASKABLE_KINDS]
    changed = _graph.apply_source_answers(graph, {
        ('supermetric', gap.ident): ('builtin', 'Datastore Daily Delta'),
        ('customprofile', demo_export.PROFILE_BUILT_IN): ('profile', 'Rack unit')}, asked=4, unanswered=2)
    assert changed == 2
    after = next(g for g in graph.missing_for(datastore) if g.kind == 'supermetric')
    assert after.classification == 'source_builtin' and not _graph.is_missing_dependency(after)
    catch = next(c for c in _insight.catches(graph, graph.nodes[datastore]) if c.code == 'built-in')
    assert catch.badge == 'Uses something built in'
    assert 'the super metric "Datastore Daily Delta"' in catch.text
    assert 'It comes with VCF Operations itself or with a management pack' in catch.text
    assert catch.task[0] == 'Check that the target has the super metric "Datastore Daily Delta"'
    assert datastore not in _insight.build(graph).blocked
    profile = _gaps(graph)[('customprofile', demo_export.PROFILE_BUILT_IN)]
    # A profile the source has and the export does not is one to make on the
    # target. It is never reported as built in with nothing to do.
    assert profile.classification == 'source_profile' and profile.name == 'Rack unit'
    needed = _insight.catches(graph, graph.nodes[HARDWARE])[0]
    assert needed.badge == 'Needs a capacity profile on the target'
    assert 'the capacity profile "Rack unit"' in needed.text and 'Nothing is missing' not in needed.text
    assert needed.task[0] == 'Make sure the target has the capacity profile "Rack unit"'


@pytest.mark.parametrize('verdict, code, badge, words', [
    ('object', 're-pin', 'Shows one particular object',
     'The source says that is an object it watches, not content, and objects are not moved.'),
    ('gone', 'gone-on-source', 'Uses something deleted on the source',
     'the source does not have it any more'),
])
def test_an_object_and_a_deleted_thing_each_say_what_to_do(verdict, code, badge, words):
    members = _members()
    # A widget fixed to something by name that is not a group in the export.
    groups = json.loads(members['customgroups.json'])
    groups['customGroups'] = [g for g in groups['customGroups'] if g['name'] != 'Tier 1 Applications']
    members['customgroups.json'] = json.dumps(groups).encode()
    graph = _graph.build_graph(members)
    kind, ident = (('customgroup', 'Tier 1 Applications') if verdict == 'object'
                   else ('supermetric', 'Datastore Daily Delta'))
    gap = next(g for g in graph.missing if (g.kind, g.ident) == (kind, ident))
    _graph.apply_source_answers(graph, {(kind, ident): (verdict, '')})
    catch = next(c for c in _insight.catches(graph, graph.nodes[gap.source_key]) if c.code == code)
    assert catch.badge == badge and words in catch.text
    assert catch.task and len(catch.task[2]) >= 3
    assert not _graph.is_missing_dependency(next(
        g for g in graph.missing if (g.kind, g.ident) == (kind, ident)))


def test_a_reference_the_source_did_not_answer_stays_as_it_was():
    graph = _graph.build_graph(_members())
    before = list(graph.missing)
    assert _graph.apply_source_answers(graph, {}, asked=3, unanswered=3) == 0
    assert graph.missing == before and graph.source_unanswered == 3
    # An answer for something that was never missing changes nothing either.
    assert _graph.apply_source_answers(graph, {('view', 'x'): ('gone', '')}) == 0


def test_the_sentence_about_the_answers_counts_each_kind():
    text = answers_sentence({'asked': 5, 'builtin': 2, 'object': 1, 'gone': 1, 'unanswered': 1})
    assert text == ('The app asked the source about 5 things the export does not hold: 2 are built in, '
                    '1 is an object to point a widget at again and 1 no longer exists there. 1 got no '
                    'answer and is still treated as missing.')
    assert answers_sentence({'asked': 1, 'unanswered': 1}) == (
        'The app asked the source about 1 thing the export does not hold and got no answer.')
    assert answers_sentence({'asked': 250, 'builtin': 200, 'unanswered': 50}).endswith(
        '50 got no answer and are still treated as missing. It asks about 200 at most.')


class _StandIn:
    """A source that hands over the demo export, refuses custom profiles and
    answers for the one super metric it is asked about."""
    base = 'https://operations.example/suite-api/api'
    dropped_types = ('CUSTOM_PROFILES',)

    def __init__(self, *args, **kwargs):
        self.progress = lambda stage: None
        self.asked = []

    def explain(self, references):
        self.asked = list(references)
        answers = {ref: ('builtin', 'Datastore Daily Delta') for ref in references
                   if ref[0] == 'supermetric'}
        return answers, len(references) - len(answers)

    def acquire(self, *args, inspect=None):
        snapshot = source.Snapshot()
        with zipfile.ZipFile(snapshot.path, 'w') as archive:
            for name, data in _members(drop=('customprofiles',)).items():
                archive.writestr(name, data)
        inspect(snapshot)
        return snapshot


def test_a_download_says_what_was_left_out_and_what_the_source_answered(monkeypatch, config_dir):
    monkeypatch.setattr(source, 'Client', _StandIn)
    state = PageState()
    dispatch(state, '/connect', dict(address='https://operations.example', username='u', password='p',
                                     export_password='e', export_password2='e'))
    assert state.screen == 'choose' and state.source_dropped == ('CUSTOM_PROFILES',)
    note = visible(state.note.html)
    assert 'This VCF Operations could not export custom profiles.' in note
    assert 'It is an older version, so the app carried on without them.' in note
    assert ('The app asked the source about 3 things the export does not hold: 1 is built in. '
            '2 got no answer and are still treated as missing.') in note
    # Asked: the missing super metric and the two profiles this export no
    # longer explains. Not the deleted view, the configuration file or the text file.
    assert state.graph.source_asked == 3 and state.graph.source_unanswered == 2
    datastore = next(n.key for n in state.graph.nodes.values() if n.name == 'Datastore Health')
    assert datastore not in state.insight.blocked
    dispatch(state, '/select', {'key': datastore, 'on': '1'})
    dispatch(state, '/select', {'key': HARDWARE, 'on': '1'})
    issues = {issue.id: issue for issue in state.issues()}
    assert issues['dropped'].title == 'The source could not export custom profiles'
    assert issues['dropped'].group == 'know' and not state.open_issues()
    dispatch(state, '/go', {'to': 'review'})
    dispatch(state, '/issue', {'id': 'dropped'})
    page = visible(state.render())
    assert 'Custom profiles are not in this export, so the bundle cannot carry any.' in page
    assert 'make it again by hand' in page and 'Nothing to decide here.' in page
    titles = [task.title for task in state.tasks()]
    assert 'Check that the target has the super metric "Datastore Daily Delta"' in titles
    state.close_source()
    state.log.close()
