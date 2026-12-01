"""What a screen needs to know about each object, worked out once per export.

The dependency graph answers "what does this point at". The screens ask
different questions: is anything this needs, at any depth, missing from the
export; what uses this; which dashboards are copies of each other; and, for a
gap that does not stop a bundle, what the person will actually see on the
target. Answering those per redraw would walk the graph once per row, so the
sets are built once when an export opens and kept beside the graph.

Nothing here reads a file or decides what a bundle carries. The build's own
gate is still ``selection.refuse_missing_dependencies``.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from vcfcf_migrator.graph import Graph, MissingEdge, Node, is_missing_dependency, object_label
from vcfcf_migrator.wording import kind_one, listing, short_listing, sp


@dataclass
class Insight:
    # target key -> the keys that point at it, in listing order
    used_by: Dict[str, List[str]] = field(default_factory=dict)
    # Is, or needs at any depth, something the export does not hold and a
    # bundle cannot go without.
    blocked: frozenset = frozenset()
    # Is, or brings along, a dashboard the source never finished loading.
    unfinished: frozenset = frozenset()
    # Is, or brings along, a dashboard that comes with VCF Operations.
    stock: frozenset = frozenset()
    # Is, or brings along, something with a catch that needs no decision.
    soft: frozenset = frozenset()
    # dashboard key -> the keys of its other copies (same id, another owner)
    twins: Dict[str, List[str]] = field(default_factory=dict)

    def needs_decision(self, key: str) -> bool:
        """Whether adding this is something the person has to answer for,
        which is what keeps it out of a bulk add."""
        return (key in self.blocked or key in self.unfinished or key in self.stock
                or key in self.twins)


def _upstream(seeds, reverse: Dict[str, List[str]]) -> frozenset:
    """The seeds and everything that reaches one of them."""
    seen = set(seeds)
    todo = list(seeds)
    while todo:
        for parent in reverse.get(todo.pop(), ()):
            if parent not in seen:
                seen.add(parent)
                todo.append(parent)
    return frozenset(seen)


def build(graph: Graph) -> Insight:
    reverse: Dict[str, List[str]] = {}
    order = {node.key: position for position, node in enumerate(graph.ordered())}
    for source in sorted(graph.edges, key=lambda k: order.get(k, 0)):
        for target in graph.edges[source]:
            if source != target and source not in reverse.setdefault(target, []):
                reverse[target].append(source)
    hard = {gap.source_key for gap in graph.missing if is_missing_dependency(gap)}
    soft = {gap.source_key for gap in graph.missing
            if not is_missing_dependency(gap) and gap.kind != 'policy'}
    soft.update(note.source_key for note in graph.ambiguous + graph.unhandled)
    copies: Dict[str, List[Node]] = {}
    for node in graph.ordered():
        if node.kind == 'dashboard' and node.owner:
            copies.setdefault(node.ident, []).append(node)
    twins = {}
    for nodes in copies.values():
        if len({n.owner for n in nodes}) > 1:
            for node in nodes:
                twins[node.key] = [other.key for other in nodes if other.key != node.key]
    return Insight(
        used_by=reverse,
        blocked=_upstream(hard, reverse),
        unfinished=_upstream([n.key for n in graph.nodes.values() if n.hollow], reverse),
        stock=_upstream([n.key for n in graph.nodes.values() if n.stock_or_derived], reverse),
        soft=_upstream(soft, reverse),
        twins=twins,
    )


def reach(graph: Graph, key: str) -> List[str]:
    """*key* and everything it needs, nearest first."""
    seen = {key}
    out = [key]
    queue = deque([key])
    while queue:
        for target in graph.edges.get(queue.popleft(), ()):
            if target not in seen and target in graph.nodes:
                seen.add(target)
                out.append(target)
                queue.append(target)
    return out


def path(graph: Graph, start: str, goal: str) -> List[str]:
    """The shortest chain of "uses" from *start* to *goal*, both included."""
    if start == goal:
        return [start]
    came = {start: None}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        for target in graph.edges.get(current, ()):
            if target in came or target not in graph.nodes:
                continue
            came[target] = current
            if target == goal:
                chain = [goal]
                while came[chain[-1]] is not None:
                    chain.append(came[chain[-1]])
                return chain[::-1]
            queue.append(target)
    return [start]


def hard_gaps(graph: Graph, key: str) -> List[MissingEdge]:
    """What this object itself needs that the export does not hold."""
    return [gap for gap in graph.missing_for(key) if is_missing_dependency(gap)]


def _is_name(ident: str) -> bool:
    from vcfcf_migrator.graph import _UUID_SHAPE
    return bool(ident) and not _UUID_SHAPE.match(ident)


def _widget(via: str) -> str:
    """The widget a reference was found on, when the graph recorded one."""
    if via.startswith('widget ') and via.endswith(' viewDefinitionId'):
        return via[len('widget '):-len(' viewDefinitionId')]
    if via.startswith('navigation from widget '):
        return via[len('navigation from widget '):]
    return ''


# Where a definition is found on the target when the export gives only its ID.
FIND_ON_TARGET = {
    'symptom': 'Alerts, Symptom Definitions',
    'alert': 'Alerts, Alert Definitions',
    'recommendation': 'Alerts, Recommendations',
}


def missing_thing(gap: MissingEdge) -> Tuple[str, str]:
    """(kind in plain words, what to call it) for something not in the export.

    An export names some things and gives only an ID for others. Where there
    is a name it is used. A symptom definition, alert definition or
    recommendation that the export knows only by ID is shown by that ID,
    which is what the target's own search takes. Anything else without a name
    is described by the place that uses it.
    """
    widget = _widget(gap.via)
    if gap.kind == 'view':
        if widget:
            return 'View', f'The view shown by the widget "{widget}"'
        return 'View', 'A view it shows'
    if gap.kind == 'dashboard':
        if widget:
            return 'Dashboard', f'The dashboard linked from the widget "{widget}"'
        return 'Dashboard', 'A dashboard it includes'
    if gap.kind in ('dashboard widget', 'dashboard navigation'):
        return 'Link', 'A link to another dashboard that cannot be followed'
    if gap.kind == 'outboundsetting':
        name = gap.ident.split('/', 1)[-1]
        return 'Outbound setting', name or 'The outbound setting used for sending'
    if gap.kind == 'customgroup':
        return ('Object' if gap.classification == 'source_object' else 'Custom group'), gap.ident
    if gap.kind == 'configfile':
        return 'Configuration file', gap.ident.split('/', 1)[-1]
    if gap.kind == 'widgetfile':
        return 'Text file', gap.ident
    # A profile the export does not hold is as likely one that ships with
    # the product as a custom one, so it is not called custom.
    label = 'Capacity profile' if gap.kind == 'customprofile' else kind_one(gap.kind)
    if gap.name:
        # The source was asked, and said what it calls this.
        return label, gap.name
    if gap.kind in FIND_ON_TARGET and gap.ident:
        return label, gap.ident
    if _is_name(gap.ident):
        return label, gap.ident
    return label, f'{"An" if label[0] in "AEIOU" else "A"} {label.lower()} it uses'


def is_identified(gap: MissingEdge) -> bool:
    """Whether the screen can say which object is missing, by name or by ID.

    Where it cannot, nobody can check the target for it, so the answer "it
    already exists on the target" is not offered.
    """
    if gap.kind in FIND_ON_TARGET and not gap.name:
        return bool(gap.ident)
    return True


def find_hint(gap: MissingEdge) -> str:
    """Where to look for a definition on the target, when only its ID is known."""
    where = FIND_ON_TARGET.get(gap.kind)
    if where and gap.ident and not gap.name:
        return f'The export gives only the ID. Search for it on the target under {where}.'
    return ''


def missing_label(gap: MissingEdge) -> str:
    """``super metric "Daily Delta"``, ``symptom definition "SymptomDefinition-X"``: for a title."""
    label, name = missing_thing(gap)
    if name.startswith(('A ', 'An ', 'The ')):
        return name[0].lower() + name[1:]
    return f'{label.lower()} "{name}"'


def missing_phrase(gap: MissingEdge) -> str:
    """``the super metric "Daily Delta"``, ``a view in the dashboard``: for a sentence."""
    label, name = missing_thing(gap)
    if name.startswith(('A ', 'An ', 'The ')):
        return name[0].lower() + name[1:]
    return f'the {label.lower()} "{name}"'


@dataclass
class Catch:
    """A condition on an object that does not stop it being moved."""
    code: str
    badge: str                      # a few words, shown on the row and as a heading
    text: str                       # what will happen, in a sentence or two
    gone: List[Tuple[str, str, str]] = field(default_factory=list)  # (kind, name, why)
    task: Optional[Tuple[str, str, List[str]]] = None               # (title, why, steps)
    listed: bool = True             # whether the row in the list carries the badge


def _quoted(names: Sequence[str]) -> str:
    return listing([f'"{name}"' for name in names])


def catches(graph: Graph, node: Node) -> List[Catch]:
    """The consequence of each gap on *node* that does not block a bundle:
    which widget, what is empty, what must be set up."""
    name = object_label(graph, node)
    gaps = [gap for gap in graph.missing_for(node.key)
            if not is_missing_dependency(gap) and gap.kind != 'policy']
    out: List[Catch] = []

    views = [gap for gap in gaps if gap.classification == 'inferred_dangling' and gap.kind == 'view']
    if views:
        widgets = list(dict.fromkeys(_widget(gap.via) or 'unnamed' for gap in views))
        one = len(widgets) == 1
        out.append(Catch(
            'empty-widget',
            'One empty widget' if one else f'{len(widgets)} empty widgets',
            (f'The widget {_quoted(widgets)} shows a view that is not in the export, most likely deleted '
             'on the source. The dashboard is moved. The widget is empty, as it is on the source.') if one else
            (f'The widgets {_quoted(widgets)} show views that are not in the export, most likely deleted '
             'on the source. The dashboard is moved. The widgets are empty, as they are on the source.'),
            [missing_thing(gap) + ('Deleted on the source',) for gap in views],
            (f'Check {"one empty widget" if one else sp(len(widgets), "empty widget")} on {name}',
             (f'The widget {_quoted(widgets)} shows a view that no longer exists, so it is empty on the source too.'
              if one else
              f'The widgets {_quoted(widgets)} show views that no longer exist, so they are empty on the source too.'),
             [f'Open {name} on the target.',
              (f'Find the widget {_quoted(widgets)}. It is empty.' if one
               else f'Find the widgets {_quoted(widgets)}. They are empty.'),
              'Remove the widget, or edit it and select another view.'])))

    links = [gap for gap in gaps if (gap.classification == 'inferred_dangling' and gap.kind == 'dashboard')
             or gap.classification == 'inert']
    if links:
        widgets = list(dict.fromkeys(w for w in (_widget(gap.via) for gap in links) if w))
        one = len(links) == 1
        where = f' (from the widget {_quoted(widgets)})' if widgets else ''
        out.append(Catch(
            'dead-link',
            'One broken link' if one else f'{len(links)} broken links',
            (f'A link to another dashboard{where} points to a dashboard that is not in the export, most '
             'likely deleted on the source. The dashboard is moved. The link is broken, as it is on the '
             'source.') if one else
            (f'{len(links)} links to other dashboards{where} point to dashboards that are not in the export, '
             'most likely deleted on the source. The dashboard is moved. The links are broken, as they are '
             'on the source.'),
            [missing_thing(gap) + ('Deleted on the source' if gap.classification == 'inferred_dangling'
                                   else 'No longer exists',) for gap in links],
            (f'Check the links on {name}',
             'A link from this dashboard to another dashboard has no target.',
             [f'Open {name} on the target.',
              'Click each link to another dashboard' + (f', starting with the widget {_quoted(widgets)}.'
                                                        if widgets else '.'),
              'Remove a broken link, or point it at a dashboard that exists.'])))

    groups = list(dict.fromkeys(gap.ident for gap in gaps if gap.classification == 'target_binding'))
    if groups:
        one = len(groups) == 1
        out.append(Catch(
            'needs-group',
            'Custom group required on the target' if one else f'{len(groups)} custom groups required on the target',
            (f'A widget shows the custom group {_quoted(groups)}, which is not in the export. The dashboard '
             'is moved. The widget is empty until the target has a custom group with the same name.') if one else
            (f'Widgets show the custom groups {_quoted(groups)}, which are not in the export. The dashboard '
             'is moved. The widgets are empty until the target has custom groups with the same names.'),
            [('Custom group', group, 'Must exist on the target') for group in groups],
            ((f'Ensure the custom group {_quoted(groups)} exists on the target' if one
              else f'Ensure {len(groups)} custom groups exist on the target'),
             f'{name} has a widget that shows ' + ('this custom group' if one else 'each of these custom groups')
             + '. The widget is empty until the target has a custom group with the same name.',
             ['On the target, open Inventory, then Custom Groups.',
              (f'Look for a custom group named exactly {_quoted(groups)}.' if one
               else f'Look for custom groups named exactly {_quoted(groups)}.'),
              'If one is missing, create it, or export it from the source and import it.'])))

    out.extend(_source_catches(name, gaps))
    out.extend(_file_catches(graph, name, gaps))

    if any(note.source_key == node.key for note in graph.ambiguous):
        out.append(Catch(
            'same-name', 'Shares a name with another object',
            'It refers to an object by name, and more than one object in the export has that name. All of '
            'them are included. The bundle may hold one more than needed.',
            listed=False))
    if any(note.source_key == node.key for note in graph.unhandled):
        out.append(Catch(
            'unread', 'Part not readable',
            'Part of it is in a format this app does not support, so a dependency may be missing from the '
            'bundle. It is moved. Check it on the target after the import.',
            task=(f'Check {name} after import',
                  'This app could not read part of it, so a dependency may be missing from the bundle.',
                  [f'Open {name} on the target and compare it with the source.',
                   'If content is missing, export it from the source and import it.']),
            listed=False))
    return out


def _things(gaps: Sequence[MissingEdge]) -> List[str]:
    """``the super metric "X"``, ``a symptom definition``: each object once, worded to
    follow "It uses"."""
    out = []
    for gap in gaps:
        phrase = missing_phrase(gap)
        out.append(phrase[:-len(' it uses')] if phrase.endswith(' it uses') else phrase)
    return list(dict.fromkeys(out))


def _whose(thing: str, name: str) -> str:
    """An object for a task title: one with no name of its own is said to be
    the one this object uses."""
    return thing if thing.startswith('the ') else f'{thing} that {name} uses'


def _source_catches(name: str, gaps: Sequence[MissingEdge]) -> List[Catch]:
    """What the source itself said about references the export does not hold.

    Four answers, each with the next action. They replace "not in export"
    only for an export that this app downloaded, because only then was there
    a source to ask.
    """
    out: List[Catch] = []
    builtin = [gap for gap in gaps if gap.classification == 'source_builtin']
    if builtin:
        things = _things(builtin)
        one = len(things) == 1
        out.append(Catch(
            'built-in',
            'Uses built-in content' if one else f'Uses {len(things)} built-in objects',
            (f'It uses {listing(things)}. The source has '
             + ('it' if one else 'them')
             + ', and an export holds only custom content, so '
             + ('it is' if one else 'they are')
             + ' not in the export. '
             + ('It ships' if one else 'They ship')
             + ' with VCF Operations or a management pack. Nothing is missing if the target runs the same '
               'version and the same management packs.'),
            [missing_thing(gap) + ('Built in on the source',) for gap in builtin],
            ((f'Check that the target has {_whose(things[0], name)}' if one
              else f'Check that the target has the {len(things)} built-in objects that {name} uses'),
             f'{name} uses built-in content that ships with VCF Operations or a management pack. The '
             'bundle does not carry it, and the source has it.',
             [f'After the import, open {name} on the target.',
              'If it displays and works correctly, mark this done.',
              (f'If a widget is empty or shows an error, the target lacks {listing(things)}. '
               'Open Administration, then Integrations, and install the management packs that the '
               'source has. A source that runs a newer VCF Operations version than the target can also '
               'be the cause.')])))

    objects = list(dict.fromkeys(gap.ident for gap in gaps if gap.classification == 'source_object'))
    if objects:
        one = len(objects) == 1
        out.append(Catch(
            're-pin',
            'Widget bound to an object' if one else f'Widgets bound to {len(objects)} objects',
            (f'A widget is bound to {_quoted(objects)}. The source reports an inventory object, not '
             'content, and inventory objects are not moved. The dashboard is moved. The widget is empty '
             'until it is bound to an object on the target.') if one else
            (f'Widgets are bound to {_quoted(objects)}. The source reports inventory objects, not '
             'content, and inventory objects are not moved. The dashboard is moved. The widgets are empty '
             'until they are bound to objects on the target.'),
            [('Object', obj, 'An inventory object on the source, not content') for obj in objects],
            ((f'Bind a widget on {name} to {_quoted(objects)} again' if one
              else f'Bind {len(objects)} widgets on {name} to their objects again'),
             'A widget bound to one object looks for that object. On the target it finds the object only '
             'if an object of the same type has the same name.',
             [f'Open {name} on the target.',
              (f'Find the widget that showed {_quoted(objects)} on the source. If it is empty, click Edit '
               'on the widget.' if one else
               f'Find the widgets that showed {_quoted(objects)} on the source. For each empty widget, '
               'click Edit on the widget.'),
              'Select the matching object on the target and save.'])))

    needed = [gap for gap in gaps if gap.classification == 'source_profile']
    if needed:
        things = _things(needed)
        one = len(things) == 1
        out.append(Catch(
            'profile-needed',
            'Capacity profile required on the target' if one
            else f'{len(things)} capacity profiles required on the target',
            (f'It uses {listing(things)}. The source has '
             + ('the profile' if one else 'the profiles')
             + ', and the export does not hold ' + ('it' if one else 'them')
             + '. The dashboard is moved. Widgets that show how many more machines of that size fit are '
               'empty until the target has '
             + ('a similar profile' if one else 'similar profiles') + '.'),
            [missing_thing(gap) + ('On the source, not in the export',) for gap in needed],
            ((f'Ensure the target has {_whose(things[0], name)}' if one
              else f'Ensure the target has the {len(things)} capacity profiles that {name} uses'),
             f'{name} uses ' + ('a capacity profile' if one else 'capacity profiles')
             + ' that the source has and the bundle does not carry.',
             ['On the source, open the Operations menu, then Configurations, then Custom Profiles, '
              f'and note the sizes of {listing(things)}.',
              'On the target, open the same page. If a profile with that name is missing, create it '
              'with the same sizes.',
              'Enable it in the policy that the objects use: Policy Definition, Edit, Capacity, the object '
              'type, Custom Profile.',
              f'Open {name} on the target. If the capacity widget is empty, click Edit on it '
              'and select the profile again.'])))

    gone = [gap for gap in gaps if gap.classification == 'source_gone']
    if gone:
        things = _things(gone)
        one = len(things) == 1
        out.append(Catch(
            'gone-on-source',
            'Uses content deleted on the source' if one
            else f'Uses {len(things)} objects deleted on the source',
            (f'It uses {listing(things)}, which the source no longer has. The part is already broken on '
             'the source, and an export cannot carry content that does not exist. It is moved and stays '
             'broken.'),
            [missing_thing(gap) + ('Deleted on the source',) for gap in gone],
            (f'Repair {name}, or accept the gap',
             f'{name} uses content that the source no longer has, so part of it is broken on the source '
             'and on the target.',
             [f'Open {name} on the target and find the empty widgets or errors.',
              'Remove that part, or edit it to use content that exists.',
              'To repair it permanently, repair it on the source, then export and import it again.'])))
    return out


def _file_catches(graph: Graph, name: str, gaps: Sequence[MissingEdge]) -> List[Catch]:
    """Custom profiles and files that a bundle does not hold, without blocking it."""
    out: List[Catch] = []
    profiles = [gap for gap in gaps if gap.classification == 'profile_not_carried']
    if profiles:
        widgets = list(dict.fromkeys(w for w in (_via_widget(gap.via, ' capacity profile')
                                                 for gap in profiles) if w))
        where = (f'The widget {_quoted(widgets)} shows' if len(widgets) == 1 else
                 f'The widgets {_quoted(widgets)} show' if widgets else 'A widget shows')
        has = bool(graph.counts().get('customprofile'))
        out.append(Catch(
            'profile-check',
            'Uses a capacity profile to check',
            (f'{where} how many more machines of a set size fit, using a profile that is not one of the '
             'custom profiles in the export. '
             + ('It is most likely a profile that ships with VCF Operations, such as Average, and no '
                'action is needed. It can also be a custom profile that was deleted on the source.' if has else
                'The export holds no custom profiles, so the app cannot tell a profile that ships with '
                'VCF Operations, such as Average, from a custom profile that the export omits.')
             + ' The dashboard is moved.'),
            [('Custom profile', 'A capacity profile it uses', 'Not a custom profile in the export')
             for _gap in profiles[:1]],
            (f'Check the capacity values on {name}',
             'It uses a capacity profile that the bundle does not carry. A profile that ships with VCF '
             'Operations exists on the target. A custom profile is missing, and the widget is empty.',
             [f'After the import, open {name} on the target.',
              (f'Look at the widget {_quoted(widgets)}.' if len(widgets) == 1 else
               f'Look at the widgets {_quoted(widgets)}.' if widgets else
               'Look at the widgets that show remaining capacity.'),
              'If it shows a value, mark this done.',
              'If it is empty, a custom profile is missing. On the source, open the Operations menu, then '
              'Configurations, then Custom Profiles, and note its sizes. Create the same profile on the '
              'target, enable it in the policy that the objects use, then edit the widget and select it.'])))

    configs = [gap for gap in gaps if gap.classification == 'config_not_carried']
    if configs:
        files = list(dict.fromkeys(gap.ident.split('/', 1)[-1] for gap in configs))
        one = len(files) == 1
        widgets = list(dict.fromkeys(w for w in (_via_widget(gap.via, ' metric configuration')
                                                 for gap in configs) if w))
        which = (f'the widget {_quoted(widgets)}' if len(widgets) == 1 else
                 f'the widgets {_quoted(widgets)}' if widgets else 'the empty widget')
        repair = ('click Edit, and under Output Data select the metrics by hand or select another metric '
                  'configuration.')
        if graph.counts().get('configfile'):
            out.append(Catch(
                'config-gone',
                'One widget may be empty' if one else f'{len(files)} widgets may be empty',
                (f'A widget takes its metrics from the configuration file {_quoted(files)}. The export '
                 'holds the configuration files of the source, but not this one. The file is most likely '
                 'already missing on the source, and the widget is empty there too.') if one else
                (f'Widgets take their metrics from the configuration files {_quoted(files)}. The export '
                 'holds the configuration files of the source, but not these. The files are most likely '
                 'already missing on the source, and the widgets are empty there too.'),
                [('Configuration file', item, 'Not among the exported files') for item in files],
                (f'Check the widgets on {name}',
                 'A widget reads a configuration file that the source appears not to have any more.',
                 [f'Open {name} on the target.', f'Find {which}. If it is empty, ' + repair])))
        else:
            out.append(Catch(
                'config-unknown',
                'Uses a configuration file to check' if one else f'Uses {len(files)} configuration files to check',
                (f'A widget takes its metrics from the configuration file {_quoted(files)}. The export '
                 'holds no configuration files, so the app cannot tell whether every VCF Operations has '
                 'the file or someone created it on the source. The dashboard is moved. To carry the '
                 'file, export again with configuration files selected, or download the export with '
                 'this app.') if one else
                (f'Widgets take their metrics from the configuration files {_quoted(files)}. The export '
                 'holds no configuration files, so the app cannot tell whether every VCF Operations has '
                 'the files or someone created them on the source. The dashboard is moved. To carry the '
                 'files, export again with configuration files selected, or download the export with '
                 'this app.'),
                [('Configuration file', item, 'No configuration files in the export') for item in files],
                (f'Check the widgets on {name}',
                 'A widget reads a configuration file that is not in the bundle. The widget works if the '
                 'target has a file with the same name, and is empty otherwise.',
                 [f'After the import, open {name} on the target.',
                  f'Find {which}. If it shows its metrics, mark this done.',
                  ('If it is empty, the target lacks the configuration file '
                   f'{_quoted(files)}. Export it from the source with configuration files selected '
                   'and import it, or ' + repair)])))

    texts = list(dict.fromkeys(gap.ident for gap in gaps if gap.classification == 'manual_file'))
    if texts:
        one = len(texts) == 1
        out.append(Catch(
            'text-file',
            'Text file to copy manually' if one else f'{len(texts)} text files to copy manually',
            (f'A text widget shows the file {_quoted(texts)}, which is kept on the source and is not '
             'part of an export. The dashboard is moved. The widget is empty until the target has the '
             'same file.') if one else
            (f'Text widgets show the files {_quoted(texts)}, which are kept on the source and are not '
             'part of an export. The dashboard is moved. The widgets are empty until the target has the '
             'same files.'),
            [('Text file', item, 'Not part of an export') for item in texts],
            ((f'Copy the text file {_quoted(texts)} to the target' if one
              else f'Copy {len(texts)} text files to the target'),
             f'A text widget on {name} shows ' + ('a file' if one else 'files')
             + ' that is kept on the source. An export does not carry ' + ('it' if one else 'them') + '.',
             ['On the source, open the Operations menu, then Configurations, then Configuration Files, '
              'and open Text Widget Content.',
              (f'Open {_quoted(texts)} and copy its content.' if one
               else f'Open each of {_quoted(texts)} and copy its content.'),
              'On the target, open the same page, add a file with the same name, paste the content and save.',
              f'Open {name} on the target and check the text widget.'])))
    return out


def _via_widget(via: str, suffix: str) -> str:
    if via.startswith('widget ') and via.endswith(suffix):
        return via[len('widget '):-len(suffix)]
    return ''


# The catches for things a bundle cannot hold: said at Review and in the
# report, so "everything it needs is inside" is never claimed past them.
OUTSIDE_CODES = ('built-in', 're-pin', 'gone-on-source', 'profile-needed', 'profile-check',
                 'config-gone', 'config-unknown', 'text-file')


def outside(graph: Graph, keys: Sequence[str]) -> List[str]:
    """One line per thing the chosen content uses that the bundle does not
    hold and no export could add: ``Host Hardware: text file "notes.txt"
    (not part of an export)``."""
    out: List[str] = []
    for key in keys:
        node = graph.nodes.get(key)
        if node is None:
            continue
        for catch in catches(graph, node):
            if catch.code not in OUTSIDE_CODES:
                continue
            for kind, name, why in catch.gone:
                thing = name[0].lower() + name[1:] if name.startswith(('A ', 'An ')) else f'{kind.lower()} "{name}"'
                line = f'{object_label(graph, node)}: {thing} ({why[0].lower() + why[1:]})'
                if line not in out:
                    out.append(line)
    return out


def needed_by(graph: Graph, insight: Insight, included, picked, key: str, limit: int = 4) -> List[str]:
    """The person's own choices that bring *key* into the bundle, nearest
    first and at most *limit* of them: enough to say why it is there."""
    picked = set(picked)
    seen = {key}
    queue = deque([key])
    found: List[str] = []
    while queue and len(found) < limit:
        for parent in insight.used_by.get(queue.popleft(), ()):
            if parent in seen or parent not in included:
                continue
            seen.add(parent)
            if parent in picked:
                found.append(parent)
                if len(found) >= limit:
                    break
            queue.append(parent)
    return found


def names(graph: Graph, keys: Sequence[str], limit: int = 3) -> str:
    """``A``, ``A and B``, ``A, B, C and 4 more`` for a list of keys."""
    return short_listing([object_label(graph, graph.nodes[k]) for k in keys if k in graph.nodes], limit)
