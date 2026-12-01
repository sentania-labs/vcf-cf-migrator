"""What to do on the target after a bundle is saved, as one list of tasks.

The same list is the last screen of the app, the saved checklist file and the
"to do" section of the saved report, so the three cannot disagree. Each task
is a title, why it matters, and numbered steps.

Everything here is worked out from the export alone. The app never sees the
target, so a task says what to check there rather than claiming to know.

The menu names are the ones VCF Operations 9 uses. They were written from the
product's page names and were not checked against a running system.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from vcfcf_migrator import insight as _insight
from vcfcf_migrator.graph import KIND_ORDER, Graph, Node, object_label
from vcfcf_migrator.wording import cap, kind_counts, kind_many, listing, plural, sp


class Step(str):
    """A step that is followed by a list the person works through, one name per
    line. It is a string everywhere a step is read; the screen draws the list
    under it and the saved checklist writes one name per line. Every name is
    carried: a step never ends in "and N more"."""

    items: List[str]

    def __new__(cls, text: str, items: Sequence[str] = ()):
        step = super().__new__(cls, text)
        step.items = list(items)
        return step


@dataclass
class Task:
    id: str
    title: str
    why: str
    steps: List[str] = field(default_factory=list)
    # A one-line version for the "good to know" list before saving. Empty when
    # the task has nothing to warn about ahead of time.
    know: str = ''


# The systems a dashboard's data comes from, in words. Keyed by the adapter
# kind the export records. Anything not listed is named as the export names it.
SYSTEMS = {
    'VMWARE': 'VMware vCenter',
    'VirtualAndPhysicalSANAdapter': 'VMware vSAN',
    'NSXTAdapter': 'VMware NSX',
}
# Not systems to connect: a group container, and VCF Operations itself.
_NOT_SYSTEMS = {'', 'Container', 'vCenter Operations Adapter'}


def _owned_dashboards(graph: Graph, selection) -> List[Node]:
    return [graph.nodes[k] for k in selection.keys
            if graph.nodes[k].kind == 'dashboard' and graph.nodes[k].owner]


def owner_names(graph: Graph, dashboards: Sequence[Node]) -> List[str]:
    return list(dict.fromkeys(graph.owner_names.get(n.owner, 'Unknown owner') for n in dashboards))


def directory_groups(graph: Graph, node: Node) -> List[str]:
    """The company-directory groups a dashboard is shared with on the source."""
    return [name or 'a directory group'
            for name, directory in graph.dashboard_shares.get((node.owner, node.ident), []) if directory]


def local_groups(graph: Graph, node: Node) -> List[str]:
    return [name or 'a local group'
            for name, directory in graph.dashboard_shares.get((node.owner, node.ident), []) if not directory]


def systems(graph: Graph, dashboards: Sequence[Node]) -> List[str]:
    """What the chosen dashboards read from, in plain words, without repeats."""
    out: List[str] = []
    for node in dashboards:
        for row in graph.dashboard_bindings.get(node.key, []):
            entry = row.get('entry')
            if not isinstance(entry, dict):
                continue
            adapter = str(entry.get('adapterKindKey') or entry.get('adapterKind') or '')
            if row.get('family') == 'adapterKind' and not adapter:
                adapter = str(entry.get('name') or '')
            if adapter in _NOT_SYSTEMS:
                continue
            # No plain name is known for it, so it is named the way the
            # target's Integrations page lists its adapter.
            text = SYSTEMS.get(adapter, f'the system that the adapter "{adapter}" reads from')
            if text not in out:
                out.append(text)
    return out


def _single_objects(graph: Graph, dashboards: Sequence[Node]) -> List[str]:
    """Widgets tied to one named object, which the target may not have."""
    groups = {n.name for n in graph.nodes.values() if n.kind == 'customgroup'}
    out: List[str] = []
    for node in dashboards:
        for row in graph.dashboard_bindings.get(node.key, []):
            entry = row.get('entry')
            if row.get('family') != 'resource' or not isinstance(entry, dict):
                continue
            name = str(entry.get('name') or '')
            adapter = str(entry.get('adapterKindKey') or '')
            kind = str(entry.get('resourceKindKey') or '')
            if not name or adapter == 'Container' or name in groups:
                continue
            if name.lower().endswith(' world') or kind.lower().endswith('world'):
                continue
            line = (f'{object_label(graph, node)}: the widget "{row.get("widget")}" shows the object "{name}". '
                    'If the target has no object with that name, edit the widget and select another object.')
            if line not in out:
                out.append(line)
    return out


def build_tasks(graph: Graph, selection, keep_ownership: bool = False, target_user: str = 'admin',
                bundle_name: str = 'bundle.zip', folder_name: str = '',
                from_source: bool = False, confirmed=(), confirmed_users=()) -> List[Task]:
    """The ordered list of tasks to do on the target for this bundle.

    *confirmed* is the missing dependencies that were kept after the answer
    that each already exists on the target. Every one becomes a task to
    verify it there after the import.
    """
    nodes = [graph.nodes[k] for k in selection.keys if k in graph.nodes]
    dashboards = _owned_dashboards(graph, selection)
    all_dashboards = [n for n in nodes if n.kind == 'dashboard']
    metrics = [n for n in nodes if n.kind == 'supermetric']
    groups = [n for n in nodes if n.kind == 'customgroup']
    profiles = [n for n in nodes if n.kind == 'customprofile']
    out: List[Task] = []

    if keep_ownership and dashboards:
        unconfirmed = [name for name in owner_names(graph, dashboards) if name not in confirmed_users]
        users = listing(unconfirmed)
        shared = [(n, directory_groups(graph, n)) for n in dashboards]
        group_steps = [f'Check that the group {listing(names)} exists. {object_label(graph, n)} is shared '
                       'with it and is skipped if the group is missing.' for n, names in shared if names]
        if unconfirmed or group_steps:
            out.append(Task(
                'users', f'Verify users on the target: {users}' if unconfirmed else 'Verify dashboard sharing groups',
                'Each dashboard is imported under its owner on the source. Missing users or sharing groups '
                'can cause the dashboard import to fail.',
                ['On the target, open Administration, then Access Control.']
                + ([f'Check that each user is in the list of user accounts: {users}.'] if unconfirmed else [])
                + group_steps
                + ['If a user or group is missing, do not import. In this app, select Built-in admin user as '
                   'the owner and save the bundle again.'],
                know='The import can fail if a dashboard owner or sharing group does not exist on the target'))
    elif not keep_ownership and dashboards and target_user != 'admin':
        out.append(Task(
            'users', f'Verify user {target_user} on the target',
            f'Every dashboard is imported under {target_user}. If {target_user} does not exist on the '
            'target, the dashboards are skipped.',
            ['On the target, open Administration, then Access Control.',
             f'Check that {target_user} is in the list of user accounts.',
             f'If {target_user} is missing, create the user before the import, or save the bundle again '
             'for the built-in admin user.'],
            know=f'The dashboards are skipped if the user {target_user} does not exist on the target'))

    where = f' from {folder_name}' if folder_name else ''
    out.append(Task(
        'import', f'Import {bundle_name}',
        'Nothing changes on the target until this import runs.',
        ['On the target, open Administration, then Content, then Import.',
         f'Select {bundle_name}{where}.',
         ('When prompted for a password, type the export password that was set for the download.'
          if from_source else
          'If prompted for a password, type the password that was set when the export was created on the '
          'source. This app does not see that password.'),
         'Start the import and wait for it to finish.']))

    if metrics:
        count = plural(len(metrics), 'super metric')
        on_source = []
        for node in metrics:
            policies = list(dict.fromkeys(graph.policy_names.get(p, '') for p in
                                          graph.metric_policies.get(node.ident, [])))
            policies = [p for p in policies if p]
            if policies:
                on_source.append(f'{object_label(graph, node)}: {listing(policies)}')
        steps = ['On the target, open the Operations menu, then Configurations, then Policy Definition.',
                 'Select Default Policy and click Edit.',
                 'Open Metrics and Properties, then expand Super Metrics.',
                 # Every super metric is named: this list is the only place the
                 # person can read which ones to select.
                 Step(f'Select these {len(metrics)} super metrics:' if len(metrics) > 1
                      else 'Select this super metric:', [object_label(graph, n) for n in metrics]),
                 'Click Actions, then State, then Activate. Save.',
                 'If Policy Definition lists several policies, apply this to the policy that the objects '
                 'use. Ask the target administrator if the policy is unknown.']
        if on_source:
            steps.append(Step('Policies in which each super metric was enabled on the source:', on_source))
        out.append(Task(
            'sm', f'Enable {count}',
            'Imported super metrics are not enabled in any policy. Widgets that use them stay empty until '
            'they are enabled.',
            steps,
            know=cap(sp(len(metrics), 'super metric')) + (' is not enabled' if len(metrics) == 1
                                                       else ' are not enabled') + ' after import'))

    if profiles:
        count = plural(len(profiles), 'custom profile')
        on_source = []
        for node in profiles:
            uses = [(graph.policy_names.get(policy, ''), kind)
                    for policy, kind in graph.profile_policies.get(node.ident, [])]
            uses = list(dict.fromkeys(f'{policy} (for {kind})' if kind else policy
                                      for policy, kind in uses if policy))
            if uses:
                on_source.append(f'On the source, {object_label(graph, node)} was enabled in the '
                                 f'{"policy" if len(uses) == 1 else "policies"} {listing(uses)}.')
        one = len(profiles) == 1
        out.append(Task(
            'profile', f'Enable {count}',
            'A custom profile has no effect until a policy uses it. Capacity widgets that depend on it '
            'stay empty.',
            ['On the target, open the Operations menu, then Configurations, then Policy Definition.',
             'Select Default Policy and click Edit.',
             'Open Capacity and select the object type that the profile applies to, such as Cluster '
             'Compute Resource.',
             # Every one is named: this list is the only place the person can
             # read which profiles to select.
             f'Under Custom Profile, select {listing([object_label(graph, n) for n in profiles])}. Save.',
             'Capacity values appear after the next capacity calculation, which can take up to a day.']
            + on_source,
            know=(f'{cap(sp(len(profiles), "custom profile"))} has no effect until a policy uses it' if one
                  else f'{cap(sp(len(profiles), "custom profile"))} have no effect until a policy uses them')))

    if groups:
        own = [(n, [graph.policy_names.get(r.ident, '') for r in n.refs if r.kind == 'policy'])
               for n in groups if any(r.kind == 'policy' for r in n.refs)]
        standard = [n for n in groups if not any(r.kind == 'policy' for r in n.refs)]
        steps = []
        if standard:
            steps.append((f'{object_label(graph, standard[0])} had no policy of its own' if len(standard) == 1
                          else f'{cap(sp(len(standard), "custom group"))} had no policy of their own')
                         + ' on the source. No action is needed.')
        if own:
            lines = []
            for node, policies in own:
                named = [p for p in policies if p]
                lines.append(f'{object_label(graph, node)}: policy {listing(named)}' if named else
                             f'{object_label(graph, node)}: own policy, name not in the export')
            steps.append(Step('Custom groups that had a policy of their own on the source:', lines))
            steps += ['To assign a policy, open Inventory, then Custom Groups, edit the custom group and '
                      'select the policy in the Policy box.',
                      'If the policy is unknown, leave the custom group on Default Policy. This can be '
                      'changed later.']
        one = len(groups) == 1
        out.append(Task(
            'grp', 'Check the policy of ' + (f'custom group {object_label(graph, groups[0])}' if one
                                              else f'{len(groups)} custom groups'),
            'Policies are not part of the bundle, so every custom group uses Default Policy after the '
            'import. This matters only for a custom group that had its own policy on the source.',
            steps,
            know=(f'{cap(sp(len(groups), "custom group"))} is imported without its own policy' if one
                  else f'{cap(sp(len(groups), "custom group"))} are imported without their own policy')))

    if not keep_ownership:
        for node in dashboards:
            shared = directory_groups(graph, node)
            if not shared:
                continue
            name, group = object_label(graph, node), listing(shared)
            out.append(Task(
                'share-' + node.key, f'Share {name} with {group} again',
                f'On the source it was shared with {group} (directory group). Sharing is not carried over '
                'with the selected owner.',
                [f'Open the dashboard {name} on the target.', 'Click Share.',
                 f'Add {group}. If the target does not list it, the target is not connected to the same '
                 'directory. Share with individual users instead.']))

    for node in nodes:
        for catch in _insight.catches(graph, node):
            if catch.task:
                title, why, steps = catch.task
                out.append(Task(f'{catch.code}-{node.key}', title, why, list(steps)))

    carried = set(selection.keys)
    for number, gap in enumerate(g for g in dict.fromkeys(confirmed) if g.source_key in carried):
        node = graph.nodes[gap.source_key]
        name, thing = object_label(graph, node), _insight.missing_phrase(gap)
        out.append(Task(
            f'confirm-{number}-{gap.source_key}', f'Verify {thing} for {name}',
            f'{name} needs {thing}, which is not in the bundle. It was kept on the basis that the target '
            'has it.',
            [f'After the import, open {name} on the target.',
             'If it displays and works correctly, mark this done.',
             f'If an error or a gap appears where {thing} belongs, the target lacks it. Export it from the '
             'source and import it.']))

    for node in all_dashboards:
        if not node.hollow:
            continue
        name = object_label(graph, node)
        waiting = [w for w in node.waiting_on if w]
        out.append(Task(
            'unf-' + node.key, f'Repair {name}',
            'This dashboard never finished loading on the source and is empty there. The import brings it as it '
            'is, so it is empty on the target too.',
            ([f'On the target, open Administration, then Integrations, and check that {listing(waiting)} '
              + ('is' if len(waiting) == 1 else 'are') + ' present and enabled.',
              f'Open {name}. If its widgets are empty, fix the cause on the source, wait for the '
              'dashboard to load there, then export and import it again.']
             if waiting else
             ['The export does not state what the dashboard was waiting for.',
              'Open it on the target and identify the empty widgets.',
              'Rebuild those widgets.'])))

    for node in all_dashboards:
        if not node.stock_or_derived:
            continue
        name = object_label(graph, node)
        out.append(Task(
            'stock-' + node.key, f'Check {name} after import',
            'The imported copy replaced the built-in dashboard on the target.',
            [f'Open {name} on the target. It shows the version from the source.',
             'If that is intended, mark this done.',
             'If not, this app cannot revert it. Ask the target administrator how to restore the built-in '
             'version.']))

    if all_dashboards:
        reads = systems(graph, all_dashboards)
        from_what = listing(reads)
        names = [object_label(graph, n) for n in all_dashboards]
        out.append(Task(
            'look', 'Check dashboards for empty widgets',
            (f'These dashboards show data from {from_what}. Widgets stay empty if the target is not '
             'connected to it.' if reads else
             'Dashboards show data from connected systems. Widgets stay empty if the target is not '
             'connected to the same systems.'),
            [(f'Open {listing(names)}.' if len(names) <= 6 else f'Open each of the {len(names)} dashboards.'),
             'Wait a few minutes. Super metrics need time to collect data after activation.']
            + ([f'If the empty widgets show super metrics, repeat the super metric activation task: '
                'the super metrics may not be enabled in the policy of those objects.'] if metrics else [])
            + ([f'If other widgets are empty, open Administration, then Integrations. '
                f'Check that {from_what} is listed and collecting data.',
                'If it is not listed, configure the integration on the target first.'] if reads else
               ['If other widgets are empty, open Administration, then Integrations, and check that the '
                'systems of the source are connected on the target.'])
            + _single_objects(graph, all_dashboards)))
    return out


def checklist_text(tasks: Sequence[Task], bundle_name: str) -> str:
    """The saved checklist: the same tasks, to print or pass on."""
    lines = ['Checklist for the target', f'Bundle: {bundle_name}', '',
             'Complete the tasks in order on the target VCF Operations.', '']
    for number, task in enumerate(tasks, 1):
        lines.append(f'{number}. [ ] {task.title}')
        lines.append(f'   {task.why}')
        for letter, step in zip(_letters(), task.steps):
            lines.append(f'   {letter}. {step}')
            for item in getattr(step, 'items', ()):
                lines.append(f'      - {item}')
        lines.append('')
    return '\n'.join(lines).rstrip() + '\n'


def _letters():
    alphabet = 'abcdefghijklmnopqrstuvwxyz'
    for first in [''] + list(alphabet):
        for second in alphabet:
            yield first + second


# -- the report ---------------------------------------------------------------

@dataclass
class Block:
    """One piece of a document a person reads: a heading, a paragraph, a
    bulleted or numbered list, or text kept exactly as written."""
    kind: str                       # 'title', 'heading', 'text', 'muted', 'list', 'steps', 'raw'
    text: str = ''
    items: List[str] = field(default_factory=list)


def owner_sentence(keep_ownership: bool, target_user: str = 'admin') -> str:
    if keep_ownership:
        return 'Dashboards will belong to the same users as on the source.'
    if target_user == 'admin':
        return 'Dashboards will belong to the built-in admin user on the target.'
    return f'Dashboards will belong to the user {target_user} on the target.'


def report_blocks(graph: Graph, selection, tasks: Sequence[Task], bundle_name: str,
                  source_name: str = '', keep_ownership: bool = False, target_user: str = 'admin',
                  kept: Optional[Sequence[str]] = None, needed_by=None,
                  checklist_name: str = '', confirmed: bool = False) -> List[Block]:
    """The report in the order a person reads it: what is inside, what was
    added and why, the owner, what was checked, the person's own calls, and
    what is left to do on the target."""
    nodes = [graph.nodes[k] for k in selection.keys if k in graph.nodes]
    picked = [graph.nodes[k] for k in selection.picked if k in graph.nodes]
    picked_keys = {n.key for n in picked}
    added = [n for n in nodes if n.key not in picked_keys]
    unfinished = [n for n in nodes if n.hollow]
    out = [Block('title', 'Bundle report'),
           Block('muted', bundle_name + (f', from {source_name}' if source_name else ''))]

    out.append(Block('heading', f'Contents ({len(nodes)})'))
    by_kind = {}
    for node in nodes:
        by_kind.setdefault(node.kind, []).append(object_label(graph, node))
    kinds = [k for k in KIND_ORDER if k in by_kind] + sorted(k for k in by_kind if k not in KIND_ORDER)
    out.append(Block('list', items=[f'{kind_many(k)}: {", ".join(by_kind[k])}' for k in kinds]))

    out.append(Block('heading', f'Selected ({len(picked)})'))
    out.append(Block('list', items=[object_label(graph, n) for n in picked]))

    out.append(Block('heading', f'Added as dependencies ({len(added)})'))
    if added:
        items = []
        for node in added:
            why = needed_by(node.key) if needed_by else ''
            items.append(object_label(graph, node) + (f' (needed by {why})' if why else ''))
        out.append(Block('list', items=items))
    else:
        out.append(Block('text', 'None.'))

    if _owned_dashboards(graph, selection):
        out.append(Block('heading', 'Dashboard owner'))
        out.append(Block('text', owner_sentence(keep_ownership, target_user)))

    out.append(Block('heading', 'Checks'))
    checked = ('Every dependency that the export lists is in the bundle.' if not confirmed else
               'Every dependency that the export lists is in the bundle, except those confirmed as existing '
               'on the target (listed under Kept by decision).')
    if unfinished:
        names = listing([object_label(graph, n) for n in unfinished])
        checked += (f' Not checked: {names}. It never finished loading on the source, and the export does not '
                    'record its dependencies.' if len(unfinished) == 1 else
                    f' Not checked: {names}. They never finished loading on the source, and the export does '
                    'not record their dependencies.')
    out.append(Block('text', checked + ' This dependency analysis used the export. Any optional target answers are recorded separately.'))

    outside = _insight.outside(graph, selection.keys)
    if outside:
        out.append(Block('heading', f'Outside the bundle ({len(outside)})'))
        out.append(Block('list', items=outside))
        out.append(Block('muted', 'The checklist lists the action for each.'))

    if kept:
        out.append(Block('heading', 'Kept by decision'))
        out.append(Block('list', items=list(kept)))

    out.append(Block('heading', f'Tasks for the target ({len(tasks)})'))
    out.append(Block('steps', items=[task.title for task in tasks]))
    if checklist_name:
        out.append(Block('muted', f'Steps: {checklist_name}.'))
    return out


def blocks_text(blocks: Sequence[Block]) -> str:
    """A document as plain text, for the saved file."""
    lines: List[str] = []
    for block in blocks:
        if block.kind == 'title':
            lines += [block.text, '=' * len(block.text)]
        elif block.kind == 'heading':
            lines += ['', block.text, '-' * len(block.text)]
        elif block.kind in ('text', 'muted'):
            lines.append(block.text)
        elif block.kind == 'list':
            lines += [f'  - {item}' for item in block.items]
        elif block.kind == 'steps':
            lines += [f'  {number}. {item}' for number, item in enumerate(block.items, 1)]
        elif block.kind == 'raw':
            lines += ['', block.text.rstrip('\n')]
    return '\n'.join(lines).rstrip() + '\n'


def inside_line(graph: Graph, selection) -> str:
    """``2 dashboards, 1 view, 3 super metrics``, with the total when there is more than one kind."""
    counts = selection.counts(graph)
    line = kind_counts(counts, KIND_ORDER)
    return line if len([k for k in counts if counts[k]]) < 2 else f'{line} ({len(selection.keys)} in total)'


__all__ = ['Task', 'Block', 'build_tasks', 'checklist_text', 'report_blocks', 'blocks_text',
           'inside_line', 'owner_sentence', 'owner_names', 'directory_groups', 'local_groups',
           'systems']
