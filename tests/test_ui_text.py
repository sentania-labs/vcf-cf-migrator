"""Every string a person reads follows the style rules in docs/ui-terms.md.

The rules come from rule 12 of the lab's UX guidance and from the HOL manual
style guide: noun headings, no second-person pronouns, no vague nouns, one to
nine spelled out inside a sentence, the product's own terms, no agent-speak.

Two checks run the same patterns. One reads the text of every screen and of
the saved files, driven through the window's own actions on the invented demo
export. The other reads every string literal in the modules that write
on-screen text, so a message that no walk reaches is covered too.
"""
from __future__ import annotations

import ast
import html
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import demo_export  # noqa: E402
from vcfcf_migrator.ui import PageState, dispatch  # noqa: E402

# Banned in any text a person reads. Each pattern is matched on words, ignoring case.
PRONOUNS = r"you|your|yours|yourself|you'll|you’ll|you're|you’re|we|our|let's|let’s"
BANNED_WORDS = (
    'load-bearing', 'wire up', 'mint', 'hydrate', 'under the hood', 'plumbing', 'glue', 'stitch',
    'blast radius', 'source of truth', 'happy path', 'smoke test', 'gotcha', 'sanity check', 'idempotent',
    'knob', 'lever', 'surface', 'contract', 'envelope', 'first-class', 'out of the box', 'baked in',
    'end to end', 'simply', 'obviously', 'just', 'merely', 'single pane of glass',
)
VAGUE_NOUNS = ('thing', 'things', 'stuff', 'item', 'items', 'bit', 'bits', 'place', 'places')
CHATTY = ('good to know', 'no export yet', "don't worry", 'don’t worry', 'not sure?', 'something not working',
          'what the words mean', 'what the amber', 'sign in', 'sign-in', 'signed in', 'signing in',
          'on premise ', 'vrops', 'vcfo', 'tick ', 'ticked', 'untick')
PATTERNS = {
    'second-person pronoun': re.compile(rf"\b(?:{PRONOUNS})\b", re.I),
    'banned word': re.compile(r'\b(?:' + '|'.join(re.escape(w) for w in BANNED_WORDS) + r')\b', re.I),
    'vague noun': re.compile(r'\b(?:' + '|'.join(VAGUE_NOUNS) + r')\b', re.I),
    'plural in brackets': re.compile(r'\w\((?:s|es)\)'),
    'chatty or inconsistent wording': re.compile('|'.join(re.escape(w) for w in CHATTY), re.I),
    'em-dash': re.compile('—'),
    'exclamation mark': re.compile(r'(?<=\w)!'),
    'enter as a verb for typing': re.compile(r'\b(?:enter|enters|entered)\b(?! key)', re.I),
    'acronym as product name': re.compile(r'\b(?:Ops|vROps|VCFO)\b'),
}
# Names in the export are content, not wording, so a name such as "Datastore growth above 50 GB"
# is fine. Only text written in this repo is checked for position words.
POSITION = re.compile(r'\b(?:above|below)\b', re.I)

# A digit one in front of a noun, inside a sentence. A label that is only a
# count and a noun ("1 super metric", "In bundle: 1 view") is allowed.
DIGIT_ONE = re.compile(r'(?<![\d.,:/#$-])\b1 (?!of\b|in total|more\b)[a-z]')


def _sentences(text: str):
    """The running sentences in *text*: pieces long enough to be prose."""
    for piece in re.split(r'(?<=[.;])\s+', text):
        if len(piece.split()) >= 5:
            yield piece


def problems(text: str, where: str):
    found = []
    for name, pattern in PATTERNS.items():
        for match in pattern.finditer(text):
            found.append(f'{where}: {name} "{match.group(0)}" in: {text[:160]!r}')
    for piece in _sentences(text):
        # A list of counts ("2 dashboards, 1 view") is a label, not a sentence.
        if re.search(r'\d+ [a-z ]+, \d+ ', piece) and not re.search(r'[.]\s*$', piece.rstrip('.') + 'x'):
            continue
        if DIGIT_ONE.search(piece) and not re.search(r'\d+ [a-z -]+(?:, | and )\d+ ', piece):
            found.append(f'{where}: digit one before a noun in a sentence: {piece[:160]!r}')
    return found


class _Nodes(HTMLParser):
    """The text nodes of a page, and its headings."""

    def __init__(self):
        super().__init__()
        self.skip = 0
        self.nodes = []
        self.headings = []
        self._in_heading = 0
        self._heading = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'title'):
            self.skip += 1
        if tag in ('h1', 'h2', 'h3'):
            self._in_heading += 1
            self._heading = []
        for name, value in attrs:
            if name in ('title', 'aria-label', 'placeholder') and value:
                self.nodes.append(value)

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'title'):
            self.skip -= 1
        if tag in ('h1', 'h2', 'h3') and self._in_heading:
            self._in_heading -= 1
            self.headings.append(''.join(self._heading).strip())

    def handle_data(self, data):
        if self.skip or not data.strip():
            return
        self.nodes.append(' '.join(data.split()))
        if self._in_heading:
            self._heading.append(data)


def _page_text(page: str):
    parser = _Nodes()
    parser.feed(page)
    return parser.nodes, parser.headings


def check_page(page: str, where: str):
    nodes, headings = _page_text(page)
    found = []
    for node in nodes:
        found += problems(node, where)
    for heading in headings:
        if heading.endswith('?'):
            found.append(f'{where}: heading ends with a question mark: {heading!r}')
    return found


# -- every screen ---------------------------------------------------------------

@pytest.fixture(scope='module')
def demo(tmp_path_factory):
    return demo_export.write_all(tmp_path_factory.mktemp('demo'))


def _drive(files, tmp_path, monkeypatch):
    monkeypatch.setenv('VCFCF_MIGRATOR_CONFIG_DIR', str(tmp_path / 'config'))
    state = PageState()
    pages = {}

    def act(path, **form):
        dispatch(state, path, {k: str(v) for k, v in form.items()})
        return state.render()

    def snap(name):
        pages[name] = state.render()

    snap('first run')
    act('/go', to='connect')
    snap('login')
    act('/go', to='open')
    for bad in ('export-missing-its-dashboards.zip', 'empty-export.zip', 'holiday-photos.zip',
                'damaged-download.zip'):
        state.open_export(str(files[bad]))
        snap('error ' + bad)
    state.open_export(str(files['ops-prod-content-export.zip']))
    snap('opened')
    for kind in ('dashboard', 'supermetric', 'alert', 'view', 'unf', 'customprofile', 'configfile'):
        act('/filter', f=kind)
        snap('list ' + kind)
        for node in state.visible_nodes()[:12]:
            act('/focus', key=node.key)
            snap(f'detail {node.key}')
    act('/filter', f='all')
    act('/find', q='zzz-no-match')
    snap('no match')
    act('/find', q='')
    for node in state.graph.ordered():
        act('/select', key=node.key, on=1)
    snap('everything selected')
    act('/go', to='owner')
    snap('copies question')
    act('/owner', mode='source', both=1)
    snap('owner source')
    act('/owner', mode='admin', both=0)
    act('/keep-copy', key=state.copies_chosen()[0][0].key) if state.copies_chosen() else None
    snap('owner admin')
    act('/go', to='review')
    for issue in list(state.issues()):
        act('/issue', id=issue.id)
        snap('review ' + issue.id)
    act('/clear')
    snap('ask clear')
    act('/ask-no')
    for _ in range(40):
        pending = state.open_issues()
        if not pending:
            break
        act('/issue', id=pending[0].id)
        act('/keep-in', id=pending[0].id)
    for issue in list(state.issues()):
        act('/issue', id=issue.id)
        snap('review answered ' + issue.id)
    state.save_folder = tmp_path
    act('/go', to='save')
    snap('save')
    act('/save')
    snap('saved')
    act('/doc', k='report')
    snap('report')
    act('/close-doc')
    act('/doc', k='checklist')
    snap('checklist')
    act('/close-doc')
    act('/go', to='target')
    for task in state.tasks():
        act('/task', id=task.id)
        snap('task ' + task.id)
    for task in state.tasks():
        act('/tick', id=task.id, on=1)
    act('/finish', on=1)
    snap('finished')
    act('/help')
    snap('help')
    act('/gloss')
    snap('glossary')
    files_written = {p.name: p.read_text() for p in tmp_path.glob('*.txt')}
    state.log.close()
    return pages, files_written


def test_every_screen_follows_the_style_rules(demo, tmp_path, monkeypatch):
    pages, _files = _drive(demo, tmp_path, monkeypatch)
    found = []
    for name, page in pages.items():
        found += check_page(page, name)
    assert not found, '\n'.join(sorted(set(found))[:60])


def test_the_saved_checklist_and_report_follow_the_style_rules(demo, tmp_path, monkeypatch):
    _pages, saved = _drive(demo, tmp_path, monkeypatch)
    assert any(name.endswith('-checklist.txt') for name in saved)
    found = []
    for name, text in saved.items():
        for line in text.splitlines():
            found += problems(line, name)
    assert not found, '\n'.join(sorted(set(found))[:60])


# -- every literal in the modules that write on-screen text ---------------------

MODULES = ('screens.py', 'ui.py', 'tasks.py', 'insight.py', 'wording.py', 'desktop.py', 'source.py',
           'preview.py', 'hollow.py', 'selection.py', 'bundle.py', 'graph.py', 'export_reader.py')


def _literals(path: Path):
    tree = ast.parse(path.read_text())
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], 'value', None), ast.Constant):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            text = re.sub(r'<[^>]+>', ' ', node.value)
            text = html.unescape(' '.join(text.split()))
            if len(text.split()) >= 3 and not re.search(r'[{};]|\bdata-|\bvar\(', text):
                yield node.lineno, text


@pytest.mark.parametrize('module', MODULES)
def test_every_string_literal_follows_the_style_rules(module):
    found = []
    for line, text in _literals(ROOT / 'src' / 'vcfcf_migrator' / module):
        found += problems(text, f'{module}:{line}')
        found += [f'{module}:{line}: position word "{m.group(0)}"' for m in POSITION.finditer(text)]
    assert not found, '\n'.join(found[:60])


def test_readme_follows_the_pronoun_and_word_rules():
    text = (ROOT / 'README.md').read_text()
    found = []
    in_code = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith('```'):
            in_code = not in_code
            continue
        if in_code:
            continue
        for name in ('second-person pronoun', 'banned word', 'vague noun', 'em-dash'):
            for match in PATTERNS[name].finditer(line):
                found.append(f'README.md:{number}: {name} "{match.group(0)}"')
        found += [f'README.md:{number}: position word "{m.group(0)}"' for m in POSITION.finditer(line)]
    assert not found, '\n'.join(found[:60])


def test_the_term_list_names_every_kind_of_content():
    from vcfcf_migrator.wording import KINDS
    terms = (ROOT / 'docs' / 'ui-terms.md').read_text()
    for one, many, _what in KINDS.values():
        assert one.lower() in terms.lower(), one


def test_the_patterns_catch_what_they_are_for():
    bad = [
        'Decide the 1 thing at the top of the list to continue.',
        'Your bundle is empty.',
        'Tick at least one thing(s) to continue.',
        'Good to know, nothing to decide',
        'Click here to simply continue.',
        'Enter the password.',
        'The list is shown below the table.',
        'Sign in to the source.',
        'Open the export — then save it.',
    ]
    for text in bad:
        assert problems(text, 'sample') or POSITION.search(text), text
    good = ['Decisions required: 3.', 'Bundle: 1 dashboard, 2 views.', 'One decision required.',
            'Select export file…', 'In bundle: 1 view', '1 of 12', 'Log in and download']
    for text in good:
        assert not problems(text, 'sample'), text
