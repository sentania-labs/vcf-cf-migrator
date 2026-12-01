"""Three-column dependency projection, with bounded piles and real graph routes."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
import hashlib
import json

from . import insight, target
from .wording import kind_one, kind_many, plural


@dataclass
class Box:
    key: str
    name: str
    kind: str
    column: int
    why: str
    state: str = 'included'
    route: list = field(default_factory=list)
    shared: int = 0
    attention: bool = False
    gap: object = None


@dataclass
class Picture:
    boxes: dict
    edges: list
    roots: list


def project(state):
    graph = state.graph
    roots = ([state.dep_root] if state.dep_root in state.picked else list(state.picked))
    cache_key = (tuple(roots), tuple(sorted(state.target_undone)))
    cached = state._memo.get('picture')
    if (cached and cached[0] == cache_key and cached[1] is state.selection
            and cached[2] is state.target_answers and cached[3] is graph):
        return cached[4]
    came = dict.fromkeys(roots)
    queue = deque(roots)
    while queue:
        parent = queue.popleft()
        for key in graph.edges.get(parent, ()):
            if key in graph.nodes and key not in came:
                came[key] = parent
                queue.append(key)
    usage = defaultdict(set)
    if len(roots) > 1:
        for root in roots:
            for key in insight.reach(graph, root):
                usage[key].add(root)
    boxes, edges = {}, []
    for key, parent in came.items():
        node = graph.nodes[key]
        route, at = [key], parent
        while at is not None:
            route.append(at)
            at = came[at]
        route.reverse()
        col = 0 if node.kind == 'dashboard' or key in roots else (2 if node.kind == 'supermetric' else 1)
        why = 'Selected' if key in roots else ('Linked dashboard' if node.kind == 'dashboard'
                                              else 'Added automatically')
        if parent:
            ref = next((r for r in graph.nodes[parent].refs
                        if r.kind == node.kind and r.ident in (node.ident, node.name)), None)
            widget = insight._widget(ref.via) if ref else ''
            why = ('Widget ' + widget) if widget else 'Required by ' + state.label(parent)
        attention = node.hollow or node.stock_or_derived
        boxes[key] = Box(key, state.label(key), node.kind, col, why,
                         'selected' if key in roots else 'included', route, len(usage[key]), attention)
    gap_usage = defaultdict(set)
    for key in came:
        edges.extend((key, dest) for dest in graph.edges.get(key, ()) if dest in came)
        for gap in graph.missing_for(key):
            if gap.kind == 'policy':
                continue
            ident = target.gap_key(gap)
            present = state.target_present(ident)
            attention = not present
            if ident not in boxes:
                status = 'present' if present else ('gone' if gap.classification == 'source_gone' else 'missing')
                boxes[ident] = Box(ident, insight.missing_thing(gap)[1], gap.kind,
                                   min(2, boxes[key].column + 1), 'Required by ' + state.label(key),
                                   status, boxes[key].route + [ident], attention=attention, gap=gap)
            gap_usage[ident].update(usage[key])
            boxes[ident].shared = len(gap_usage[ident])
            edges.append((key, ident))
            if attention:
                for ancestor in boxes[key].route:
                    boxes[ancestor].attention = True
    picture = Picture(boxes, edges, roots)
    state._memo['picture'] = (cache_key, state.selection, state.target_answers, graph, picture)
    return picture


def _node_id(key):
    return 'dep-' + hashlib.blake2s(key.encode('utf-8'), digest_size=8).hexdigest()


def render(state):
    from .ui import e
    from .uipage import button
    from .screens import _issue_detail
    picture = project(state)
    boxes = picture.boxes
    query = state.dep_query.casefold()
    matching = {k for k, b in boxes.items() if (not query or query in b.name.casefold())
                and (not state.dep_attention or b.attention)}
    shown = set(matching)
    for key in matching:
        shown.update(boxes[key].route)
    selected = boxes.get(state.dep_focus)
    if selected:
        shown.update(selected.route)
    groups = defaultdict(list)
    for key, box in boxes.items():
        if key in shown:
            groups[(box.column, box.kind)].append(box)
    visible, piles, representative = {}, {}, {}
    for (column, kind), group in groups.items():
        important = [b for b in group if b.attention or b.gap is not None or b.shared > 1 or (selected and b.key in selected.route)]
        important_keys = {b.key for b in important}
        ordinary = [b for b in group if b.key not in important_keys]
        fold = len([b for b in boxes.values() if b.column == column and b.key in shown]) > 12
        important.sort(key=lambda b: not b.attention)
        keep = important + ([] if fold else ordinary)
        for box in keep:
            visible[box.key] = box
            representative[box.key] = box.key
        if fold and ordinary:
            key = f'pile-{column}-{kind}'
            piles[key] = ordinary
            visible[key] = Box(key, plural(len(ordinary), kind_one(kind).lower(), kind_many(kind).lower()),
                               kind, column, 'Included dependencies')
            for box in ordinary:
                representative[box.key] = key
    line_counts = defaultdict(int)
    for start, end in picture.edges:
        a, b = representative.get(start), representative.get(end)
        if a and b and a != b:
            line_counts[(a, b)] += 1
    sidebar = button('/dependency', f'Show {plural(len(state.picked), "selection")}', root='')
    sidebar += ''.join(button('/dependency', state.label(key)
                              + (' · Missing dependencies' if any(
                                  not state.target_present(target.gap_key(g))
                                  for k in insight.reach(state.graph, key)
                                  for g in insight.hard_gaps(state.graph, k)) else ''), root=key)
                       for key in state.picked)
    missing = sum(b.state in ('missing', 'gone') for b in boxes.values())
    controls = ('<div class="dep-toolbar" data-form="dependency"><b>'
                f'Dependencies: {max(0, len(boxes) - len(picture.roots))}. Missing: {missing}.</b>'
                '<span class="grow"></span>' + button('/dependency', 'Show all dependencies', attention='0')
                + button('/dependency', 'Show unresolved dependencies', attention='1')
                + f'<input class="lat-input" name="query" aria-label="Find dependencies" '
                  f'placeholder="Find dependencies" value="{e(state.dep_query)}">'
                + button('/dependency', 'Find dependencies') + '</div>')

    def node(box):
        route = [_node_id(representative.get(key, key)) for key in box.route]
        shared = f' · Used by {box.shared} selections' if box.shared > 1 else ''
        state_text = {'missing': 'Not in export', 'gone': 'Deleted on source',
                      'present': 'Present on target', 'selected': '', 'included': ''}[box.state]
        return (f'<button class="dep-box {box.state}" data-act="/dependency" data-focus="{e(box.key)}" '
                f'id="{_node_id(box.key)}" data-node="{_node_id(box.key)}" '
                f'data-route="{e(json.dumps(route))}" title="{e(box.name)}">'
                f'<b>{e(box.name)}</b><span>{e(kind_one(box.kind))} · {e(box.why + shared)}</span>'
                + (f'<span>{state_text}</span>' if state_text else '') + '</button>')

    columns = []
    for col, title in enumerate(('Selected content', 'Dependencies', 'Further dependencies')):
        content = []
        for kind in dict.fromkeys(b.kind for b in visible.values() if b.column == col):
            content.append(f'<h3>{e(kind_many(kind))}</h3>')
            for key, box in visible.items():
                if box.column != col or box.kind != kind:
                    continue
                if key in piles:
                    opened = key in state.dep_piles
                    content.append(f'<div class="dep-pile" data-node="{_node_id(key)}"><b>{e(box.name)}</b>'
                                   + button('/dependency', ('Collapse ' if opened else 'Expand ') + box.name, pile=key))
                    if opened:
                        content.append('<div class="dep-pile-list" data-scroll="' + key + '">'
                                       + ''.join(node(b) for b in piles[key]) + '</div>')
                    content.append('</div>')
                else:
                    if box.kind == 'dashboard' and box.key not in picture.roots:
                        content.append('<div class="dep-linked"><span class="lat-hint">Linked dashboard</span>' + node(box) + '</div>')
                    else:
                        content.append(node(box))
        columns.append('<section class="dep-column"><h3>' + title + '</h3>' + ''.join(content) + '</section>')
    lines = [{'a': _node_id(a), 'b': _node_id(b), 'n': n,
              'bad': boxes.get(b) is not None and boxes[b].state in ('missing', 'gone')}
             for (a, b), n in line_counts.items()]
    detail = ''
    if selected:
        route = ' → '.join(boxes[k].name for k in selected.route)
        detail = '<div class="lat-card dep-detail"><h3>' + e(selected.name) + '</h3><p>' + e(route) + '</p>'
        if selected.gap:
            issue = next((i for i in state.issues() if any(g == selected.gap for _, g in i.hard)), None)
            if issue:
                detail += _issue_detail(state, issue, state.tasks())
            elif state.target_present(selected.key):
                detail += '<p>Present on target. The target check is recorded in the report.</p>'
                detail += button('/target-undo', 'Undo target answer', key=selected.key)
        else:
            detail += '<p>' + e(selected.why) + '</p>'
        detail += button('/dependency', 'Close dependency details', clear='1') + '</div>'
    legend = ('<div class="dep-legend"><span>Selected</span><span>Added automatically</span>'
              '<span class="bad">Not in export</span><span>Deleted on source</span>'
              + ('<span class="ok">Present on target</span>' if state.target_answers else '') + '</div>')
    focus_id = _node_id(state.dep_focus) if selected else ''
    return ('<div class="dep-layout"><aside class="lat-card dep-sidebar"><h3>Selections</h3>' + sidebar
            + '</aside><div class="lat-card dep-main">' + controls
            + '<div class="dep-scroll" data-scroll="dependency"><div class="dep-canvas" '
              f'data-focus="{focus_id}" data-edges="{e(json.dumps(lines))}"><svg class="dep-lines" aria-hidden="true"></svg>'
            + ''.join(columns) + '</div>' + detail + '</div>' + legend + '</div></div>')
