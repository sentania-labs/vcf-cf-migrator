"""Optional target-check screen and actions, using ephemeral credentials."""
from __future__ import annotations

from . import source, target, tasks
from .wording import listing, plural, sp


def reset(state):
    state.target_answers = {}
    state.target_undone = set()
    state.target_host = ''
    state.target_when = ''
    state.target_focus = ''
    state.target_form = True
    state.target_error = ''
    state.target_tested = False
    state.target_cert_needed = False


def connect(state, form):
    from .ui import Note
    address = form.get('address', '').strip()
    credentials = {k: form.get(k, '') for k in ('username', 'password', 'auth_source')}
    test = form.get('test') == '1'
    form.clear()
    state.target_error = ''
    try:
        if not address or not credentials['username'] or not credentials['password']:
            raise source.SourceError('Type the target address, user name and password.')
        cert = state.certificate_choice(address)
        client = target.Client(address, ca_file=cert.get('path', ''),
                               ignore_ssl=cert.get('mode') == 'skip', request_timeout=10)
        host = client.base.split('//', 1)[-1].split('/', 1)[0]
        pending = target.questions(state)
    except source.SourceError as exc:
        credentials.clear()
        state.target_error = str(exc)
        return ''
    except Exception:
        credentials.clear()
        state.target_error = 'Cannot connect to the target.'
        return ''

    if not test:
        state.target_answers = {}
        state.target_undone = set()
        state._memo.clear()
        state.changed()

    def work(job):
        client.cancelled = job.cancel.is_set
        try:
            if test:
                client.test_connection(**credentials)
                answers = []
            else:
                answers = client.check(pending=pending, **credentials)
        finally:
            credentials.clear()
        when = state.clock().astimezone().strftime('%Y-%m-%d %H:%M %Z')

        def apply():
            state.target_cert_needed = False
            state.target_tested = True
            if test:
                state.note = Note('ok', 'Target login succeeded. Credentials were discarded.')
                return
            state.target_answers = {a.question.key: a for a in answers}
            state.target_undone = set()
            state.target_host, state.target_when = host, when
            state.target_form = False
            state.target_focus = next(iter(state.target_answers), '')
            state._memo.clear()
            state.changed()
        return apply

    def failed(exc):
        credentials.clear()
        state.target_tested = False
        if isinstance(exc, source.Cancelled):
            return
        if isinstance(exc, source.CertificateProblem):
            state.target_cert_needed = True
            state.conn['cert'] = None
            state.target_error = 'The target certificate is not trusted.'
        else:
            state.target_error = (str(exc) if isinstance(exc, source.SourceError)
                                  else 'The target check failed. No answer was assumed.')
    state._start('target-check', host, work, failed)
    return ''


def undo(state, form):
    key = form.get('key', '')
    if key in state.target_answers:
        state.target_undone.add(key)
        state._memo.clear()
        state.changed()
    return ''


def show(state, form):
    if 'key' in form:
        state.target_focus = form['key']
    if form.get('retry'):
        state.target_form = True
        state.target_error = ''
        state.target_tested = False
    return ''


def affected_picks(state, question):
    from .insight import reach
    return [p for p in state.picked if set(question.sources).intersection(reach(state.graph, p))]


def leave(state, form):
    answer = state.target_answers.get(form.get('key'))
    if answer:
        state.leave_out_many(affected_picks(state, answer.question))
    return ''


def report(state):
    if not state.target_answers:
        return []
    current = {q.key for q in target.questions(state)}
    lines = [a.question.name + ': ' + target.LABELS[a.status] + '. ' + a.reason
             + (' Answer undone; manual verification required.' if key in state.target_undone else '')
             for key, a in state.target_answers.items() if key in current]
    return [tasks.Block('heading', 'Target check'),
            tasks.Block('text', f'{state.target_host}, {state.target_when}. No target content was changed. '
                        'Credentials were discarded. Names were compared; definitions were not compared.'),
            tasks.Block('list', items=lines)]


def screen(state):
    from .ui import e
    from .uipage import button
    from .screens import _note
    following = 'owner' if state.dashboards() else 'review'
    footer = (button('/go', 'Select content', to='choose') + '<span class="say">'
              'Unchecked dependencies remain in Review and on the checklist.</span>'
              + button('/go', 'Skip target check' if state.target_form else
                       ('Select dashboard owner' if following == 'owner' else 'Review bundle'),
                       to=following, large=True))
    if state.job and state.job.kind == 'target-check':
        return ('<div class="center"><h2>Target check</h2><p>Reading selected content on '
                + e(state.job.name) + '.</p><p>No target content is changed.</p></div>',
                button('/cancel-job', 'Cancel target check'))
    pending = target.questions(state)
    if state.target_form:
        form = ['<div class="center scrolls"><h2>Target check</h2><p class="muted">Optional read-only check of '
                'VCF Operations.</p><div class="lat-banner lat-banner--ok">No target content is changed. '
                'Credentials are used once and are never saved.</div>', _note(state),
                '<div class="two" data-form="target-check"><div class="lat-card">']
        if state.target_error:
            form.append('<p class="bad" role="alert">' + e(state.target_error) + '</p>')
        for name, label, typ in (('address', 'Target address', 'text'), ('username', 'User name', 'text'),
                                 ('password', 'Password', 'password'), ('auth_source', 'Authentication source', 'text')):
            placeholder = 'https://operations.example.com' if name == 'address' else ('Local' if name == 'auth_source' else '')
            form.append(f'<div class="field"><label class="lat-label" for="t-{name}">{label}</label>'
                        f'<input id="t-{name}" class="lat-input" name="{name}" type="{typ}" '
                        f'autocomplete="off" placeholder="{placeholder}" data-keep></div>')
        form.append('<p class="lat-hint">A read-only account can check the content it is permitted to read.</p>'
                    + button('/target-check', 'Test target login', test='1'))
        if state.target_tested:
            form.append('<p class="ok">Target login succeeded.</p>')
        cert = state.conn.get('cert')
        if state.target_cert_needed and not cert:
            form.append('<div class="lat-banner lat-banner--warn">Certificate not trusted. Select the '
                        'certificate authority file, or skip verification for this server on a trusted network.'
                        + button('/conn-cert-file', 'Select certificate file…')
                        + button('/conn-cert-skip', 'Skip certificate check') + '</div>')
        elif cert:
            form.append('<p>Certificate option: ' + e(cert['mode']) + ' for ' + e(cert['address']) + '.</p>'
                        + button('/conn-cert-undo', 'Undo certificate option'))
        form.append('</div><div class="lat-card target-questions"><h3>Selected checks</h3>')
        for category, label in target.CATEGORIES.items():
            rows = [q for q in pending if q.category == category]
            form.append(f'<h3>{label} ({len(rows)})</h3><ul>'
                        + ''.join('<li>' + e(q.name) + '</li>' for q in rows) + '</ul>')
        form.append('<p>Exact name matches only. Unsupported checks remain unconfirmed.</p></div></div></div>')
        footer += button('/target-check', f'Check {plural(len(pending), "target reference")}', primary=True,
                         uses='target-check', large=True)
        return ''.join(form), footer
    rows = []
    current = {q.key: q for q in pending}
    answers = [a for key, a in state.target_answers.items() if key in current]
    selected = next((a for a in answers if a.question.key == state.target_focus), next(iter(answers), None))
    symbols = {'present': '✓', 'absent': '!', 'disabled': 'i', 'unknown': '?'}
    for category, label in target.CATEGORIES.items():
        subset = [a for a in answers if a.question.category == category]
        if not subset:
            continue
        rows.append(f'<h3>{label} ({len(subset)})</h3>')
        for answer in subset:
            q = answer.question
            rows.append('<button class="target-answer ' + answer.status + ' ' + ('on' if answer is selected else '')
                        + '" data-act="/target-answer" data-key="' + e(q.key) + '"><b>'
                        + symbols[answer.status] + ' ' + e(q.name) + '</b><span>'
                        + target.LABELS[answer.status] + (' · Answer undone' if q.key in state.target_undone else '')
                        + '</span></button>')
    detail = '<h3>Target answers</h3><p>No checks apply to the current selection.</p>'
    if selected:
        q = selected.question
        names = [state.label(k) for k in q.sources if k in state.selection_keys()]
        detail = '<h2>' + e(q.name) + '</h2><p><b>' + target.LABELS[selected.status] + '</b></p><p>' + e(selected.reason) + '</p>'
        detail += '<p>Required by: ' + e(listing(names)) + '.</p>'
        if q.key in state.target_undone:
            detail += '<p>Answer undone. Manual verification remains required.</p>'
        elif selected.status == 'present':
            detail += '<div class="lat-banner lat-banner--ok">The target answer is recorded in the report. '
            detail += ('This dependency no longer requires a Review decision.' if q.category == 'missing'
                       else 'The presence check is complete.') + '</div>'
            detail += button('/target-undo', 'Undo target answer', key=q.key)
        elif selected.status in ('absent', 'disabled'):
            if q.category == 'owner':
                detail += '<p>Dashboards imported under this user can be skipped. The owner option applies to all selected dashboards.</p>'
                detail += button('/owner', f'Assign {sp(len(state.dashboards()), "dashboard")} to admin', mode='admin')
            else:
                detail += '<p>Dependent content can fail after import. The named verification task remains on the checklist.</p>'
            picks = affected_picks(state, q)
            from .selection import close
            remaining = close(state.graph, [p for p in state.picked if p not in picks])
            removed = len(state.selection.keys) - len(remaining.keys)
            detail += button('/target-leave', f'Remove {sp(len(picks), "selection")} and '
                             f'{sp(removed - len(picks), "dependency", "dependencies")}', key=q.key)
            if q.category == 'owner':
                detail += button('/owner', f'Keep {plural(len(state.dashboards()), "dashboard owner")}', mode='source')
            detail += button('/go', 'Review dependencies', to='review')
        else:
            detail += '<p>Unconfirmed checks remain on the checklist.</p>'
            detail += button('/target-answer', 'Check target again', retry='1')
    summary = ' · '.join(f'{target.LABELS[status]}: {sum(a.status == status for a in answers)}' for status in target.LABELS)
    main = ('<div class="lat-card"><h2>Target answers</h2><p>' + e(state.target_host + ', ' + state.target_when)
            + '. No target content was changed. Credentials were discarded.</p><p>' + summary + '</p>'
            + button('/target-answer', 'Check target again', retry='1') + '</div>' + _note(state)
            + '<div class="split wide-right target-results"><div class="lat-card panel"><div class="body">' + ''.join(rows)
            + '</div></div><div class="lat-card panel"><div class="body">' + detail + '</div></div></div>')
    return main, footer
