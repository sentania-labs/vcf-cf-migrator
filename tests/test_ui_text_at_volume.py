"""What only shows on a large export: nothing a person needs is cut to "and N more",
a decision names the object that is missing, decisions that share one missing
object share one answer, and a bulk button says what it does before it is pressed."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

import large_export  # noqa: E402
from pages import visible  # noqa: E402
from vcfcf_migrator import insight as _insight  # noqa: E402
from vcfcf_migrator.ui import PageState, dispatch  # noqa: E402

METRICS = 30


@pytest.fixture
def big(tmp_path, config_dir):
    path = tmp_path / 'large.zip'
    path.write_bytes(large_export.build(dashboards=60, super_metrics=METRICS, alerts=80))
    state = PageState(str(path))
    state.save_folder = tmp_path
    yield state
    state.log.close()


def act(state, path, **form):
    dispatch(state, path, {k: str(v) for k, v in form.items()})
    return state.render()


def pick_all(state, kind):
    for node in state.graph.ordered():
        if node.kind == kind:
            act(state, '/select', key=node.key, on=1)


def test_the_checklist_lists_every_super_metric_on_screen_and_in_the_saved_file(big, tmp_path):
    pick_all(big, 'supermetric')
    names = sorted(n.name for n in big.graph.nodes.values() if n.kind == 'supermetric')
    assert len(names) == METRICS
    task = next(t for t in big.tasks() if t.id == 'sm')
    listed = [item for step in task.steps for item in getattr(step, 'items', ())]
    assert sorted(listed[:METRICS]) == names
    act(big, '/go', to='save')
    act(big, '/save')
    assert big.save_state == 'saved'
    act(big, '/go', to='target')
    act(big, '/task', id='sm')
    page = visible(big.render())
    for name in names:
        assert name in page
    checklist = next(tmp_path.glob('*-checklist.txt')).read_text()
    for name in names:
        assert f'      - {name}\n' in checklist
    assert ' more' not in checklist and ' more.' not in page


def test_a_definition_that_the_export_knows_only_by_id_is_shown_by_id_with_where_to_find_it(big):
    pick_all(big, 'alert')
    review = visible(act(big, '/go', to='review'))
    assert 'SymptomDefinition-VMWARE-BuiltIn1' in review
    assert 'Search for it on the target under Alerts, Symptom Definitions.' in review
    assert 'a symptom it uses' not in review and 'a symptom definition it uses' not in review
    assert 'Keep in bundle: dependency exists on the target' in review


def test_nothing_to_identify_means_no_answer_that_it_exists_on_the_target(big, monkeypatch):
    from dataclasses import replace
    pick_all(big, 'alert')
    act(big, '/go', to='review')
    issue = big.open_issues()[0]
    gap = issue.hard[0][1]
    # The export gives neither a name nor an ID: there is nothing to look for on the target.
    assert _insight.is_identified(gap) and not _insight.is_identified(replace(gap, ident='', name=''))
    monkeypatch.setattr(_insight, 'is_identified', lambda _gap: False)
    page = act(big, '/issue', id=issue.id)
    assert 'id="keep-in"' not in page and 'is not offered' in visible(page)
    before = dict(big.decided)
    big.keep_in(issue.id)
    assert big.decided == before


def test_decisions_that_share_one_missing_object_share_one_answer(big):
    pick_all(big, 'alert')
    held = [n for n in big.graph.nodes.values() if n.kind == 'alert' and n.key in big.insight.blocked]
    assert len(held) == 20
    act(big, '/go', to='review')
    issues = big.open_issues()
    assert len(issues) == 7      # one per missing symptom definition, not one per alert
    assert sum(len(i.picks) for i in issues) == len(held)
    first = issues[0]
    assert 'SymptomDefinition-VMWARE-BuiltIn' in first.title and 'required by' in first.title
    assert first.title.startswith('Symptom definition "')
    page = visible(act(big, '/issue', id=first.id))
    assert f'Leave out {len(first.picks)} alert definitions' in page
    for pick in first.picks:
        assert big.label(pick) in page
    # One answer covers all of them, and the next question is the next object.
    act(big, '/keep-in', id=first.id)
    assert all(big.decided.get('i-' + p) for p in first.picks)
    assert len(big.open_issues()) == 6
    second = big.open_issues()[0]
    act(big, '/leave-issue', id=second.id)
    assert not any(p in big.picked for p in second.picks)
    assert len(big.open_issues()) == 5


def test_leave_out_says_what_and_how_many_before_it_is_pressed(big):
    dash = next(n for n in big.graph.ordered() if n.kind == 'dashboard')
    act(big, '/select', key=dash.key, on=1)
    along = big.leave_cost([dash.key])
    assert along > 0
    page = visible(act(big, '/focus', key=dash.key))
    assert f'Leave out {big.label(dash.key)} and {along} dependencies' in page


def test_add_all_says_how_many_and_what_comes_along_before_it_runs(big):
    act(big, '/filter', f='alert')
    page = visible(big.render())
    addable = len(big.addable())
    total = len(big.visible_nodes())
    assert (addable, total) == (60, 80)
    along = big.add_cost(big.addable())
    assert f'Add {addable} of {total}' in page
    assert '20 need a decision' in page
    assert f'adds {along} dependencies' in page
    act(big, '/add-shown')
    assert len(big.picked) == addable
    assert len(big.selection_keys()) - addable == along


def test_the_note_under_a_long_list_says_what_the_button_does(config_dir, tmp_path):
    from vcfcf_migrator.ui import LIST_LIMIT
    path = tmp_path / 'long.zip'
    path.write_bytes(large_export.build(dashboards=60, super_metrics=30, alerts=LIST_LIMIT + 100))
    state = PageState(str(path))
    act(state, '/filter', f='alert')
    page = visible(state.render())
    addable = len(state.addable())
    assert re.search(rf'The first {LIST_LIMIT} of {LIST_LIMIT + 100} are shown', page)
    assert f'applies to all {addable} that need no decision, including rows that are not shown' in page
    state.log.close()


def test_a_shared_answer_names_every_missing_object_it_covers(tmp_path, config_dir):
    import io
    import zipfile
    source = zipfile.ZipFile(io.BytesIO(large_export.build(dashboards=4, super_metrics=4, alerts=80)))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as out:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == 'alertdefs.xml':
                data = data.replace(
                    b'<SymptomSet ref="SymptomDefinition-VMWARE-BuiltIn1" aggregation="all"/>',
                    b'<SymptomSet ref="SymptomDefinition-VMWARE-BuiltIn1" aggregation="all"/>'
                    b'<SymptomSet ref="SymptomDefinition-VMWARE-BuiltIn2" aggregation="all"/>')
            out.writestr(item, data)
    path = tmp_path / 'shared.zip'
    path.write_bytes(buffer.getvalue())
    state = PageState(str(path))
    try:
        pick_all(state, 'alert')
        act(state, '/go', to='review')
        shared = [i for i in state.open_issues() if i.title.endswith(' and 1 more: required by 3 alert definitions')]
        assert len(shared) == 1
        assert 'SymptomDefinition-VMWARE-BuiltIn1' in shared[0].title
        page = visible(act(state, '/issue', id=shared[0].id))
        assert 'SymptomDefinition-VMWARE-BuiltIn2' in page
    finally:
        state.log.close()
