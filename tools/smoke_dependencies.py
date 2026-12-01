"""Walk the approved dependency and target-check states in the real Qt window.

systemd-run --user --scope -p MemoryMax=4G -- xvfb-run -a python \
    tools/smoke_dependencies.py PROOF_DIRECTORY 1280x860 [dependencies|target|large-target]

Invented exports and a local HTTPS API only. Each short foreground walk exits
its own window and service; no detached browser or persistent credentials.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import zipfile

import demo_export as demo
import large_export
from smoke_native import wait_for
from smoke_ux import MainThread, CONTRAST, OVERFLOW
from vcfcf_migrator import desktop, releases, target, tasks
from vcfcf_migrator.ui import PageState
from vcfcf_migrator.uipage import anchor
import webview
from PySide6.QtWidgets import QApplication


def wide_export():
    """More than 3,000 records, a 40-view dashboard, shared and missing metrics."""
    data = large_export.build(800, 480, 300)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = {n: archive.read(n) for n in archive.namelist()}
    path = 'dashboards/' + demo.ADMIN
    with zipfile.ZipFile(io.BytesIO(members[path])) as archive:
        document = json.loads(archive.read('dashboard/dashboard.json'))
    dashboards = document['dashboards']
    dashboards[0]['name'] = 'Synthetic capacity overview'
    dashboards[0]['widgets'] = [w for d in dashboards[:20] for w in d['widgets']]
    dashboards[1]['name'] = 'Synthetic shared overview'
    dashboards[2]['name'] = 'Synthetic storage overview'
    members[path] = demo._dash_zip(dashboards, document['entries'])
    metrics = json.loads(members['supermetrics.json'])
    metrics[large_export._sm(2)]['formula'] = '${this, metric=Super Metric|@supermetric:"Synthetic baseline"}'
    members['supermetrics.json'] = json.dumps(metrics).encode()
    result = io.BytesIO()
    with zipfile.ZipFile(result, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)
    return result.getvalue()


def stand_in(folder, fail_first=False):
    cert, key = folder / 'standin.pem', folder / 'standin-key.pem'
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2',
                    '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost',
                    '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
    seen = []
    denied = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def answer(self):
            url = urlsplit(self.path)
            path = url.path.removeprefix('/suite-api/api')
            query = parse_qs(url.query)
            body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
            seen.append((self.command, path, query))
            code = 200
            if path == '/auth/token/acquire':
                if json.loads(body)['password'] == 'synthetic-password':
                    response = {'token': 'synthetic-token'}
                else:
                    code, response = 401, {}
            elif path == '/auth/token/release':
                response = {}
            elif path == '/versions/current':
                response = {'version': '9.0'}
            elif path == '/auth/sources':
                response = {'sources': [{'name': 'Local'}]}
            elif path == '/auth/users':
                name = query.get('username', [''])[0]
                response = {'users': [] if name == 'dana.reyes' else [{'username': name, 'enabled': True}]}
            elif path == '/adapterkinds':
                name = query.get('adapterKindKey', [''])[0]
                response = {'adapter-kind': [{'key': name, 'name': name}] if name == 'VMWARE' else []}
            elif path == '/supermetrics':
                name = query.get('name', [''])[0]
                if fail_first and not denied:
                    denied.append(name)
                if 'Growth per Day' in name or name in denied:
                    code, response = 403, {}
                else:
                    response = {'superMetrics': [{'id': 'synthetic-id', 'name': name}]}
            elif path == '/symptomdefinitions':
                response = {'symptomDefinitions': []}
            else:
                code, response = 404, {}
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())
        do_GET = do_POST = answer

    server = ThreadingHTTPServer(('localhost', 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, 'https://localhost:' + str(server.server_port), seen


def main():
    folder = Path(sys.argv[1]).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    width, height = map(int, (sys.argv[2] if len(sys.argv) > 2 else '1280x860').split('x'))
    mode = sys.argv[3] if len(sys.argv) > 3 else 'dependencies'
    os.environ['VCFCF_MIGRATOR_CONFIG_DIR'] = str(folder / 'settings')
    app = QApplication.instance() or QApplication([])
    main_thread = MainThread()
    demo_path, large_path = folder / 'demo.zip', folder / 'large.zip'
    demo_path.write_bytes(demo.build_export())
    large_path.write_bytes(wide_export())
    server, address, requests = stand_in(folder, mode == 'large-target')
    state = PageState(str(large_path if mode == 'large-target' else demo_path))
    state.save_folder = folder
    releases.release_status = lambda version: (None, True)
    errors, timings = [], []
    original_start = webview.start

    def exercise():
        window = webview.windows[0]
        js = window.evaluate_js

        def ready():
            return js("Boolean(window.migrator) && !document.body.hasAttribute('aria-busy') && document.body.dataset.busy !== '1'")

        def settle():
            time.sleep(.1)
            wait_for(ready, 25)

        def click(selector):
            start = time.monotonic()
            value = js('(function(){var e=document.querySelector(%s);if(!e)return "missing";'
                       'if(e.disabled)return "disabled";e.click();return "ok";})()' % json.dumps(selector))
            assert value == 'ok', (selector, value)
            settle()
            timings.append((selector, round(time.monotonic() - start, 3)))

        def act(path, **form):
            js('window.migrator.act(%s,%s);' % (json.dumps(path), json.dumps(form)))
            settle()

        def fill(selector, value):
            js('(function(){var e=document.querySelector(%s);e.value=%s;'
               'e.dispatchEvent(new Event("input",{bubbles:true}));})()' % (json.dumps(selector), json.dumps(value)))

        def select(name):
            act('/find', q=name)
            act('/redraw')
            click('#list input[type="checkbox"]')

        def shot(name):
            time.sleep(.2)
            assert not js(OVERFLOW), (name, js(OVERFLOW))
            assert not js(CONTRAST), (name, js(CONTRAST))
            done = threading.Event()
            def save():
                from webview.platforms.qt import BrowserView
                BrowserView.instances[window.uid].grab().save(str(folder / (name + '.png')))
                done.set()
            main_thread.execute.emit(save)
            wait_for(done.is_set)
            print('proof:', name, flush=True)

        def review():
            act('/go', to='review')
            click('button[data-tab="dependencies"]')
            assert js('document.querySelectorAll(".dep-column").length') == 3
            assert js('document.querySelectorAll(".dep-lines path").length') > 0

        def login():
            fill('#t-address', address)
            fill('#t-username', 'synthetic-user')
            fill('#t-password', 'synthetic-password')

        try:
            wait_for(ready)
            if mode == 'dependencies':
                select('Datastore Health')
                review()
                shot('c1-1')
                click('.dep-box[data-focus*="supermetric"][data-focus*="missing"]')
                assert js('document.querySelectorAll(".dep-box.traced").length') >= 3
                assert js('new Set(Array.from(document.querySelectorAll("[data-node]")).map(function(n){return n.dataset.node;})).size'
                          ' === document.querySelectorAll("[data-node]").length')
                assert js('document.querySelectorAll("[id^=dep-]").length === new Set(Array.from(document.querySelectorAll("[id^=dep-]")).map(function(n){return n.id;})).size')
                shot('c1-2')
                click('.dep-detail button[data-clear]')
                assert js('document.querySelector(".dep-detail") === null')
                assert js('document.querySelectorAll(".dep-box.traced").length') == 0
                click('.dep-box[data-focus*="supermetric"][data-focus*="missing"]')
                js('document.querySelector(".dep-detail").scrollIntoView({block:"end"})')
                shot('c1-2-actions')
                click('.dep-detail button[data-act="/keep-in"]')
                assert not any(i.hard for i in state.open_issues())
                shot('c1-2-kept')
                act('/open', zip=str(large_path))
                click('button[data-act="/ask-yes"]')
                act('/clear')
                click('button[data-act="/ask-yes"]')
                assert len(state.graph.nodes) > 3000
                select('Synthetic capacity overview')
                review()
                assert js('document.querySelectorAll(".dep-pile").length') >= 2
                assert js('document.querySelectorAll(".dep-box").length') < 12
                assert js('document.querySelector(".dep-box.missing").innerText.includes("Synthetic baseline")')
                click('.dep-pile button[data-pile*="supermetric"]')
                assert js('document.querySelector(".dep-pile-list").scrollHeight > document.querySelector(".dep-pile-list").clientHeight')
                shot('c1-3')
                click('.dep-pile button[data-pile*="supermetric"]')
                act('/dependency', query='Synthetic baseline')
                assert js('document.querySelectorAll(".dep-box").length') <= 4
                act('/dependency', query='', attention='1')
                assert js('document.querySelectorAll(".dep-pile").length') == 0
                act('/dependency', attention='0')
                act('/go', to='choose')
                select('Synthetic shared overview')
                select('Synthetic storage overview')
                review()
                assert 'Used by' in js('document.querySelector(".dep-canvas").innerText')
                assert js('(function(){var box=document.querySelector(".dep-box.missing").getBoundingClientRect();'
                          'var pane=document.querySelector(".dep-scroll").getBoundingClientRect();'
                          'return box.top >= pane.top && box.bottom <= pane.bottom;})()')
                shot('c1-4')
                act('/theme', choice='dark')
                shot('c1-dark')
            else:
                if mode == 'large-target':
                    select('Synthetic capacity overview')
                else:
                    for name in ('Datastore Health', 'NOC Wallboard', 'SQL Server Estate'):
                        select(name)
                click('#next')
                assert state.screen == 'check'
                prefix = 'large-' if mode == 'large-target' else ''
                shot(prefix + 'c2-1')
                login()
                click('button[data-test="1"]')
                assert state.target_cert_needed
                assert js('document.querySelector("#t-password").value') == ''
                shot(prefix + 'c2-certificate')
                click('button[data-act="/conn-cert-skip"]')
                login()
                click('button[data-act="/target-check"][data-uses]')
                assert state.target_answers and not state.target_form
                assert not js('document.querySelector("input[type=password]") !== null')
                present = next(a for a in state.target_answers.values()
                               if a.status == 'present' and a.question.category == 'missing')
                act('/target-answer', key=present.question.key)
                assert not any(i.hard for i in state.open_issues())
                shot(prefix + 'c2-2')
                if mode == 'target':
                    absent = next(a for a in state.target_answers.values()
                                  if a.status == 'absent' and a.question.category == 'owner')
                    act('/target-answer', key=absent.question.key)
                    shot('c2-3')
                confirmed = next(a for a in state.target_answers.values()
                                 if a.status == 'present' and a.question.category == 'metric')
                assert 'Enabled state not checked: the API does not report it' in confirmed.reason
                assert any(t.id == 'sm' for t in state.tasks())
                unknown = next(a for a in state.target_answers.values()
                               if a.status == 'unknown' and a.question.category == 'metric')
                act('/target-answer', key=unknown.question.key)
                shot(prefix + 'c2-4')
                act('/theme', choice='dark')
                shot(prefix + 'c2-dark')
                act('/theme', choice='light')
                act('/target-answer', key=present.question.key)
                click('button[data-act="/target-undo"]')
                assert any(i.hard for i in state.open_issues())
                shot(prefix + 'c2-undo')
                previous_answers = dict(state.target_answers)
                previous_undone = set(state.target_undone)
                previous_report = tasks.blocks_text(state.report_blocks())
                click('button[data-act="/target-answer"][data-retry]')
                login()
                fill('#t-password', 'synthetic-wrong-password')
                click('button[data-act="/target-check"][data-uses]')
                assert state.target_error
                assert state.target_answers == previous_answers
                assert state.target_undone == previous_undone
                assert tasks.blocks_text(state.report_blocks()) == previous_report
                assert js('document.querySelector("#t-password").value') == ''
                shot(prefix + 'c2-retry-failed')
                login()
                click('button[data-act="/target-check"][data-uses]')
                assert not any(i.hard for i in state.open_issues())
                review()
                assert js('document.querySelectorAll(".dep-box.present").length') >= 1
                shot(prefix + 'c2-dependencies')
                if mode == 'target':
                    unrelated = next(n for n in state.graph.nodes.values() if n.name == 'SQL Server Estate')
                    assert any(i.unfinished for i in state.open_issues())
                    act('/leave', key=unrelated.key)
                act('/go', to='save')
                click('button[data-act="/save"]')
                assert state.save_state == 'saved'
                report = state.save_files()[1].read_text()
                assert 'Target check' in report and present.question.name in report
                assert 'synthetic-password' not in report and 'synthetic-token' not in report
                assert all(method == 'GET' or path in ('/auth/token/acquire', '/auth/token/release')
                           for method, path, _query in requests)
                assert all(query for method, path, query in requests if method == 'GET'
                           and path not in ('/versions/current', '/auth/sources'))
                shot(prefix + 'c2-saved')
            (folder / (mode + '-timings.json')).write_text(json.dumps(timings, indent=2))
            (folder / (mode + '-requests.json')).write_text(json.dumps(requests, indent=2))
            print('walk passed:', mode, 'records:', len(state.graph.nodes),
                  'slowest action:', max(t for _, t in timings), flush=True)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            errors.append(exc)
            print(js('document.body.innerText')[:5000], flush=True)
        finally:
            window.destroy()

    def start(**kwargs):
        original_start(exercise, **kwargs)
    webview.start = start
    watchdog = threading.Timer(150, lambda: os._exit(2))
    watchdog.daemon = True
    watchdog.start()
    try:
        desktop.run(state, width=width, height=height)
    finally:
        watchdog.cancel()
        server.shutdown()
        state.close_source()
        state.log.close()
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
