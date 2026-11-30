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
from vcfcf_migrator.wording import kind_one, listing, plural, short_listing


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


def missing_thing(gap: MissingEdge) -> Tuple[str, str]:
    """(kind in plain words, what to call it) for something not in the export.

    An export names some things and gives only an id for others. An id is no
    use to a person, so where there is no name the thing is described by the
    place that uses it.
    """
    widget = _widget(gap.via)
    if gap.kind == 'view':
        if widget:
            return 'View', f'The view shown by the widget "{widget}"'
        return 'View', 'A view it shows'
    if gap.kind == 'dashboard':
        if widget:
            return 'Dashboard', f'The dashboard its widget "{widget}" links to'
        return 'Dashboard', 'A dashboard it includes'
    if gap.kind in ('dashboard widget', 'dashboard navigation'):
        return 'Link', 'A link to another dashboard that cannot be followed'
    if gap.kind == 'outboundsetting':
        name = gap.ident.split('/', 1)[-1]
        return 'Outbound setting', name or 'The outbound setting it sends through'
    if gap.kind == 'customgroup':
        return ('Object' if gap.classification == 'source_object' else 'Group'), gap.ident
    if gap.kind == 'configfile':
        return 'Configuration file', gap.ident.split('/', 1)[-1]
    if gap.kind == 'widgetfile':
        return 'Text file', gap.ident
    # A profile the export does not hold is as likely one that comes with
    # the product as a custom one, so it is not called custom.
    label = 'Capacity profile' if gap.kind == 'customprofile' else kind_one(gap.kind)
    if gap.name:
        # The source was asked, and said what it calls this.
        return label, gap.name
    if gap.kind in ('symptom', 'alert', 'recommendation'):
        # These are identified by an internal id either way, never by a name
        # a person chose.
        return label, f'{"An" if label[0] in "AEIOU" else "A"} {label.lower()} it uses'
    if _is_name(gap.ident):
        return label, gap.ident
    return label, f'{"An" if label[0] in "AEIOU" else "A"} {label.lower()} it uses'


def missing_phrase(gap: MissingEdge) -> str:
    """``the super metric "Daily Delta"``, ``a view it shows``: for a sentence."""
    label, name = missing_thing(gap)
    if name.startswith(('A ', 'An ', 'The ')):
        return name[0].lower() + name[1:]
    return f'the {label.lower()} "{name}"'


@dataclass
class Catch:
    """One thing to know about an object that does not stop it being moved."""
    code: str
    badge: str                      # a few words, shown on the row and as a heading
    text: str                       # what will happen, in a sentence or two
    gone: List[Tuple[str, str, str]] = field(default_factory=list)  # (kind, name, why)
    task: Optional[Tuple[str, str, List[str]]] = None               # (title, why, steps)
    listed: bool = True             # whether the row in the list carries the badge


def _quoted(names: Sequence[str]) -> str:
    return listing([f'"{name}"' for name in names])


def catches(graph: Graph, node: Node) -> List[Catch]:
    """The plain consequence of each gap on *node* that does not block a
    bundle: which widget, what will be empty, what must be set up."""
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
            'One widget will be empty' if one else f'{len(widgets)} widgets will be empty',
            (f'Its widget {_quoted(widgets)} shows a view that is not in this export, most likely '
             'because the view was deleted on the source. The dashboard still moves; that one widget '
             'stays empty, as it already is on the source.') if one else
            (f'Its widgets {_quoted(widgets)} show views that are not in this export, most likely '
             'because the views were deleted on the source. The dashboard still moves; those widgets '
             'stay empty, as they already are on the source.'),
            [missing_thing(gap) + ('Deleted on the source',) for gap in views],
            (f'Expect {"one empty widget" if one else plural(len(widgets), "empty widget")} on {name}',
             (f'The widget {_quoted(widgets)} shows a view that no longer exists, so it is empty on the source too.'
              if one else
              f'The widgets {_quoted(widgets)} show views that no longer exist, so they are empty on the source too.'),
             [f'Open {name} on the target.',
              (f'Find the widget {_quoted(widgets)}. It will be empty.' if one
               else f'Find the widgets {_quoted(widgets)}. They will be empty.'),
              'Remove the widget, or edit it and pick another view for it to show.'])))

    links = [gap for gap in gaps if (gap.classification == 'inferred_dangling' and gap.kind == 'dashboard')
             or gap.classification == 'inert']
    if links:
        widgets = list(dict.fromkeys(w for w in (_widget(gap.via) for gap in links) if w))
        one = len(links) == 1
        where = f' (from the widget {_quoted(widgets)})' if widgets else ''
        out.append(Catch(
            'dead-link',
            'One link will not work' if one else f'{len(links)} links will not work',
            (f'One of its links to another dashboard{where} points at something that is not in this '
             'export, most likely because it was deleted on the source. The dashboard still moves; '
             'that link leads nowhere, as it already does on the source.') if one else
            (f'{len(links)} of its links to other dashboards{where} point at things that are not in this '
             'export, most likely because they were deleted on the source. The dashboard still moves; '
             'those links lead nowhere, as they already do on the source.'),
            [missing_thing(gap) + ('Deleted on the source' if gap.classification == 'inferred_dangling'
                                   else 'No longer exists',) for gap in links],
            (f'Check the links on {name}',
             'A link from this dashboard to another one no longer has anything to open.',
             [f'Open {name} on the target.',
              'Click through its links to other dashboards' + (f', starting with the widget {_quoted(widgets)}.'
                                                               if widgets else '.'),
              'Remove a link that goes nowhere, or point it at a dashboard that exists.'])))

    groups = list(dict.fromkeys(gap.ident for gap in gaps if gap.classification == 'target_binding'))
    if groups:
        one = len(groups) == 1
        out.append(Catch(
            'needs-group',
            'Needs a group on the target' if one else f'Needs {len(groups)} groups on the target',
            (f'One of its widgets shows the group {_quoted(groups)}, which is not in this export. The '
             'dashboard still moves, but that widget stays empty until the target has a group with '
             'the same name.') if one else
            (f'Its widgets show the groups {_quoted(groups)}, which are not in this export. The dashboard '
             'still moves, but those widgets stay empty until the target has groups with the same names.'),
            [('Group', group, 'Has to be on the target') for group in groups],
            ((f'Make sure the group {_quoted(groups)} exists on the target' if one
              else f'Make sure {len(groups)} groups exist on the target'),
             f'{name} has a widget that shows ' + ('this group' if one else 'each of these groups')
             + '. Until the target has a group of the same name, the widget stays empty.',
             ['In VCF Operations on the target, open Inventory, then Custom Groups.',
              (f'Look for a group named exactly {_quoted(groups)}.' if one
               else f'Look for groups named exactly {_quoted(groups)}.'),
              'If one is not there, create it. Or go back to the source, export the group as well, and move it too.'])))

    out.extend(_source_catches(name, gaps))
    out.extend(_file_catches(graph, name, gaps))

    if any(note.source_key == node.key for note in graph.ambiguous):
        out.append(Catch(
            'same-name', 'Shares a name with something else',
            'It uses something by name, and more than one thing in this export has that name. All of them '
            'are included, so nothing is lost; the bundle may hold one more than it needs.',
            listed=False))
    if any(note.source_key == node.key for note in graph.unhandled):
        out.append(Catch(
            'unread', 'Part of it could not be read',
            'Part of it is written in a way this app does not understand, so the app may have missed '
            'something it uses. It still moves. Check it on the target after import.',
            task=(f'Check {name} after import',
                  'This app could not read part of it, so something it uses may be missing from the bundle.',
                  [f'Open {name} on the target and compare it with the source.',
                   'If something is missing, export that as well on the source and move it too.']),
            listed=False))
    return out


def _things(gaps: Sequence[MissingEdge]) -> List[str]:
    """``the super metric "X"``, ``a symptom``: each thing once, worded to
    follow "It uses"."""
    out = []
    for gap in gaps:
        phrase = missing_phrase(gap)
        out.append(phrase[:-len(' it uses')] if phrase.endswith(' it uses') else phrase)
    return list(dict.fromkeys(out))


def _whose(thing: str, name: str) -> str:
    """A thing for a task title: one with no name of its own is said to be
    the one this object uses."""
    return thing if thing.startswith('the ') else f'{thing} that {name} uses'


def _source_catches(name: str, gaps: Sequence[MissingEdge]) -> List[Catch]:
    """What the source itself said about things the export does not hold.

    Three answers, each with what to do next. They replace "not in this
    export" only for an export this app downloaded, because only then was
    there a signed-in source to ask.
    """
    out: List[Catch] = []
    builtin = [gap for gap in gaps if gap.classification == 'source_builtin']
    if builtin:
        things = _things(builtin)
        one = len(things) == 1
        out.append(Catch(
            'built-in',
            'Uses something built in' if one else f'Uses {len(things)} built-in things',
            (f'It uses {listing(things)}. The source has '
             + ('it, and it is' if one else 'them, and they are')
             + ' not in the export because an export holds only content that someone made. '
             + ('It comes' if one else 'They come')
             + ' with VCF Operations itself or with a management pack (an add-on). Nothing is '
               'missing. The target has '
             + ('it' if one else 'them')
             + ' too if it runs the same version and the same management packs.'),
            [missing_thing(gap) + ('Built in on the source',) for gap in builtin],
            ((f'Check that the target has {_whose(things[0], name)}' if one
              else f'Check that the target has the {len(things)} built-in things {name} uses'),
             f'{name} uses ' + ('something that comes' if one else 'things that come')
             + ' with VCF Operations or a management pack, so the bundle does not carry '
             + ('it' if one else 'them') + '. The source was asked and has '
             + ('it' if one else 'them') + '.',
             [f'After the import, open {name} on the target.',
              'If it looks complete and works, tick this off.',
              (f'If something is empty or shows an error, the target does not have {listing(things)}. '
               'Open Administration, then Integrations, and install the same management packs the '
               'source has. If the source runs a newer VCF Operations than the target, that can be '
               'the reason too.')])))

    objects = list(dict.fromkeys(gap.ident for gap in gaps if gap.classification == 'source_object'))
    if objects:
        one = len(objects) == 1
        out.append(Catch(
            're-pin',
            'Shows one particular object' if one else f'Shows {len(objects)} particular objects',
            (f'One of its widgets is fixed to {_quoted(objects)}. The source says that is an object it '
             'watches, not content, and objects are not moved. The dashboard still moves; that widget '
             'stays empty until you point it at an object on the target.') if one else
            (f'Its widgets are fixed to {_quoted(objects)}. The source says those are objects it watches, '
             'not content, and objects are not moved. The dashboard still moves; those widgets stay '
             'empty until you point them at objects on the target.'),
            [('Object', obj, 'An object on the source, not content') for obj in objects],
            ((f'Point a widget on {name} at {_quoted(objects)} again' if one
              else f'Point {len(objects)} widgets on {name} at their objects again'),
             'A widget fixed to one object keeps looking for that same object. On the target it finds '
             'it only if there is an object of the same kind with the same name.',
             [f'Open {name} on the target.',
              (f'Find the widget that showed {_quoted(objects)} on the source. If it is empty, choose '
               'Edit on the widget.' if one else
               f'Find the widgets that showed {_quoted(objects)} on the source. For each one that is '
               'empty, choose Edit on the widget.'),
              'Pick the matching object on the target from the list, then save.'])))

    needed = [gap for gap in gaps if gap.classification == 'source_profile']
    if needed:
        things = _things(needed)
        one = len(things) == 1
        out.append(Catch(
            'profile-needed',
            'Needs a capacity profile on the target' if one
            else f'Needs {len(things)} capacity profiles on the target',
            (f'It uses {listing(things)}. The source has '
             + ('that profile' if one else 'those profiles')
             + ', and the export does not hold ' + ('it' if one else 'them')
             + '. The dashboard still moves; the widgets that show how many more machines of that '
               'size would fit stay empty until the target has '
             + ('a profile like it' if one else 'profiles like them') + '.'),
            [missing_thing(gap) + ('On the source, not in the export',) for gap in needed],
            ((f'Make sure the target has {_whose(things[0], name)}' if one
              else f'Make sure the target has the {len(things)} capacity profiles {name} uses'),
             f'{name} uses ' + ('a capacity profile' if one else 'capacity profiles')
             + ' that the source has and the bundle does not carry.',
             ['On the source, open the Operations menu, then Configurations, then Custom Profiles, '
              f'and note the sizes of {listing(things)}.',
              'On the target, open the same page. If a profile of that name is not there, create it '
              'with the same sizes.',
              'Switch it on in the policy your objects use: Policy Definition, Edit, Capacity, the kind '
              'of object, Custom Profile.',
              f'Open {name} on the target. If the capacity widget is still empty, choose Edit on it '
              'and pick the profile again.'])))

    gone = [gap for gap in gaps if gap.classification == 'source_gone']
    if gone:
        things = _things(gone)
        one = len(things) == 1
        out.append(Catch(
            'gone-on-source',
            'Uses something deleted on the source' if one
            else f'Uses {len(things)} things deleted on the source',
            (f'It uses {listing(things)}, and the source does not have '
             + ('it' if one else 'them')
             + ' any more. So this part is already broken on the source, and no export can carry what '
               'is not there. It still moves, and arrives the same way.'),
            [missing_thing(gap) + ('Deleted on the source',) for gap in gone],
            (f'Repair {name}, or accept the gap',
             f'{name} uses ' + ('something' if one else 'things') + ' the source no longer has, so part '
             'of it is already broken there and arrives broken.',
             [f'Open {name} on the target and find what is empty or shows an error.',
              'Remove that part, or edit it to use something that exists.',
              'To fix it for good, repair it on the source first, then export and move it again.'])))
    return out


def _file_catches(graph: Graph, name: str, gaps: Sequence[MissingEdge]) -> List[Catch]:
    """Custom profiles and files a bundle does not hold, without stopping it."""
    out: List[Catch] = []
    profiles = [gap for gap in gaps if gap.classification == 'profile_not_carried']
    if profiles:
        widgets = list(dict.fromkeys(w for w in (_via_widget(gap.via, ' capacity profile')
                                                 for gap in profiles) if w))
        where = (f'Its widget {_quoted(widgets)} shows' if len(widgets) == 1 else
                 f'Its widgets {_quoted(widgets)} show' if widgets else 'It shows')
        has = bool(graph.counts().get('customprofile'))
        out.append(Catch(
            'profile-check',
            'Uses a capacity profile to check',
            (f'{where} how many more machines of a set size would fit, using a profile that is not one '
             'of the custom profiles in this export. '
             + ('Most likely it is one that comes with VCF Operations, such as Average, and nothing '
                'needs doing. It can also be a custom profile that was deleted on the source.' if has else
                'This export holds no custom profiles, so the app cannot tell a profile that comes with '
                'VCF Operations, such as Average, from a custom one that was left out of the export.')
             + ' The dashboard still moves.'),
            [('Custom profile', 'A capacity profile it uses', 'Not a custom profile in this export')
             for _gap in profiles[:1]],
            (f'Check the capacity numbers on {name}',
             'It uses a capacity profile that the bundle does not carry. If that profile comes with VCF '
             'Operations the target has it already; if it was a custom one, the widget stays empty.',
             [f'After the import, open {name} on the target.',
              (f'Look at the widget {_quoted(widgets)}.' if len(widgets) == 1 else
               f'Look at the widgets {_quoted(widgets)}.' if widgets else
               'Look at the widgets that show remaining capacity.'),
              'If it shows a number, tick this off.',
              'If it is empty, a custom profile is missing. On the source, open the Operations menu, then '
              'Configurations, then Custom Profiles, and note its sizes. Create the same profile on the '
              'target, switch it on in the policy your objects use, then edit the widget and pick it.'])))

    configs = [gap for gap in gaps if gap.classification == 'config_not_carried']
    if configs:
        files = list(dict.fromkeys(gap.ident.split('/', 1)[-1] for gap in configs))
        one = len(files) == 1
        widgets = list(dict.fromkeys(w for w in (_via_widget(gap.via, ' metric configuration')
                                                 for gap in configs) if w))
        which = (f'the widget {_quoted(widgets)}' if len(widgets) == 1 else
                 f'the widgets {_quoted(widgets)}' if widgets else 'the widget that shows nothing')
        repair = ('choose Edit, and under Output Data pick the metrics by hand or choose another metric '
                  'configuration.')
        if graph.counts().get('configfile'):
            out.append(Catch(
                'config-gone',
                'One widget may show nothing' if one else f'{len(files)} widgets may show nothing',
                (f'A widget takes its list of metrics from the configuration file {_quoted(files)}, and '
                 'this export holds the source’s configuration files without that one. So it is most '
                 'likely already missing on the source, with the widget showing nothing there either.') if one else
                (f'Widgets take their lists of metrics from the configuration files {_quoted(files)}, and '
                 'this export holds the source’s configuration files without those. So they are most '
                 'likely already missing on the source, with the widgets showing nothing there either.'),
                [('Configuration file', item, 'Not among the exported files') for item in files],
                (f'Check the widgets on {name}',
                 'A widget on it reads a configuration file that the source appears not to have any more.',
                 [f'Open {name} on the target.', f'Find {which}. If it shows nothing, ' + repair])))
        else:
            out.append(Catch(
                'config-unknown',
                'Uses a configuration file to check' if one else f'Uses {len(files)} configuration files to check',
                (f'A widget takes its list of metrics from the configuration file {_quoted(files)}. '
                 'This export holds no configuration files, so the app cannot tell whether that is one '
                 'every VCF Operations has or one someone made on the source. The dashboard still '
                 'moves. To bring the file along, make the export again with configuration files '
                 'ticked, or let the app fetch the export for you.') if one else
                (f'Widgets take their lists of metrics from the configuration files {_quoted(files)}. '
                 'This export holds no configuration files, so the app cannot tell whether those are '
                 'ones every VCF Operations has or ones someone made on the source. The dashboard '
                 'still moves. To bring the files along, make the export again with configuration '
                 'files ticked, or let the app fetch the export for you.'),
                [('Configuration file', item, 'No configuration files in this export') for item in files],
                (f'Check the widgets on {name}',
                 'A widget on it reads a configuration file that is not in the bundle. If the target '
                 'has a file of the same name the widget works; if not, it shows nothing.',
                 [f'After the import, open {name} on the target.',
                  f'Find {which}. If it shows its metrics, tick this off.',
                  ('If it shows nothing, the target does not have the configuration file '
                   f'{_quoted(files)}. Export it from the source (tick configuration files when you '
                   'export) and import it, or ' + repair)])))

    texts = list(dict.fromkeys(gap.ident for gap in gaps if gap.classification == 'manual_file'))
    if texts:
        one = len(texts) == 1
        out.append(Catch(
            'text-file',
            'Shows a text file you copy by hand' if one else f'Shows {len(texts)} text files you copy by hand',
            (f'A text widget on it shows the file {_quoted(texts)}, which is kept on the source and is '
             'not part of an export. The dashboard still moves; that widget is empty until the target '
             'has the same file.') if one else
            (f'Text widgets on it show the files {_quoted(texts)}, which are kept on the source and are '
             'not part of an export. The dashboard still moves; those widgets are empty until the '
             'target has the same files.'),
            [('Text file', item, 'Not part of an export') for item in texts],
            ((f'Copy the text file {_quoted(texts)} to the target' if one
              else f'Copy {len(texts)} text files to the target'),
             f'A text widget on {name} shows ' + ('a file' if one else 'files')
             + ' kept on the source. An export does not carry ' + ('it' if one else 'them') + '.',
             ['On the source, open the Operations menu, then Configurations, then Configuration Files, '
              'and open Text Widget Content.',
              (f'Open {_quoted(texts)} and copy what is in it.' if one
               else f'Open each of {_quoted(texts)} and copy what is in it.'),
              'On the target, open the same page, add a file with the same name, paste, and save.',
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
