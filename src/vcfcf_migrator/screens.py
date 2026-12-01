"""The screens: one question each, in the order the job is done.

Open an export, choose content, dashboard owner, review, save, import on the
target, and help. Each function returns the middle of the window and its
footer; ``body`` puts them in the frame from ``uipage``.

Nothing here changes state. A screen reads ``PageState`` and writes markup;
every control names an action in ``ui.ACTIONS``.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

from vcfcf_migrator import __version__
from vcfcf_migrator import insight as _insight
from vcfcf_migrator import preview as _preview
from vcfcf_migrator import tasks as _tasks
from vcfcf_migrator.graph import ASKABLE_KINDS as _ASKABLE, KIND_ORDER
from vcfcf_migrator.ui import (DOWNLOAD_STAGES, LIST_LIMIT, STEP_NAMES, STEPS, can_go)
from vcfcf_migrator.uipage import anchor, button, e, link
from vcfcf_migrator.wording import (KINDS, cap, kind_counts, kind_many, kind_one, kind_what, listing,
                                    plural, sp, spell)

HOW_TO_EXPORT = ('<ol class="how"><li>On the source, open Administration, then Content, then Export.</li>'
                 '<li>Select the content to move and the option to include dependencies.</li>'
                 '<li>Set an export password when prompted. The import on the target requires it.</li>'
                 '<li>Export and save the ZIP file to this computer.</li></ol>')
# How many dependencies the "Dependencies" tree draws before it gives a count.
TREE_LIMIT = 60
USED_BY_LIMIT = 30

GLOSSARY = ([('Source, target', 'The VCF Operations that content is exported from, and the one it is imported into.'),
             ('Bundle', 'The ZIP file that this app saves with the selected content and its dependencies.')]
            + [(one, what) for one, _many, what in KINDS.values()]
            + [('Widget', 'A component of a dashboard, such as a chart, a table or a metric value.'),
               ('Policy', 'The rules that VCF Operations applies to objects: which metrics are collected and '
                          'which alert definitions are enabled.'),
               ('Adapter', 'An add-on that lets VCF Operations collect data from another system, such as '
                           'VMware vCenter or Microsoft SQL Server.'),
               ('Management pack', 'An add-on for VCF Operations that brings its own adapter, dashboards, '
                                   'alert definitions and symptom definitions.'),
               ('Directory', 'The user directory that VCF Operations authenticates against, such as Active '
                              'Directory.'),
               ('VMware vCenter', 'The system that manages virtual machines. VCF Operations collects most of '
                                  'its data from it.'),
               ('Certificate', 'A file that a server uses to prove its identity.'),
               ('Export password', 'The password that locks an export. The import on the target asks for it.'),
               ('Never finished loading', 'A dashboard whose setup on the source did not complete, usually '
                                          'because a dependency was missing there. It shows no data on the '
                                          'source either.'),
               ('Comes with VCF Operations', 'A dashboard that ships with VCF Operations. Importing it '
                                             'overwrites the copy on the target.')])


def _label(state, key: str) -> str:
    """A name as markup: the part that only tells copies apart is quieter."""
    node = state.graph.nodes[key]
    text = state.label(key)
    if text != node.name and text.startswith(node.name + ' ('):
        return (e(node.name) + ' <span class="muted" style="font-weight:400">'
                + e(text[len(node.name) + 1:]) + '</span>')
    return e(text)


_MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
           'October', 'November', 'December')


def _when(modified: str) -> str:
    """``3 November 2026`` from the date the export records, time left off."""
    parts = (modified or '').split(' ')[0].split('-')
    if len(parts) == 3 and all(part.isdigit() for part in parts) and 1 <= int(parts[1]) <= 12:
        return f'{int(parts[2])} {_MONTHS[int(parts[1]) - 1]} {parts[0]}'
    return modified or ''


def _note(state, extra_class: str = '', style: str = '') -> str:
    """What the last action said, with Undo where there is something to undo."""
    if not state.note:
        return ''
    role = 'alert' if state.note.kind == 'bad' else 'status'
    undo = ' ' + link('/undo', 'Undo') if state.undo else ''
    return (f'<div class="lat-banner lat-banner--{state.note.kind}{" " + extra_class if extra_class else ""}" '
            f'role="{role}"' + (f' style="{style}"' if style else '') + f'>{state.note.html}{undo}</div>')


def _folder(path: Path) -> str:
    """The folder name that is shown: Downloads, not the full path."""
    if path == Path.home():
        return 'home'
    return path.name or str(path)


# ---------------------------------------------------------------------------
# The frame

def header(state) -> str:
    source, parts = '', ''
    name = state.source_name
    if state.graph is not None and state.source_fetched is not None and ', fetched ' in name:
        # A downloaded export: when it was fetched is what tells it from the
        # last one, so in a narrow window the server's name gives way first.
        host, when = name.split(', fetched ', 1)
        parts = ' parts'
        source = (f'<span>Export:&nbsp;</span><b class="host">{e(host)}</b>'
                  f'<b class="when">, fetched {e(when)}</b>')
    elif state.graph is not None:
        source = f'Export: <b>{e(name)}</b>'
    return ('<header class="lat-header"><h1>VCF Content Migrator</h1>'
            f'<div class="src grow{parts}"' + (f' title="{e(name)}"' if parts else '') + f'>{source}</div>'
            f'<span id="update-slot">{update_button(state)}</span>'
            + ('' if state.screen == 'help' else button('/help', 'Help and settings', ident='help-button'))
            + '</header>')


def update_button(state) -> str:
    if not state.update_tag:
        return ''
    return button('/get-update', f'Update available: version {state.update_tag.lstrip("v")}')


def steps(state) -> str:
    if state.screen == 'help':
        return ('<div class="steps">' + button('/back', '← Back', ident='help-back')
                + '<h1 style="margin-left:8px">Help and settings</h1></div>')
    current = 'open' if state.screen == 'connect' else state.screen
    at = STEPS.index(current)
    reach = min(state.max_step, 1) if at == 0 else state.max_step
    skip_owner = bool(state.picked) and not state.dashboards()
    saved = state.save_state == 'saved'
    out = ['<nav class="steps" aria-label="Steps">']
    for number, step in enumerate(STEPS):
        if number:
            out.append('<span class="bar"></span>')
        name = STEP_NAMES[step]
        if step == 'owner' and skip_owner:
            out.append('<span class="step"><span class="n">–</span>Dashboard owner '
                       '<span class="sm">(no dashboards selected)</span></span>')
        elif number == at:
            done = (step == 'save' and saved) or (step == 'target' and state.finished)
            out.append(f'<span class="step now" aria-current="step"><span class="n">'
                       f'{"✓" if done else number + 1}</span>{name}</span>')
        elif number <= reach and state.job is None and can_go(state, step):
            out.append(f'<button type="button" class="step" data-act="/go" data-to="{step}" '
                       f'id="step-{step}" title="Go to step"><span class="n">✓</span>{name}</button>')
        else:
            out.append(f'<span class="step"><span class="n">{number + 1}</span>{name}</span>')
    return ''.join(out) + '</nav>'


def body(state) -> str:
    job = state.job
    if job is not None and job.kind == 'read':
        main, foot = reading(state)
    elif job is not None and job.kind == 'download':
        main, foot = downloading(state)
    elif job is not None and job.kind == 'save':
        main, foot = saving(state)
    else:
        if state.graph is None and state.screen in STEPS:
            # Every step after the first needs an export to be open.
            state.screen = 'open'
        main, foot = VIEWS[state.screen](state)
    out = [header(state), steps(state), f'<main>{main}</main>',
           f'<div class="foot">{foot}</div>' if foot else '<div></div>']
    if job is None:
        if state.preview_key:
            out.append(preview_overlay(state))
        if state.doc:
            out.append(doc_overlay(state))
        if state.gloss and state.screen == 'help':
            out.append(glossary_overlay())
        if state.ask:
            out.append(ask_overlay(state))
    return ''.join(out)


# ---------------------------------------------------------------------------
# 1. Open an export

def reading(state) -> Tuple[str, str]:
    name = e(state.job.name)
    main = ('<div class="center"><h2>Open export</h2><div class="lat-card working" role="status">'
            f'<span class="spin"></span><div><b>Reading {name}</b><div class="muted sm">Reading content '
            f'and dependencies. <span id="secs" data-job="read-{state.version}">0</span> '
            'seconds elapsed.</div></div></div></div>')
    return main, (button('/cancel-job', 'Cancel', ident='cancel-job', focus=True)
                  + '<span class="say">Nothing changes until reading finishes.</span>')


def _error_card(state) -> str:
    error = state.open_error
    name = e(error.get('name') or 'The file')
    keep = ''
    if state.graph is not None:
        keep = f'<p class="keep">✓ {e(state.source_name)} stays open.'
        if state.picked:
            keep += f' {cap(sp(len(state.picked), "selection"))} unchanged.'
        keep += '</p>'
    report = ('If the error recurs, save a support report in ' + link('/help', 'Help and settings') + '.')
    kind = error['kind']
    tone, mark = 'bad', '!'
    if kind == 'not_zip':
        title = 'Cannot open file'
        what = (f'{name} is not a complete ZIP file. The download or copy may be truncated, or the file is '
                'not a ZIP file.')
        do = 'Download or copy the export again, then select it.'
    elif kind == 'unreadable':
        title = 'Cannot open file'
        what = (f'The operating system denied read access to {name}. The file may have been moved or '
                'deleted, or access is restricted.')
        do = 'Check the file location, then select the file again.'
    elif kind == 'incomplete':
        declared, found = error.get('declared', 0), error.get('found', 0)
        title = 'Export is missing dashboards'
        inside = ('none are inside' if not found else f'only {found} could be read')
        what = (f'It lists {sp(declared, "dashboard")}, but {inside}. This happens when an export is taken '
                'while VCF Operations is still preparing dashboards, for example after a restart or an '
                'upgrade.')
        do = ('Wait for the source to finish, then export again, or use Log in and download. If the new '
              'export has the same problem, save a support report in ' + link('/help', 'Help and settings')
              + '.')
    elif kind == 'empty':
        tone, mark = 'warn', 'i'
        title = 'Export is empty'
        what = (f'{name} is a valid export with no dashboards, views or other content that this app can '
                'move.')
        do = 'Export again on the source with content selected.'
    elif kind == 'unreadable_inside':
        title = 'Cannot read export'
        what = (f'{name} is an export, but part of it is damaged or in a format that this app does not '
                'support.')
        do = 'Export again on the source and open the new file. ' + report
    elif kind == 'unexpected':
        title = 'Unexpected error'
        what = f'Reading {name} failed with an unexpected error. Nothing was changed.'
        do = 'Try again. ' + report
    else:
        title = 'Not a content export'
        what = f'{name} is a ZIP file, but not a VCF Operations content export.'
        do = 'Select the ZIP file that was saved from Administration, Content, Export on the source.'
    return (f'<div class="lat-card problem" role="alert" id="open-error" style="margin-bottom:14px;'
            f'border-color:var(--{tone})"><span class="ico {tone}">{mark}</span><div>'
            f'<h3 style="font-size:16px">{title}</h3><p>{what}</p>{keep}'
            f'<p style="margin:0"><b>Action:</b> {do}</p></div></div>')


def open_screen(state) -> Tuple[str, str]:
    has = state.graph is not None
    out = ['<div class="center">',
           f'<h2>{"Open another export" if has else "Open export"}</h2><p class="muted">']
    if not state.open_error:
        out.append('The current export stays open until the new export is read.' if has
                   else 'Select a content export from the source VCF Operations.')
    out.append('</p>')
    out.append(_note(state, style='margin-bottom:12px'))
    if state.want and not state.open_error:
        out.append('<div class="lat-banner lat-banner--info" style="margin-bottom:12px">'
                   f'<b>The export must contain {e(state.want)}.</b> On the source, select it before '
                   'exporting, or select the option to include dependencies.</div>')
    if state.open_error:
        out.append(_error_card(state))
    tight = bool(state.open_error or state.want)
    out.append('<div class="two"><div class="lat-card pick">'
               f'<h3>{"Another export file" if tight else "Export file"}</h3>'
               + button('/pick-export', 'Select another file…' if tight else 'Select export file…',
                        primary=True, large=True, ident='pick-export', focus=True))
    if state.typed_path:
        out.append('<div data-form="open" style="align-self:stretch"><label class="lat-label" for="zip">'
                   'Path of the export file (the file dialog is not available)</label>'
                   '<div class="searchrow"><input class="lat-input" id="zip" name="zip" data-keep '
                   'placeholder="Downloads/my-export.zip">'
                   + button('/open', 'Open file', enter='1') + '</div></div>')
    elif not tight:
        out.append('<button type="button" class="drop" data-act="/pick-export" id="drop-zone">'
                   'Drop ZIP file here</button>')
    out.append('<div><b class="sm">Create an export on the source</b>'
               f'{HOW_TO_EXPORT}</div></div>'
               '<div class="lat-card pick"><h3>Download from the source</h3>'
               + button('/go', 'Log in and download…', large=True, ident='to-connect', to='connect')
               + '<p class="muted sm" style="margin:0">Logs in to the source and downloads an export of '
                 'custom content. Content on the source is not changed.</p></div></div></div>')
    foot = ((button('/go', f'← Back to {state.source_name}', to='choose') if has else '')
            + '<span class="say">The export file is never modified.</span>')
    return ''.join(out), foot


# ---------------------------------------------------------------------------
# 1b. Log in to the source

def downloading(state) -> Tuple[str, str]:
    stage = state.job.stage
    rows = []
    for number, text in enumerate(DOWNLOAD_STAGES):
        if number < stage:
            rows.append(f'<li class="done"><span class="dot">✓</span>{text}</li>')
        elif number == stage:
            rows.append('<li class="now"><span class="dot"><span class="spin" style="width:14px;'
                        f'height:14px;border-width:2px"></span></span>{text}…</li>')
        else:
            rows.append(f'<li><span class="dot">{number + 1}</span>{text}</li>')
    main = ('<div class="center"><h2>Export download</h2><div class="lat-card" role="status">'
            f'<ul class="stages">{"".join(rows)}</ul><p class="muted sm" style="margin-top:8px">Do not '
            'start another export with the same account until this export finishes. Concurrent exports '
            'can be mixed up.</p></div></div>')
    return main, (button('/cancel-job', 'Cancel', ident='cancel-job', focus=True)
                  + '<span class="say">Cancel stops the download. The source can still finish preparing '
                    'the export.</span>')


# What the two hints say once the address has been looked up.
ADDRESS_HINTS = {'ok': '✓ Server found. Authentication sources loaded.',
                 'failed': 'Address not reachable. Test login shows the reason.'}
SOURCE_HINTS = {'ok': 'Sources offered by this server. If login fails, try another source.',
                'failed': 'Local is the default.'}


def source_options(names) -> str:
    """The choices under "Authentication source": local, then what the server offers."""
    out = '<option value="Local">Local</option>'
    for name in names or []:
        if name.strip().lower() != 'local':
            out += f'<option value="{e(name)}">{e(name)}</option>'
    return out


def connect_screen(state) -> Tuple[str, str]:
    conn = state.conn
    tested, cert, error = conn.get('tested'), conn.get('cert'), conn.get('error')
    cert_open = tested == 'cert' and not cert
    sources = conn.get('sources') or []
    out = ['<div class="center"><h2>Source login</h2><p class="muted">Downloads an export of custom '
           'content. Credentials are used once and are not saved.</p>', _note(state, style='margin-bottom:12px')]
    if error and error[0] == 'auth':
        out.append('<div class="lat-banner lat-banner--bad" role="alert" style="margin-bottom:12px">'
                   f'<b>Login failed.</b> {e(error[1] or "The server")} rejected the user name or '
                   'password. No export was started. Type the password again. If it is correct, select '
                   'another authentication source.</div>')
    elif error:
        out.append('<div class="lat-banner lat-banner--bad" role="alert" style="margin-bottom:12px">'
                   f'<b>Export failed.</b> {e(error[1])}</div>')
    stale = '1' if (tested or error) else ''
    lookup = conn.get('lookup')
    out.append(f'<div class="two" data-form="connect" data-cert="{"open" if cert_open else ""}" '
               f'data-certmode="{e((cert or {}).get("mode", ""))}" data-stale="{stale}"><div class="lat-card">'
               '<div class="field"><label class="lat-label" for="c-addr">Source address</label>'
               '<input class="lat-input" id="c-addr" name="address" data-keep '
               'data-autofocus placeholder="https://operations.example.com">'
               '<div class="lat-hint" id="c-addr-hint">'
               + (ADDRESS_HINTS[lookup] if lookup in ADDRESS_HINTS
                  else 'HTTPS address of the source VCF Operations.') + '</div></div>'
               '<div class="field"><label class="lat-label" for="c-user">User name</label>'
               '<input class="lat-input" id="c-user" name="username" data-keep autocomplete="off"></div>'
               '<div class="field"><label class="lat-label" for="c-pw">Password</label>'
               '<input class="lat-input" id="c-pw" name="password" type="password" data-keep'
               + (' data-fresh' if error and error[0] == 'auth' else '') + ' autocomplete="off"></div>'
               '<div class="field" style="margin:0"><label class="lat-label" for="c-src">Authentication source'
               f'</label><select class="lat-select" id="c-src" name="auth_source" data-keep>'
               f'{source_options(sources)}</select><div class="lat-hint" id="c-src-hint">'
               + (SOURCE_HINTS[lookup] if lookup in SOURCE_HINTS else
                  'Local is the default. More sources appear after the address is typed.')
               + '</div></div></div>')
    out.append('<div><div class="lat-card" style="margin-bottom:12px"><div class="field" style="margin:0">'
               '<label class="lat-label" for="c-epw">Export password</label>'
               '<input class="lat-input" id="c-epw" name="export_password" type="password" data-keep '
               'autocomplete="off"><label class="lat-label" for="c-epw2" style="margin-top:8px">Confirm '
               'export password</label><input class="lat-input" id="c-epw2" name="export_password2" type="password" '
               'data-keep autocomplete="off">'
               '<div class="lat-hint" id="c-mismatch" style="color:var(--bad-ink)" hidden>The passwords do '
               'not match.</div>'
               '<div class="lat-hint">Required to lock the export. The import on the target asks for this '
               'password.</div></div></div>')
    if tested == 'ok':
        status = '<span class="lat-badge lat-badge--ok">✓ Logged in. No export was started.</span>'
    elif cert_open:
        status = '<span class="lat-badge lat-badge--bad">Certificate not trusted</span>'
    elif tested == 'auth':
        status = '<span class="lat-badge lat-badge--bad">User name or password rejected</span>'
    elif tested == 'other':
        status = f'<span class="lat-badge lat-badge--bad" style="white-space:normal">{e(conn.get("tested_text"))}</span>'
    else:
        status = ('<span class="muted sm" id="conn-test-hint">Type the address, user name and password '
                  'to test.</span>')
    out.append('<div class="lat-card"><h3>Connection test</h3><div class="rowbtns" style="margin-top:0">'
               + button('/conn-test', 'Test login', ident='conn-test', off=True) + status + '</div>')
    if cert:
        # Said with the server it applies to: the choice is dropped for any other address.
        server = (cert.get('address') or '').split('//', 1)[-1].split('/', 1)[0]
        to = f' for {e(server)}' if server else ''
        how = (f'Certificate file: {e(Path(cert.get("path", "")).name)}{to}.'
               if cert.get('mode') == 'file' else
               (f'Certificate check is off for {e(server)}.' if server
                else 'Certificate check is off.'))
        out.append(f'<div class="lat-banner lat-banner--info" style="margin-top:10px">{how} '
                   + link('/conn-cert-undo', 'Undo') + '</div>')
    elif cert_open:
        out.append('<div class="lat-banner lat-banner--warn" style="margin-top:10px"><b>Certificate not '
                   'trusted.</b> The server certificate is not issued by an authority that this computer '
                   'trusts, which is normal for a company certificate authority. Select the certificate '
                   'file of that authority.<div class="rowbtns">'
                   + button('/conn-cert-file', 'Select certificate file…', primary=True)
                   + '</div><div class="sm" style="margin-top:8px">'
                   + link('/conn-cert-skip', 'Skip certificate check')
                   + '. The server identity is not verified. Use only on a trusted network.</div></div>')
    out.append('</div></div></div></div>')
    foot = (button('/go', '← Back', to='open') + '<span class="say" id="conn-say">'
            + ('Select a certificate option to continue.' if cert_open else
               'Type the address, user name, password and export password (twice) to continue.')
            + '</span>' + button('/connect', 'Log in and download', primary=True, large=True, off=True,
                                 ident='conn-go', uses='connect'))
    return ''.join(out), foot


# ---------------------------------------------------------------------------
# 2. Choose content

def _file_purpose(node) -> str:
    """``, metric configuration`` for a configuration file: what it is for,
    which is the page it sits on in VCF Operations."""
    from vcfcf_migrator.containers import CONFIG_FILE_FOLDERS
    if node.kind != 'configfile':
        return ''
    return ', ' + CONFIG_FILE_FOLDERS.get(node.ident.split('/', 1)[0], 'other').lower()


def _rail_button(state, key: str, text: str, count: int, tip: str = '') -> str:
    on = state.filter_kind == key
    return (f'<button type="button" class="{"on" if on else ""}" data-act="/filter" data-f="{e(key)}" '
            f'id="rail-{e(key)}" aria-pressed="{str(on).lower()}"' + (f' title="{e(tip)}"' if tip else '')
            + f'><span>{e(text)}</span><span class="cnt">{count}</span></button>')


def rail(state) -> str:
    counts = state.graph.counts()
    unfinished = len(state.graph.hollow_dashboards())
    out = ['<div class="rail" role="navigation" aria-label="Filter"><div class="cap">Filter</div>',
           _rail_button(state, 'all', 'All', len(state.graph.nodes)),
           _rail_button(state, 'in', 'In bundle', len(state.selection_keys()))]
    if unfinished:
        out.append(_rail_button(state, 'unf', 'Never finished loading', unfinished))
    out.append('<div class="sep"></div><div class="cap">Type</div>')
    for kind in KIND_ORDER + sorted(set(counts) - set(KIND_ORDER)):
        if counts.get(kind):
            out.append(_rail_button(state, kind, kind_many(kind), counts[kind], kind_what(kind)))
    return ''.join(out) + '</div>'


def _row(state, node, included, picked) -> str:
    graph, ins = state.graph, state.insight
    key = node.key
    is_in, mine = key in included, key in picked
    auto = is_in and not mine
    name = _label(state, key)
    plain = e(state.label(key))
    tags = []
    if auto:
        tags.append('<span class="lat-badge lat-badge--accent">Added automatically</span>')
    if node.hollow:
        tags.append('<span class="lat-badge lat-badge--warn">Never finished loading</span>')
    if key in ins.blocked:
        tags.append('<span class="lat-badge lat-badge--bad">Missing dependency</span>')
    else:
        for catch in _insight.catches(graph, node):
            if catch.listed:
                tags.append(f'<span class="lat-badge lat-badge--warn">{e(catch.badge)}</span>')
    if node.stock_or_derived:
        tags.append('<span class="lat-badge lat-badge--warn">Replaces a built-in dashboard</span>')
    ident = anchor(key)
    if auto:
        box = (f'<input type="checkbox" id="tick-{ident}" checked disabled '
               f'aria-label="{plain} (added automatically)">')
    else:
        box = (f'<input type="checkbox" id="tick-{ident}" data-act="/select" data-key="{e(key)}"'
               + (' checked' if mine else '')
               + f' aria-label="{"Remove " if mine else "Add "}{plain}">')
    sub = kind_one(node.kind) + _file_purpose(node)
    if auto:
        sub += ' · needed by ' + e(state._names(state.needed_by(key, included)))
    if key in ins.twins:
        sub += f' · {len(ins.twins[key]) + 1} copies'
    if node.hollow and not is_in:
        sub += ' · excluded unless selected'
    focused = state.focus_key == key
    return (f'<div class="it{" in" if is_in else ""}{" focus" if focused else ""}" data-act="/focus" '
            f'data-key="{e(key)}" id="{ident}"' + (' data-into-view' if focused and state.reveal else '')
            + f'><label class="chk">{box}</label><span><button type="button" class="nmb" data-act="/focus" '
            f'data-key="{e(key)}" id="name-{ident}">{name}</button><div class="sub">{sub}</div></span>'
            f'<span class="tags">{"".join(tags)}</span></div>')


def list_parts(state) -> dict:
    """The list, its count and its bulk button: drawn with the screen, and
    again on their own as the search box is typed in."""
    nodes = state.visible_nodes()
    total = len(state.graph.nodes)
    included, picked = state.selection_keys(), state.selected_keys()
    count = f'All {len(nodes)}' if len(nodes) == total else f'{len(nodes)} of {total}'
    addable = state.addable(nodes)
    # The number is on the button before it is pressed: it acts on that many,
    # and brings its dependencies along.
    add_label = (f'Add all {len(addable)}' if len(addable) == len(nodes)
                 else f'Add {len(addable)} of {len(nodes)}')
    held = len(nodes) - len(addable) - sum(1 for n in nodes if n.key in included)
    along = state.add_cost(addable) if len(addable) > 1 else 0
    addall, addnote = '', ''
    if len(addable) > 1:
        addall = button('/add-shown', add_label, ident='add-shown')
        notes = ([f'adds {plural(along, "dependency", "dependencies")}'] if along > 0 else [])
        if held:
            notes.append(f'{held} need a decision')
        if notes:
            addnote = f'{e(", ".join(notes))}'
    if nodes:
        rows = ''.join(_row(state, node, included, picked) for node in nodes[:LIST_LIMIT])
        if len(nodes) > LIST_LIMIT:
            rows += (f'<div class="more">The first {LIST_LIMIT} of {len(nodes)} are shown. Type part of a '
                     'name in Find by name to narrow the list.'
                     + (f' {add_label} applies to all {len(addable)} that need no decision, including '
                        'rows that are not shown.' if addall else '') + '</div>')
    else:
        empty_bundle = state.filter_kind == 'in' and not state.filter_text
        rows = ('<div class="empty"><b>' + ('Bundle is empty' if empty_bundle else 'No matches')
                + '</b>' + ('Select content in the list to add it. ' if empty_bundle else
                            f'No names contain "{e(state.filter_text)}"'
                            + ('' if state.filter_kind == 'all' else ' in this filter') + '. ')
                + '<div class="rowbtns" style="justify-content:center">'
                + button('/show-all', 'Show all') + '</div></div>')
    return {'list': rows, 'cnt': count, 'addall': addall, 'addnote': addnote}


def _tree(state, key: str, seen: set, budget: List[int]) -> str:
    graph = state.graph
    out = []
    children = [k for k in graph.edges.get(key, []) if k not in seen and k in graph.nodes]
    seen.update(children)
    for child in children:
        if budget[0] <= 0:
            break
        budget[0] -= 1
        node = graph.nodes[child]
        below = _tree(state, child, seen, budget)
        out.append(f'<li><span class="ty">{kind_one(node.kind)}</span><span>'
                   + link('/focus', state.label(child), key=child, reveal='1') + '</span>'
                   + (f'<ul>{below}</ul>' if below else '') + '</li>')
    node = graph.nodes[key]
    for gap in _insight.hard_gaps(graph, key):
        kind, name = _insight.missing_thing(gap)
        out.append(f'<li class="gone"><span class="ty">{e(kind)}</span><span><b>{e(name)}</b> '
                   '<span class="lat-badge lat-badge--bad">Not in this export</span></span></li>')
    for catch in _insight.catches(graph, node):
        for kind, name, why in catch.gone:
            out.append(f'<li class="gone soft"><span class="ty">{e(kind)}</span><span><b>{e(name)}</b> '
                       f'<span class="lat-badge lat-badge--warn">{e(why)}</span></span></li>')
    return ''.join(out)


def _amber_line(count: int) -> str:
    """The amber rows under Dependencies: references that are not in the export and do not block the move."""
    if not count:
        return ''
    return (f' Amber: {sp(count, "reference")} not in the export. '
            + ('It does' if count == 1 else 'They do') + ' not block the move.')


def detail(state) -> str:
    graph, ins = state.graph, state.insight
    node = graph.nodes.get(state.focus_key)
    if node is None:
        return ('<div class="empty" style="padding-top:60px"><b>Nothing selected</b>Select content to add '
                'it to the bundle. Dependencies are added automatically.<br><br>Click a name to show its '
                'details.</div>')
    key = node.key
    included = state.selection_keys()
    mine, is_in = key in state.picked, key in included
    closure = _insight.reach(graph, key)
    hard = [(graph.nodes[k], gap) for k in closure for gap in _insight.hard_gaps(graph, k)]
    gone_soft = sum(len(c.gone) for k in closure for c in _insight.catches(graph, graph.nodes[k]))
    own = _insight.catches(graph, node)
    # "Missing" means one thing on every screen: not in the export, and Save
    # is held until it is answered. A reference that is gone without stopping
    # the move (a deleted view behind one widget, a broken link, a custom
    # group that the target must have) is listed in amber and counted apart.
    gone = len(hard)
    total = len(closure) - 1 + gone
    owner = graph.owner_names.get(node.owner, '') if node.owner else ''
    out = [f'<div class="detail"><h3 style="font-size:17px;margin-bottom:2px">{_label(state, key)}</h3>'
           f'<div class="kind">{kind_one(node.kind)}{_file_purpose(node)}'
           + (f', owned by {e(owner)} on the source' if owner else '') + f'. {kind_what(node.kind)}</div>']
    twins = ins.twins.get(key, [])
    if twins:
        def changed(n):
            return f' (changed {e(_when(n.modified))})' if n.modified else ''
        others = [graph.nodes[k] for k in twins]
        out.append(f'<div class="lat-banner lat-banner--info" style="margin-bottom:10px"><b>'
                   f'{len(twins) + 1} copies.</b> Owner of this copy: {e(owner)}{changed(node)}. '
                   + ('Other copy: ' if len(others) == 1 else 'Other copies: ')
                   + listing([e(graph.owner_names.get(o.owner, 'Unknown owner')) + changed(o) for o in others])
                   + '. One copy is normally enough. '
                   + link('/focus', 'Show other copy', key=others[0].key, reveal='1') + '</div>')
    if node.hollow:
        waiting = [w for w in node.waiting_on if w]
        out.append('<div class="lat-banner lat-banner--warn" style="margin-bottom:10px"><b>Never finished '
                   'loading on the source.</b> ' + (f'It was waiting for {e(listing(waiting))}.' if waiting
                                                    else 'The export does not state why.')
                   + ' The dashboard is empty on the source and would be empty on the target. Repair it on '
                     'the source and export again. It is excluded unless selected, and Review asks for '
                     'confirmation.</div>')
    if hard:
        things = [_insight.missing_phrase(gap) for _n, gap in hard]
        shown = listing(things[:3]) + (f' and {len(things) - 3} more' if len(things) > 3 else '')
        out.append('<div class="lat-banner lat-banner--bad" style="margin-bottom:10px"><b>Missing '
                   f'dependency.</b> Requires {e(shown)}, which is not in the export (marked red in '
                   'Dependencies). Without it the content is incomplete on the target, unless the target '
                   'already has it. Export again with the dependency, or add the content as it is: Review '
                   'asks for confirmation.</div>')
    for catch in own:
        out.append(f'<div class="lat-banner lat-banner--warn" style="margin-bottom:10px"><b>{e(catch.badge)}.'
                   f'</b> {e(catch.text)}</div>')
    if node.stock_or_derived:
        out.append('<div class="lat-banner lat-banner--warn" style="margin-bottom:10px"><b>Replaces a '
                   'built-in dashboard.</b> This dashboard ships with VCF Operations, so the target has its '
                   'own copy. Importing overwrites it. Review asks for confirmation if the dashboard is '
                   'added.</div>')
    warn = node.hollow or node.stock_or_derived or bool(hard)
    out.append('<div class="rowbtns" style="margin:0 0 14px">')
    if mine:
        along = state.leave_cost([key])
        out.append(button('/select', f'Leave out {state.label(key)}'
                          + (f' and {plural(along, "dependency", "dependencies")}' if along > 0 else ''),
                          key=key, on='0'))
    elif is_in:
        out.append('<span class="lat-badge lat-badge--accent" style="white-space:normal">In bundle, '
                   f'needed by {e(state._names(state.needed_by(key, included)))}</span>'
                   '<span class="muted sm">To remove it, leave out '
                   f'{e(state._names(state.needed_by(key, included)))}.</span>')
    else:
        out.append(button('/select', 'Add to bundle', primary=not warn, key=key, on='1'))
    if hard and not is_in:
        out.append(button('/fuller', 'Open export with dependencies…',
                          want=_insight.missing_phrase(hard[0][1])))
    if node.kind in ('dashboard', 'view'):
        out.append(button('/preview', 'Preview', key=key))
    out.append('</div>')
    if node.hollow:
        out.append('<h3>Dependencies unknown</h3><p class="muted sm">The export does not record the '
                   'dependencies of a dashboard that never finished loading.</p>')
    elif total:
        out.append(f'<h3>Dependencies ({total})'
                   + (f', {gone} missing' if gone else '') + '</h3><p class="muted sm">'
                   + ('Dependencies in the export are added automatically.' if gone
                      else 'All are in the export and are added automatically.')
                  
                   + _amber_line(gone_soft) + '</p>')
    elif gone_soft:
        out.append('<h3>No dependencies</h3><p class="muted sm">' + _amber_line(gone_soft).strip()
                   + '</p>')
    else:
        out.append('<h3>No dependencies</h3>')
    budget = [TREE_LIMIT]
    tree = _tree(state, key, {key}, budget)
    if tree:
        out.append(f'<ul class="lat-tree needs">{tree}</ul>')
        if budget[0] <= 0 and len(closure) - 1 > TREE_LIMIT:
            out.append(f'<p class="muted sm" style="margin-top:6px">{len(closure) - 1 - TREE_LIMIT} more '
                       'dependencies are not shown.</p>')
    users = ins.used_by.get(key, [])
    if users:
        out.append('<h3 style="margin-top:14px">Used by</h3><ul class="lat-tree needs">')
        for user in users[:USED_BY_LIMIT]:
            out.append(f'<li><span class="ty">{kind_one(graph.nodes[user].kind)}</span><span>'
                       + link('/focus', state.label(user), key=user, reveal='1') + '</span></li>')
        out.append('</ul>')
        if len(users) > USED_BY_LIMIT:
            out.append(f'<p class="muted sm">{len(users) - USED_BY_LIMIT} more are not shown.</p>')
    return ''.join(out) + '</div>'


def choose_screen(state) -> Tuple[str, str]:
    parts = list_parts(state)
    toast = _note(state, 'toast')
    if state.stale:
        toast += ('<div class="lat-banner lat-banner--warn toast" role="status"><b>Selection changed after '
                  'saving.</b> The saved bundle does not include the change. Save again.</div>')
    middle = ('<div class="lat-card panel"><div class="head"><div class="searchrow">'
              f'<input class="lat-input" id="q" placeholder="Find by name" aria-label="Find by name" '
              f'value="{e(state.filter_text)}" autocomplete="off"><span class="cnt" id="cnt">{parts["cnt"]}'
              f'</span><span id="addall">{parts["addall"]}</span></div>'
              f'<div class="muted sm" id="addnote" style="margin-top:4px">{parts["addnote"]}</div></div>'
              f'<div class="body" id="list" data-scroll="list">{parts["list"]}</div>'
              f'<div id="toast">{toast}</div></div>')
    main = (f'<div class="cols">{rail(state)}{middle}<div class="lat-card panel"><div class="body" '
            f'id="detail" data-scroll="detail-{anchor(state.focus_key)}">{detail(state)}</div></div></div>')
    state.reveal = False
    chosen, total = len(state.picked), len(state.selection_keys())
    auto = total - chosen
    if chosen:
        say = (f'<b>In bundle: {total}.</b> Selected: {chosen}. Added automatically: {auto}. '
               + link('/filter', 'Show bundle', f='in') + ' &nbsp; '
               + link('/clear', 'Empty bundle'))
    else:
        say = 'Select content to continue.'
    following = 'check'
    foot = (button('/go', '← Open another export', to='open') + f'<span class="say">{say}</span>'
            + button('/go', f'Next: {STEP_NAMES[following].lower()} →', primary=True, large=True,
                     off=not chosen, ident='next', to=following))
    return main, foot


# ---------------------------------------------------------------------------
# 3. Dashboard owner

def _owners(state, nodes) -> List[str]:
    return _tasks.owner_names(state.graph, nodes)


def _shared_with(state, node) -> str:
    groups = [name for name, _d in state.graph.dashboard_shares.get((node.owner, node.ident), [])]
    return e(listing([g or 'a group' for g in groups])) if groups else 'Not shared'


def _copies_question(state, copies) -> Tuple[str, str]:
    graph = state.graph
    dashboards = state.dashboards()
    name = e(copies[0].name)
    cards = []
    for node in copies:
        owner = e(graph.owner_names.get(node.owner, 'Unknown owner'))
        others = [n.key for n in copies if n.key != node.key]
        if state.can_keep_copy(node.key):
            action = button('/keep-copy', 'Keep this copy', primary=True, key=node.key,
                            ident='keep-' + anchor(node.key))
        else:
            needs = [k for other in others for k in state.needed_by(other)] or others
            action = ('<span class="muted sm">The other copy is a dependency of '
                      f'{e(state._names(list(dict.fromkeys(needs))))}. To keep only this copy, leave out '
                      'that content.</span>')
        cards.append(f'<div class="lat-card copy"><h3 style="font-size:15px">Copy owned by {owner}</h3>'
                     f'<dl><dt>Owner on the source</dt><dd>{owner}</dd><dt>Last changed</dt>'
                     f'<dd>{e(_when(node.modified)) or "Not recorded"}</dd><dt>Shared with</dt>'
                     f'<dd>{_shared_with(state, node)}</dd></dl><div class="rowbtns" style="margin-top:auto">'
                     + action + button('/preview', 'Preview', key=node.key) + '</div></div>')
    count = len(copies)
    cards.append('<div class="lat-card copy"><h3 style="font-size:15px">'
                 + ('Both copies' if count == 2 else f'All {count} copies') + ', original owners</h3>'
                 f'<p style="font-size:13px">{"Both copies are" if count == 2 else "All copies are"} imported '
                 'under their original owners. This also sets the owner of every dashboard in the bundle to '
                 'its owner on the source. The import or the owner mapping can fail unless these users exist '
                 f'on the target: {e(listing(_owners(state, dashboards)))}.</p>'
                 '<div class="rowbtns" style="margin-top:auto">'
                 + button('/owner', 'Keep both copies' if count == 2 else f'Keep all {count} copies',
                          mode='source', both='1', ident='keep-both') + '</div></div>')
    main = ('<div class="center scrolls" style="max-width:1100px">' + _note(state, style='margin-bottom:10px')
            + f'<h2>Copies of {name}</h2><p class="muted">'
            + (f'{cap(spell(count))} users' if count < 10 else f'{count} users')
            + ' on the source own a copy of this dashboard, and '
            + ('both copies are' if count == 2 else 'more than one copy is')
            + ' in the bundle. A dashboard can exist only once per owner, so under one owner on the target '
              'one copy would replace another. Keep one copy, or import all copies under their original '
              f'owners.</p><div class="three" style="grid-template-columns:repeat({min(count + 1, 4)},1fr)">'
            + ''.join(cards) + '</div></div>')
    return main, (button('/go', '← Back to content', to='choose')
                  + '<span class="say">Select an option to continue.</span>')


def _merge_question(state) -> Tuple[str, str]:
    dashboards = state.dashboards()
    main = ('<div class="center">' + _note(state, style='margin-bottom:10px')
            + '<h2>Different dashboard owners</h2><p class="muted">The selected dashboards have different '
              'owners on the source. Their files cannot be combined under one owner without changes. Keep '
              'the original owners, or select dashboards of one owner only.</p><div class="two">'
              '<div class="lat-card copy"><h3 style="font-size:15px">Original owners</h3>'
              '<p style="font-size:13px">This also sets the owner of every dashboard to its owner on the '
              'source. The import or the owner mapping can fail unless these users exist on the target: '
              f'{e(listing(_owners(state, dashboards)))}.</p><div class="rowbtns" style="margin-top:auto">'
            + button('/owner', 'Keep original owners', primary=True, mode='source', ident='keep-both')
            + '</div></div><div class="lat-card copy"><h3 style="font-size:15px">One owner only'
              '</h3><p style="font-size:13px">Leave out the dashboards of all owners but one. Click a '
              'dashboard name to show its owner.</p>'
              '<div class="rowbtns" style="margin-top:auto">'
            + button('/go', 'Back to content', to='choose') + '</div></div></div></div>')
    return main, (button('/go', '← Back to content', to='choose')
                  + '<span class="say">Select an option to continue.</span>')


def _owner_option(state, mode: str, title: str, text: str) -> str:
    on = state.owner_mode == mode
    return (f'<label class="opt{" on" if on else ""}"><input type="radio" name="own" id="own-{mode}" '
            f'data-act="/owner" data-mode="{mode}"{" checked" if on else ""}><span><b>{title}</b>'
            f'<span class="t">{text}</span></span></label>')


def owner_screen(state) -> Tuple[str, str]:
    graph = state.graph
    dashboards = state.dashboards()
    if not dashboards:
        main = ('<div class="center"><h2>No dashboards</h2><p class="muted">The bundle has no dashboards. '
                'This step does not apply.</p></div>')
        return main, (button('/go', '← Back to content', to='choose') + '<span class="say"></span>'
                      + button('/go', 'Next: review →', primary=True, large=True, to='review', ident='next'))
    question = state.owner_question()
    if question == 'copies':
        return _copies_question(state, state.copies_chosen()[0])
    if question == 'merge':
        return _merge_question(state)
    keep = state.owner_mode == 'source'
    mine = sum(1 for d in dashboards if d.key in state.picked)
    owners = e(listing(_owners(state, dashboards)))
    copies = [group for group in _copy_groups(state)]
    left = ['<div class="scrolls">', _note(state),
            f'<h2 style="margin-top:{"10px" if state.note else "0"}">Dashboard owner on the target</h2>'
            '<p class="muted">'
            + f'Dashboards: {len(dashboards)}. Selected: {mine}. Added automatically: {len(dashboards) - mine}.'
            + '</p>']
    if state.target_answers:
        from .target import questions, LABELS
        facts = [e(q.name) + ': ' + LABELS[state.target_answers[q.key].status]
                 + (' (answer undone)' if q.key in state.target_undone else '')
                 for q in questions(state) if q.category == 'owner' and q.key in state.target_answers]
        left.append('<div class="lat-banner">Target owner checks: ' + '; '.join(facts) + '</div>')
    back = (f' <b>Selecting this option returns to the copy question for {e(copies[0][0].name)}.</b>'
            if copies else '')
    left.append(_owner_option(
        state, 'admin', 'Built-in admin user <span class="lat-badge lat-badge--ok">Safest</span>',
        'Every dashboard is imported, because the admin user exists on every target. Sharing with directory '
        'groups must be set up again manually.' + back))
    left.append(_owner_option(
        state, 'source', 'Same owner as on the source <span class="lat-badge lat-badge--warn">May fail</span>',
        f'Each dashboard is imported under its owner on the source: {owners}. Sharing is kept.'
        + (f' <b>{"Both" if len(copies[0]) == 2 else "All"} copies of {e(copies[0][0].name)} stay in the '
           'bundle with this option.</b>' if copies else '')
        + '<span class="w"><b>Warning:</b> The import or the owner mapping can fail if a user does not '
          'exist on the target. A dashboard whose owner or group is missing there is skipped. '
          'Unconfirmed users remain on the checklist.</span>'))
    left.append('</div>')
    rows = []
    directory_group = ''
    for node in dashboards:
        owner = graph.owner_names.get(node.owner, 'Unknown owner')
        directory = _tasks.directory_groups(graph, node)
        local = _tasks.local_groups(graph, node)
        directory_group = directory_group or (directory[0] if directory else '')
        who = e(owner) if keep else 'admin'
        answer = state.target_answers.get('owner:' + node.owner)
        if keep and answer and answer.question.key not in state.target_undone:
            from .target import LABELS
            tone = 'ok' if answer.status == 'present' else ('bad' if answer.status == 'absent' else 'warn')
            who += (f'<div><span class="lat-badge lat-badge--{tone}">'
                    + LABELS[answer.status] + ' on target</span></div>')
        elif keep and owner != 'admin':
            who += (f'<div><span class="lat-badge lat-badge--warn">Skipped if {e(owner)} does not exist on '
                    'the target</span></div>')
        if directory:
            if keep:
                share = (f'Shared with {e(listing(directory + local))}<div><span class="lat-badge '
                         'lat-badge--warn">Dashboard skipped if the target lacks the group</span></div>')
            else:
                share = ('<span class="lat-badge lat-badge--warn">Sharing not carried over</span> Share with '
                         f'{e(listing(directory))} again after import'
                         + (f'. Still shared with {e(listing(local))}.' if local else '.'))
        elif local:
            share = f'Shared with {e(listing(local))}'
        else:
            share = 'Not shared'
        rows.append(f'<tr><td><b>{_label(state, node.key)}</b>'
                    + ('' if node.key in state.picked else '<div class="muted sm">added automatically</div>')
                    + f'</td><td>{who}</td><td>{share}</td></tr>')
    right = ('<div class="lat-card panel"><div class="head"><h3 style="margin:0">Result on the target</h3></div>'
             '<div class="body" data-scroll="owner-table"><table class="lat-table fixed"><thead><tr>'
             '<th style="width:34%">Dashboard</th><th style="width:28%">Owner on the target</th>'
             '<th>Sharing after import</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table>'
             + (f'<p class="sm muted" style="padding:10px 12px 0">{e(directory_group)} is a directory group. '
                'If the target is not connected to the same directory, the group does not exist there, so '
                'the admin option drops that sharing.</p>' if directory_group else '')
             + '</div></div>')
    main = f'<div class="split">{"".join(left)}{right}</div>'
    foot = (button('/go', '← Back to content', to='choose') + '<span class="say"></span>'
            + button('/go', 'Next: review →', primary=True, large=True, to='review', ident='next'))
    return main, foot


def _copy_groups(state):
    return state.copies_chosen()


# ---------------------------------------------------------------------------
# 4. Review

_GROUP_TITLES = {'must': 'Decisions required', 'kept': 'Decisions made', 'know': 'Warnings',
                 'more': 'Summary'}


def _dot(issue) -> str:
    if issue.group == 'must':
        return '<span class="ico sm2 bad">!</span>'
    if issue.group == 'kept':
        return '<span class="ico sm2 ok">✓</span>'
    if issue.group == 'know':
        return '<span class="ico sm2 info">i</span>'
    return f'<span class="ico sm2 info">{"→" if issue.id == "todo" else "≡"}</span>'


def _chain(state, pick: str, node, gap) -> str:
    graph = state.graph
    keys = _insight.path(graph, pick, node.key)
    lines = []
    for first, second in zip(keys, keys[1:]):
        lines.append(f'{_label(state, first)} uses the {kind_one(graph.nodes[second].kind).lower()} '
                     f'{_label(state, second)}.')
    lines.append(f'{_label(state, node.key)} needs {e(_insight.missing_phrase(gap))}, which is '
                 '<b>not in the export</b>.' + ('' if not _insight.find_hint(gap)
                                                else ' ' + e(_insight.find_hint(gap))))
    return '<ul class="chain">' + ''.join(f'<li>{line}</li>' for line in lines) + '</ul>'


def _dropped_detail(state) -> str:
    """The content types that the source would not export, and the action for each."""
    out = ['<p>The source is an older VCF Operations version that does not export every content type. '
           'The export omits the types listed here.</p>']
    if 'CUSTOM_PROFILES' in state.source_dropped:
        out.append('<div class="prob"><p><b>Custom profiles are not in the export,</b> so the bundle '
                   'carries none. A dashboard or view that uses one is marked "Uses a capacity profile to '
                   'check", and the checklist has a task for it.</p>'
                   '<p class="muted">To move a custom profile, create it again on the target. On the source, '
                   'open the Operations menu, then Configurations, then Custom Profiles, and note its sizes.'
                   '</p></div>')
    if 'CONFIG_FILES' in state.source_dropped:
        out.append('<div class="prob"><p><b>Configuration files are not in the export,</b> so the '
                   'bundle carries none. A dashboard whose widget takes its metrics from one is marked '
                   '"Missing dependency", and Review asks for a decision.</p>'
                   '<p class="muted">To move a configuration file, copy it manually. On the source, open '
                   'the Operations menu, then Configurations, then Configuration Files, and copy the '
                   'content. On the target, add a file with the same name.</p></div>')
    out.append('<p class="muted">No decision required.</p>')
    return ''.join(out)


def _issue_detail(state, issue, tasks) -> str:
    graph = state.graph
    out = [f'<div class="detail"><h3 style="font-size:16px;margin-bottom:10px">{e(issue.title)}</h3>']
    if issue.task is not None:
        out.append(f'<p>{e(issue.task.why)}</p>')
        if issue.task.id == 'users':
            out.append('<p class="muted">The owner option "Same owner as on the source" is selected. The '
                       'users or sharing groups still need verification before import. '
                       'The built-in admin user avoids the risk.</p><div class="rowbtns">'
                       + button('/go', 'Change owner', to='owner') + '</div>')
        else:
            out.append('<p class="muted">No decision required. The checklist has the steps.</p>')
    elif issue.share is not None:
        node = issue.share
        groups = e(listing(_tasks.directory_groups(graph, node)))
        out.append(f'<p>{_label(state, node.key)} is shared with {groups} (directory group) on the source. '
                   'Sharing is not carried over with the selected owner, so initially only the owner sees '
                   'the dashboard.</p><p class="muted">Sharing again is on the checklist. Alternatively, '
                   'select "Same owner as on the source", which carries the sharing and fails if the '
                   'target lacks the user or the group.</p><div class="rowbtns">'
                   + button('/go', 'Change owner', to='owner') + '</div>')
    elif issue.merge:
        if issue.merge == 'unresolved':
            out.append('<p>A widget is bound to an object that the export does not describe. Under a '
                       'single owner the binding cannot be kept, so the widget can be empty on the '
                       'target.</p><p class="muted">Check the widget on the source, or select "Same owner '
                       'as on the source", which leaves each dashboard unchanged.</p>')
        else:
            out.append('<p>A text file has the same internal name as a text file in another selected '
                       'dashboard. The app renames one inside the bundle so that both keep their content '
                       'under one owner. The displayed text does not change.</p>'
                       '<p class="muted">No action required.</p>')
        out.append('<div class="rowbtns">' + button('/go', 'Change owner', to='owner') + '</div>')
    elif issue.pick:
        pick = issue.pick
        picks = issue.picks or [pick]
        many = len(picks) > 1
        name = _label(state, pick)
        if many:
            kinds = kind_counts({k: [graph.nodes[p].kind for p in picks].count(k)
                                 for k in dict.fromkeys(graph.nodes[p].kind for p in picks)}, KIND_ORDER)
            out.append(f'<h3>Required by {kinds}</h3><ul class="chain scrollbox">'
                       + ''.join(f'<li>{_label(state, p)}</li>' for p in picks) + '</ul>')
        shown_gaps = set()
        for node, gap in issue.hard:
            if (gap.kind, gap.ident, gap.name) in shown_gaps:
                continue
            shown_gaps.add((gap.kind, gap.ident, gap.name))
            out.append(f'<div class="prob">{_chain(state, pick, node, gap)}<p class="muted">Without it '
                       f'{"the content" if many else name} is incomplete on the target, unless the target '
                       'already has it. An export omits some content that ships with VCF Operations, and '
                       'this dependency has no confirmed target answer.'
                       + (' The source was queried and gave no answer.'
                          if state.graph.source_asked and gap.kind in _ASKABLE else '')
                       + '</p></div>')
        for node in issue.stock:
            same = node.key == pick
            other = _label(state, node.key)
            out.append('<div class="prob"><p>'
                       + ('' if same else f'{name} depends on the dashboard {other}. ')
                       + f'{other} ships with VCF Operations, so the target has its own copy. '
                         '<b>Importing overwrites the copy on the target.</b></p><p>'
                       + ('' if same else f'{name} cannot be imported without {other}, so the decision '
                                          f'covers {name} as a whole. ')
                       + f'Keep it only if the target should have the version of {other} from the source, '
                         'for example because it was modified on the source.</p></div>')
        for node in issue.unfinished:
            same = node.key == pick
            waiting = [w for w in node.waiting_on if w]
            out.append('<div class="prob"><p>'
                       + ('The dashboard' if same else
                          f'{name} depends on the dashboard {_label(state, node.key)}, which')
                       + ' never finished loading on the source, so its widgets are empty. '
                       + (f'It was waiting for {e(listing(waiting))}.' if waiting
                          else 'The export does not state what it was waiting for.')
                       + (f' The source retried {sp(node.import_attempts, "time")}.'
                          if node.import_attempts else '')
                       + '</p><p><b>It is empty on the target too.</b> Repair it on the source and import '
                         'it later, or keep it and repair it on the target (the checklist has the '
                         'task).</p></div>')
        if not issue.hard:
            for node, catch in issue.catches:
                out.append('<div class="prob"><p>'
                           + ('' if node.key == pick else f'{name} depends on {_label(state, node.key)}. ')
                           + f'{e(catch.text)}</p>'
                           + ('<p class="muted">No decision required. The checklist has the action.</p>'
                              if catch.task else '<p class="muted">No decision required.</p>') + '</div>')
        along = state.leave_cost(picks)
        leave_label = ('Leave out ' + (kinds if many else state.label(pick))
                       + (f' and {plural(along, "dependency", "dependencies")}' if along > 0 else ''))
        if issue.group == 'know':
            out.append('<div class="rowbtns">' + button('/leave', leave_label, key=pick) + '</div>')
        elif issue.group == 'kept':
            out.append('<h3 style="margin-top:6px">Decision</h3><div class="rowbtns" style="margin-top:0">'
                       '<span class="lat-badge lat-badge--ok">✓ Kept in bundle</span>'
                       + button('/leave-issue' if many else '/leave', leave_label,
                                **({'id': issue.id} if many else {'key': pick})) + '</div>'
                       + ('<p class="sm muted" style="margin-top:10px">The missing dependency was confirmed '
                          'as existing on the target. The decision is recorded in the report, and the '
                          'checklist has a task to verify it after the import.</p>' if issue.hard else ''))
        else:
            unnamed = [gap for _n, gap in issue.hard if not _insight.is_identified(gap)]
            out.append('<h3 style="margin-top:6px">Decision</h3><div class="rowbtns" style="margin-top:0">'
                       + button('/leave-issue' if many else '/leave', leave_label, primary=True,
                                ident='leave-out', focus=True, **({'id': issue.id} if many else {'key': pick})))
            if issue.hard:
                # One answer covers everything listed here, so it says so
                # when what is listed is more than the missing content.
                also = bool(issue.stock or issue.unfinished)
                out.append(button('/fuller', 'Open export with dependencies…',
                                  want=_insight.missing_phrase(issue.hard[0][1])))
                if not unnamed:
                    out.append(button('/keep-in', ('Keep in bundle: dependency exists on the target, other '
                                                   'warnings accepted' if also else
                                                   'Keep in bundle: dependency exists on the target'),
                                      id=issue.id, ident='keep-in'))
                out.append('</div><p class="sm muted" style="margin-top:10px">Leaving out affects only this '
                           'bundle. Other selections stay.'
                           + (' Keeping in records the answer in the report and adds a verification task to '
                              'the checklist.' if not unnamed else
                              ' Keeping in is not offered, because the export does not identify the missing '
                              'content, so nothing can be checked on the target.') + '</p>')
            else:
                out.append(button('/keep-in', 'Keep in bundle', id=issue.id, ident='keep-in') + '</div>')
    elif issue.id == 'dropped':
        out.append(_dropped_detail(state))
    elif issue.id == 'todo':
        out.append('<p class="muted">The checklist is shown task by task after saving.</p>'
                   '<ol style="padding-left:20px;margin:0">'
                   + ''.join(f'<li style="margin:5px 0">{e(task.title)}</li>' for task in tasks) + '</ol>')
    else:
        included = state.selection_keys()
        chosen = list(state.picked)
        auto = [k for k in state.selection.keys if k not in state.selected_keys()]
        out.append(f'<h3>Selected ({len(chosen)})</h3><table class="lat-table"><tbody>')
        for key in chosen[:LIST_LIMIT]:
            out.append(f'<tr><td class="mid"><b>{_label(state, key)}</b> <span class="muted sm">'
                       f'{kind_one(graph.nodes[key].kind)}</span></td><td class="mid" style="text-align:right">'
                       + button('/leave', 'Leave out', key=key, label=f'Leave out {state.label(key)}')
                       + '</td></tr>')
        out.append('</tbody></table>')
        if len(chosen) > LIST_LIMIT:
            out.append(f'<p class="muted sm">{len(chosen) - LIST_LIMIT} more are not shown. The filter In bundle '
                       'on the Select content step lists all.</p>')
        if auto:
            out.append(f'<h3 style="margin-top:14px">Added automatically ({len(auto)})</h3>'
                       '<table class="lat-table"><tbody>')
            for key in auto[:LIST_LIMIT]:
                out.append(f'<tr><td>{_label(state, key)} <span class="muted sm">'
                           f'{kind_one(graph.nodes[key].kind)}</span></td><td class="muted sm">needed by '
                           f'{e(state._names(state.needed_by(key, included)))}</td></tr>')
            out.append('</tbody></table>')
            if len(auto) > LIST_LIMIT:
                out.append(f'<p class="muted sm">{len(auto) - LIST_LIMIT} more are not shown.</p>')
    return ''.join(out) + '</div>'


def review_screen(state) -> Tuple[str, str]:
    from . import dependencies
    main, foot = _review_decisions(state)
    tabs = '<div class="rowbtns review-tabs">' + ''.join(
        button('/review-tab', name, tab=tab, primary=state.review_tab == tab)
        for tab, name in (('decisions', f'Decisions ({len(state.open_issues())})'),
                          ('dependencies', 'Dependencies'),
                          ('after', f'After import ({len(state.tasks())})'))) + '</div>'
    if state.review_tab == 'dependencies':
        main = dependencies.render(state)
    elif state.review_tab == 'after':
        main = '<div class="lat-card panel"><div class="body">' + ''.join(
            '<h3>' + e(t.title) + '</h3><p>' + e(t.why) + '</p>' + _steps_html(t.steps)
            for t in state.tasks()) + '</div></div>'
    return tabs + main, foot


def _review_decisions(state) -> Tuple[str, str]:
    graph = state.graph
    rows = state.issues()
    tasks = state.tasks()
    open_ = [i for i in rows if i.group == 'must']
    kept = [i for i in rows if i.group == 'kept']
    if not any(i.id == state.issue for i in rows):
        state.issue = (open_[0] if open_ else next(i for i in rows if i.id == 'todo')).id
    current = next(i for i in rows if i.id == state.issue)
    unfinished = [graph.nodes[k] for k in state.selection.keys if graph.nodes[k].hollow]
    confirmed = state.accepted_missing()
    if open_:
        status = ('<div class="lat-card status"><span class="ico bad">!</span><div><div class="big">'
                  f'Decisions required: {len(open_)}</div><div class="muted sm">Save is blocked until '
                  + ('the decision is' if len(open_) == 1 else 'each decision is')
                  + ' answered.</div></div></div>')
    else:
        text = ('Every dependency that the export lists is in the bundle.' if not confirmed else
                'Every dependency that the export lists is in the bundle, except '
                f'{sp(len(confirmed), "dependency", "dependencies")} confirmed as existing on the target.')
        if unfinished:
            names = e(listing([state.label(n.key) for n in unfinished]))
            one = len(unfinished) == 1
            text += (f' Not checked: {names} ({"it" if one else "they"} never finished loading, so the '
                     f'export does not record {"its dependencies" if one else "their dependencies"}).')
        if kept:
            text += ' Kept by decision: ' + e(listing([state.label(p) for i in kept
                                                       for p in (i.picks or [i.pick])])) + '.'
        outside = _insight.outside(state.graph, state.selection.keys)
        if outside:
            text += (f' {cap(sp(len(outside), "reference"))} {"is" if len(outside) == 1 else "are"} outside '
                     'what a bundle can carry. '
                     + ('It is' if len(outside) == 1 else 'They are')
                     + ' listed under Warnings and on the checklist.')
        status = ('<div class="lat-card status"><span class="ico ok">✓</span><div><div class="big">Ready to '
                  f'save</div><div class="muted sm">{text}</div></div></div>')
    items = ['<div class="ilist">']
    group = ''
    for issue in rows:
        if issue.group != group:
            group = issue.group
            items.append(f'<div class="grp">{_GROUP_TITLES[group]}</div>')
        items.append(f'<button type="button" class="{"on" if issue.id == state.issue else ""}" '
                     f'data-act="/issue" data-id="{e(issue.id)}" id="issue-{anchor(issue.id)}">{_dot(issue)}'
                     f'<span>{e(issue.title)}'
                     + (' <span class="muted sm">(kept in bundle)</span>' if issue.group == 'kept' else '')
                     + '</span></button>')
    items.append('</div><p class="muted sm bsum" style="padding:12px 12px 0;margin:0"><b style="color:'
                 'var(--ink)">In bundle:</b> '
                 + kind_counts(state.selection.counts(graph), KIND_ORDER) + '.</p>')
    main = (status + _note(state)
            + '<div class="split wide-right"><div class="lat-card panel"><div class="body" '
              f'data-scroll="issues">{"".join(items)}</div></div><div class="lat-card panel"><div class="body" '
              f'data-scroll="issue-{anchor(current.id)}">{_issue_detail(state, current, tasks)}</div></div></div>')
    foot = (button('/go', '← Back', to='owner' if state.dashboards() else 'choose')
            + '<span class="say">'
            + (f'Decisions required: {len(open_)}.' if open_ else
               ('Target answers are recorded in the report.' if state.target_answers else
                'Checked against the export only, not against the target.'))
            + '</span>' + button('/go', 'Next: save →', primary=True, large=True, off=bool(open_),
                                 to='save', ident='next'))
    return main, foot


# ---------------------------------------------------------------------------
# 5. Save

def saving(state) -> Tuple[str, str]:
    main = ('<div class="center"><h2>Save bundle</h2><div class="lat-card working" role="status">'
            f'<span class="spin"></span><div><b>Writing {e(state.job.name)}</b><div class="muted sm">'
            f'{e(_tasks.inside_line(state.graph, state.selection))}. The export is not changed.</div></div>'
            '</div></div>')
    return main, ''


def _folder_line(state) -> str:
    folder = state.save_folder
    home = Path.home()
    plain = _folder(folder)
    if folder.parent == home or folder == home:
        return e(plain)
    return f'{e(plain)} <span class="muted sm">({e(folder)})</span>'


def save_screen(state) -> Tuple[str, str]:
    graph = state.graph
    name, folder = state.save_name, _folder(state.save_folder)
    files = state.save_files()
    out = ['<div class="center">', _note(state, style='margin-bottom:12px')]
    if state.save_state == 'saved':
        described = [(files[0].name, 'Bundle to import on the target.', ''),
                     (files[1].name, 'Contents of the bundle and the checks made.',
                      button('/doc', 'View report', k='report', ident='read-report')),
                     (files[2].name, 'Tasks to complete on the target.',
                      button('/doc', 'View checklist', k='checklist', ident='read-checklist'))]
        out.append('<div class="lat-card status" style="margin-bottom:12px"><span class="ico ok">✓</span>'
                   f'<div><div class="big">Bundle saved</div><div class="muted sm">Saved in {e(folder)}. '
                   f'{e(_tasks.inside_line(graph, state.selection))}. Nothing is imported yet.'
                   + (' Keep the export password: the import on the target asks for it.'
                      if state.source_snapshot is not None else '') + '</div></div></div>'
                   f'<div class="lat-card"><h3>Saved files ({len(described)}) in {_folder_line(state)}</h3>'
                   '<table class="files"><tbody>'
                   + ''.join(f'<tr><td><b>{e(file)}</b><div class="muted sm">{what}</div></td>'
                             f'<td style="text-align:right;white-space:nowrap">{action}</td></tr>'
                             for file, what, action in described)
                   + '</tbody></table>'
                   + ('<div class="rowbtns">' + button('/show-in-folder', 'Show in folder', which='bundle')
                      + '</div>' if state.show_in_folder else '') + '</div>')
    else:
        out.append('<h2>Save bundle</h2><p class="muted">Writes a new ZIP file with the selected content '
                   'and its dependencies. Nothing is imported.</p>')
        if state.stale:
            out.append('<div class="lat-banner lat-banner--warn" role="status" style="margin-bottom:12px">'
                       '<b>Selection changed after the last save.</b> The saved files do not include the '
                       'change. Save again to replace them.</div>')
        if state.save_state == 'error':
            problem = state.save_problem
            if problem == 'same':
                text = (f'<b>Cannot overwrite the open export.</b> {e(name)} in {e(folder)} is the export, '
                        'and the app never changes it. Nothing was written. Choose a different name.')
                fix = 'Choose different name…'
            elif problem.startswith('build:'):
                text = ('<b>Bundle build failed.</b> Nothing was written. '
                        f'{e(problem[6:])}. In Review, leave out the dashboard named in the message, then '
                        'save again. If none is named, save a support report in Help and settings.')
                fix = ''
            else:
                why = ('The folder does not allow new files.' if problem == 'denied'
                       else f'System error: {e(problem[3:])}.')
                left = ('Nothing was written.' if not state.save_left else
                        'Partly written: ' + e(listing(state.save_left)) + '. Do not use these files.')
                text = f'<b>Cannot write to {e(folder)}.</b> {why} {left} Choose a different folder.'
                fix = 'Choose different folder…'
            out.append(f'<div class="lat-banner lat-banner--bad" role="alert" style="margin-bottom:12px">{text}'
                       + ('<div class="rowbtns">' + button('/pick-save', fix, primary=True, focus=True)
                          + '</div>' if fix else '') + '</div>')
        if state.save_state == 'exists':
            out.append('<div class="lat-banner lat-banner--warn" role="alert" style="margin-bottom:12px">'
                       f'<b>{e(state.save_problem)} already exists in {e(folder)}.</b> Replacing it '
                       'overwrites the file, its report and its checklist.<div class="rowbtns">'
                       + button('/pick-save', 'Choose different name…', primary=True, focus=True)
                       + button('/save', 'Replace files', force='1', ident='replace') + '</div></div>')
        out.append(f'<div class="lat-card"><dl class="kv"><dt>Save as</dt><dd><b>{e(name)}</b></dd>'
                   f'<dt>In folder</dt><dd>{_folder_line(state)} &nbsp; '
                   + (button('/pick-save', 'Change name or folder…', ident='pick-save') if state.dialog else '')
                   + f'</dd><dt>Contents</dt><dd>{e(_tasks.inside_line(graph, state.selection))}</dd>'
                     '<dt>Also saved</dt><dd>Report and checklist.</dd></dl></div>')
    out.append('</div>')
    back = button('/go', '← Back to review', to='review')
    if state.save_state == 'saved':
        foot = back + '<span class="say"></span>' + button('/go', 'Next: import on target →',
                                                           primary=True, large=True, to='target', ident='next')
    else:
        foot = back + '<span class="say"></span>' + button(
            '/save', 'Save bundle', primary=True, large=True, ident='save',
            off=state.save_state in ('error', 'exists'))
    return ''.join(out), foot


# ---------------------------------------------------------------------------
# 6. Import on the target

def _steps_html(steps) -> str:
    """A task's steps; a step that carries a list shows every name under it."""
    out = []
    for step in steps:
        items = getattr(step, 'items', None)
        names = ('<ul class="names" style="max-height:220px;overflow:auto;margin:4px 0">'
                 + ''.join(f'<li>{e(item)}</li>' for item in items) + '</ul>') if items else ''
        out.append(f'<li>{e(step)}{names}</li>')
    return ''.join(out)


def target_screen(state) -> Tuple[str, str]:
    tasks = state.tasks()
    done = sum(1 for task in tasks if state.ticks.get(task.id))
    everything = done == len(tasks)
    folder = _folder(state.save_folder)
    stem = Path(state.save_name).stem
    if state.finished:
        left = len(tasks) - done
        main = ('<div class="center"><div class="lat-card status" style="margin-bottom:12px">'
                + ('<span class="ico ok">✓</span>' if everything else '<span class="ico info">…</span>')
                + '<div><div class="big">'
                + ('All tasks done' if everything else f'Open tasks: {left}')
                + '</div><div class="muted sm">'
                + ('All checklist tasks are marked done. Completion is recorded from '
                   'these marks.' if everything else
                   f'{cap(sp(left, "checklist task"))} {"remains" if left == 1 else "remain"} open. '
                   f'{"It is" if left == 1 else "They are"} in the saved checklist file.')
                + '</div></div></div><div class="lat-card"><h3>Saved files</h3><p>Bundle, report and '
                  f'checklist are in {e(folder)}. The export is unchanged.'
                  '</p><div class="rowbtns">'
                + button('/again', 'New bundle from this export')
                + button('/go', 'Open another export', to='open')
                + button('/finish', 'Back to checklist', on='0') + '</div></div></div>')
        return main, ''
    if not any(task.id == state.task for task in tasks):
        state.task = next((t for t in tasks if not state.ticks.get(t.id)), tasks[0]).id
    current = next(t for t in tasks if t.id == state.task)
    at = tasks.index(current)
    rows = []
    for number, task in enumerate(tasks):
        ticked = bool(state.ticks.get(task.id))
        rows.append(f'<div class="tk{" on" if task.id == state.task else ""}{" done" if ticked else ""}">'
                    f'<label class="c"><input type="checkbox" data-act="/tick" data-id="{e(task.id)}" '
                    f'id="tick-{anchor(task.id)}"{" checked" if ticked else ""} '
                    f'aria-label="Mark done: {e(task.title)}"></label><button type="button" data-act="/task" '
                    f'data-id="{e(task.id)}" id="task-{anchor(task.id)}">{number + 1}. {e(task.title)}'
                    '</button></div>')
    left = f'<div class="lat-card panel"><div class="body" data-scroll="tasks">{"".join(rows)}</div></div>'
    if state.ticks.get(current.id):
        answer = ('<span class="lat-badge lat-badge--ok">✓ Done</span>'
                  + button('/tick', 'Mark not done', id=current.id, on='0'))
    else:
        answer = button('/tick', 'Mark done', primary=True, id=current.id, on='1', ident='done')
    right = ('<div class="lat-card panel"><div class="body" data-scroll="task-' + anchor(current.id)
             + f'"><div class="detail"><div class="muted sm">Task {at + 1} of {len(tasks)}</div>'
             f'<h3 style="font-size:17px;margin:2px 0 8px">{e(current.title)}</h3><p>{e(current.why)}</p>'
             '<h3 style="margin-top:12px">Steps</h3><ol class="dosteps">'
             + _steps_html(current.steps)
             # The answer sits under the scrolling part, not in it, so it is on
             # screen however long the steps are and however small the window.
             + f'</ol></div></div><div class="answer"><div class="rowbtns" style="margin:0">{answer}</div>'
               '</div></div>')
    lead = ('All tasks done.' if everything else
            'Import done. Complete the remaining tasks in order.' if state.ticks.get('import') else
            'Complete the tasks in order on the target VCF Operations.')
    main = ('<div>' + _note(state, style='margin-bottom:8px')
            + f'<h2>Import on target</h2><p class="muted" style="margin:0">{lead} Saved as '
              f'{e(stem)}-checklist.txt.</p></div><div class="split wide-right">{left}{right}</div>')
    foot = (button('/go', '← Back', to='save') + f'<span class="say"><b>Done: {done} of {len(tasks)}.</b> '
            + ('' if everything else 'The saved checklist has the remaining tasks.') + '</span>'
            + button('/finish', 'Finish' if everything else 'Close checklist', primary=everything, large=True,
                     on='1', ident='finish'))
    return main, foot


# ---------------------------------------------------------------------------
# Help and settings

def help_screen(state) -> Tuple[str, str]:
    destination, destination_from = state.log_settings()[:2]
    log_on = bool(destination)
    fixed = destination_from in ('command line',) or destination_from.startswith('environment')
    log = ['<div class="field" style="margin:0"><label class="radio"><input type="checkbox" '
           'data-act="/log" id="log-on" style="width:20px;height:20px"'
           + (' checked' if log_on else '') + (' disabled' if fixed else '')
           + '><b>Write log file</b></label>']
    if log_on:
        where = Path(destination)
        log.append(f'<div class="sm" style="margin-top:4px">Log file: <b>{e(_folder(where.parent))} / '
                   f'{e(where.name)}</b>'
                   + (' <span class="muted">(set at startup, cannot be changed here)</span>'
                      if fixed else '') + '</div>')
    log.append('<div class="lat-hint" style="margin-top:4px">A log file contains real names. Send the '
               'support report instead.</div></div>')
    support = ['<div class="lat-card"><h3>Support</h3><p>Attach a support report to problem reports.</p>',
               _note(state, style='margin-bottom:10px')]
    if state.report_saved:
        saved = Path(state.report_saved)
        support.append('<div class="lat-banner lat-banner--ok" role="status" style="margin-bottom:10px">'
                       f'<b>Saved {e(saved.name)} in {e(_folder(saved.parent))}.</b>'
                       '<div class="rowbtns" style="margin-top:6px">'
                       + (button('/show-in-folder', 'Show in folder', which='report')
                          if state.show_in_folder else '')
                       + button('/support-report', 'Save another report', ident='support-report') + '</div></div>')
    else:
        support.append('<div class="rowbtns" style="margin:0 0 10px">'
                       + button('/support-report', 'Save support report', primary=True,
                                ident='support-report') + '</div>')
    support.append('<p class="muted sm">Lists the actions of the app and their duration. Names, file '
                   'locations and IDs are replaced by placeholders such as "dashboard 3". Passwords are '
                   'not recorded.</p><div class="rowbtns">'
                   + button('/report-problem', 'Report problem on GitHub', ident='report-problem')
                   + '</div><p class="muted sm" style="margin:6px 0 12px">Opens the issue page of the '
                     'project on GitHub in a browser. A GitHub account is required.</p>' + ''.join(log) + '</div>')
    version = e(__version__)
    if state.update_tag:
        latest = (f'Update available: version {e(state.update_tag.lstrip("v"))}. '
                  + button('/get-update', 'Get update', ident='get-update'))
    elif state.update_checked and state.update_known:
        latest = 'Latest version installed.'
    else:
        latest = ''
    settings = ('<div class="lat-card"><h3>Settings</h3><div class="field" style="margin-bottom:6px">'
                '<span class="lat-label">Appearance</span><div style="display:flex">'
                + ''.join(f'<label class="radio"><input type="radio" name="theme" id="theme-{name}" '
                          f'data-act="/theme" data-choice="{name}"{" checked" if state.theme == name else ""}>'
                          f'{name.capitalize()}</label>' for name in ('light', 'dark'))
                + f'</div></div><p class="muted sm" style="margin:10px 0 0">Version {version}. '
                  f'{latest}</p></div>')
    how = ('<div class="lat-card"><h3>Workflow</h3><ol class="how" style="font-size:13.5px;'
           'color:var(--ink)"><li><b>Open export</b> from the source.</li><li><b>Select content</b>. '
           'Dependencies are added automatically.</li><li><b>Dashboard owner</b>: select the owner of the '
           'dashboards.</li><li><b>Review</b> decisions and warnings.</li><li><b>Save</b> a bundle with the '
           'selected content.</li><li><b>Import on target</b>: import the bundle and complete the '
           'checklist.</li></ol>'
           '<p class="muted sm" style="margin:8px 0 10px">The app does not change the source or the '
           'target. It reads an export and writes a bundle.</p><h3>Glossary</h3>'
           '<div class="rowbtns" style="margin-top:0">' + button('/gloss', 'Open glossary', ident='gloss')
           + '</div></div>')
    main = (f'<div class="helpgrid"><div class="hcol">{"".join(support)}</div><div class="hcol">{settings}'
            f'</div><div class="hcol">{how}</div></div>')
    return main, ''


# ---------------------------------------------------------------------------
# Overlays

def glossary_overlay() -> str:
    return ('<div class="pv-over" role="dialog" aria-label="Glossary"><div class="lat-header">'
            '<h1>Glossary</h1><span class="grow"></span>'
            + button('/gloss', 'Close', primary=True, ident='close-gloss', focus=True)
            + '</div><div class="pvbody"><dl class="gloss two">'
            + ''.join(f'<dt>{e(word)}</dt><dd>{e(meaning)}</dd>' for word, meaning in GLOSSARY)
            + '</dl></div></div>')


def preview_overlay(state) -> str:
    node = state.graph.nodes.get(state.preview_key)
    if node is None:
        return ''
    if node.hollow:
        picture = ('<div class="lat-banner lat-banner--warn">No preview. The dashboard never finished '
                   'loading on the source, and its widgets are empty.</div>')
    else:
        try:
            picture = _preview.fragment(state.graph, node, plain=True)
        except _preview.PreviewError:
            picture = ('<div class="lat-banner lat-banner--warn">No preview. The export lacks the layout '
                       'information.</div>')
    return ('<div class="pv-over" role="dialog" aria-label="Preview"><div class="lat-header">'
            f'<h1>{_label(state, node.key)}</h1><span class="lat-badge lat-badge--accent">Real layout, '
            'sample values</span><span class="grow"></span>'
            + button('/close-preview', 'Close preview', primary=True, ident='close-preview', focus=True)
            + '</div><div class="pvbody" data-scroll="preview"><p class="muted sm">Widget titles, columns '
              'and layout come from the export. Names and values are samples, because the app has no live '
              f'data.</p>{picture}</div></div>')


def _blocks_html(blocks) -> str:
    out = []
    for block in blocks:
        if block.kind == 'title':
            out.append(f'<h2>{e(block.text)}</h2>')
        elif block.kind == 'heading':
            out.append(f'<h3>{e(block.text)}</h3>')
        elif block.kind == 'text':
            out.append(f'<p>{e(block.text)}</p>')
        elif block.kind == 'muted':
            out.append(f'<p class="muted">{e(block.text)}</p>')
        elif block.kind == 'list':
            out.append('<ul>' + ''.join(f'<li>{e(item)}</li>' for item in block.items) + '</ul>')
        elif block.kind == 'steps':
            out.append('<ol>' + ''.join(f'<li>{e(item)}</li>' for item in block.items) + '</ol>')
    return ''.join(out)


def doc_overlay(state) -> str:
    stem = Path(state.save_name).stem
    if state.doc == 'checklist':
        tasks = state.tasks()
        text = (f'<h2>Checklist for the target</h2><p class="muted">Bundle: {e(state.save_name)}</p><ol>'
                + ''.join(f'<li style="margin:10px 0"><b>{e(task.title)}</b><div>{e(task.why)}</div>'
                          '<ol type="a" style="margin-top:4px">'
                          + _steps_html(task.steps) + '</ol></li>'
                          for task in tasks) + '</ol>')
        file = stem + '-checklist.txt'
    else:
        text = (_blocks_html(state.report_blocks())
                + '<p class="muted">The saved file ends with technical details for support.</p>')
        file = stem + '-report.txt'
    return ('<div class="pv-over" role="dialog" aria-label="Saved file"><div class="lat-header">'
            f'<h1>{e(file)}</h1><span class="lat-badge">Saved in {e(_folder(state.save_folder))}</span>'
            '<span class="grow"></span>'
            + button('/close-doc', 'Close', primary=True, ident='close-doc', focus=True)
            + '</div><div class="pvbody" data-scroll="doc"><div class="lat-card center doc" '
              f'style="max-width:820px">{text}</div></div></div>')


def ask_overlay(state) -> str:
    ask = state.ask
    count = len(state.picked)
    if ask['kind'] == 'clear':
        auto = len(state.selection_keys()) - count
        return ('<div class="veil"><div class="dlg" role="alertdialog" aria-modal="true" aria-label="Empty '
                'bundle"><h3>Empty bundle</h3><p>Removes '
                + plural(count, 'selection') + (f' and {plural(auto, "dependency", "dependencies")}' if auto else '')
                + ' from the bundle. The export is not changed.</p><div class="rowbtns">'
                + button('/ask-no', 'Keep selections', primary=True, ident='ask-no', focus=True)
                + button('/ask-yes', f'Remove {plural(count, "selection")}', ident='ask-yes')
                + '</div></div></div>')
    name, same = e(ask['name']), ask.get('same')
    return ('<div class="veil"><div class="dlg" role="alertdialog" aria-modal="true" aria-label="'
            f'{"Reload export" if same else "Switch export"}"><h3>{"Reload" if same else "Switch to"} {name}</h3><p>'
            + ('This export is already open. Reloading picks up changes to the file.'
               if same else f'The export was read successfully. Switching closes {e(state.source_name)}.')
            + f' Selections that exist in the export are selected again. Current selections: {count}.'
              '</p><div class="rowbtns">'
            + button('/ask-no', 'Keep current export' if same else f'Keep {state.source_name}',
                     primary=True, ident='ask-no', focus=True)
            + button('/ask-yes', 'Reload' if same else 'Switch export', ident='ask-yes') + '</div></div></div>')


VIEWS = {
    'open': open_screen,
    'connect': connect_screen,
    'choose': choose_screen,
    'owner': owner_screen,
    'review': review_screen,
    'save': save_screen,
    'target': target_screen,
    'help': help_screen,
}

from .targetui import screen as check_screen
VIEWS["check"] = check_screen
