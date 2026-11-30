"""Reading a selection, and closing it over the dependency graph.

The spec: "selecting a dashboard pulls in its views and their super metrics".
A bundle whose documents reference objects it does not carry is the one
failure mode subsetting can introduce on its own, so closure is not optional
and not a warning: every selected node drags in everything the export knows
it depends on, and the result says which object was added and why.

A selection file is one line per object, ``#`` comments and blank lines
allowed. Three spellings, all case-insensitive on the identifier:

    6e8310ed-1753-45a4-aacc-7f1025c03d11        any object with that uuid
    view:6e8310ed-1753-45a4-aacc-7f1025c03d11   that kind only
    dashboard:<uuid>@<owner>                    one owner's copy

Custom groups and outbound settings carry no uuid on any corpus export, so
they are named the way the export names them
(``customgroup:Prod Clusters``, ``outboundsetting:StandardEmailPlugin/relay``).
A configuration file is named by where the export keeps it
(``configfile:reskndmetric/sampleScoreboard.xml``).

A line that matches nothing is refused: continuing would write a bundle
quietly missing what the admin asked for.

A build refuses missing dependencies the bundle may have been able to carry.
Inferred source-dangling views and dashboards and inert navigation widget
references are reported without blocking. Offline completeness is uncertain.

"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from vcfcf_migrator import hollow as _hollow
from vcfcf_migrator import runlog
from vcfcf_migrator.graph import (
    Graph,
    MissingEdge,
    Node,
    is_missing_dependency,
    human_missing_line,
    object_label,
    missing_reason,
    dashboard_supermetrics,
    dashboard_binding_lines,
    same_id_dashboard_lines,
)


class BadSelection(Exception):
    """A selection file that names something the export does not carry."""


class MissingDependency(Exception):
    """A closed selection that depends on content the export does not carry.

    Carries every missing dependency, so the caller can name all of them
    rather than the first: an admin fixing an export wants the whole list.
    ``lines`` is one readable line per dependency, the same line ``tree``
    prints for it.
    """

    def __init__(self, gaps: Sequence[MissingEdge], lines: Sequence[str]):
        self.gaps = list(gaps)
        self.lines = list(lines)
        super().__init__(
            f"the selection depends on {len(self.gaps)} "
            + ("object" if len(self.gaps) == 1 else "objects")
            + " this export does not carry, and a bundle without them would break on "
              "the target; export them as well, or leave out what depends on them")


@dataclass
class Addition:
    """One node pulled in by closure, and the node that needed it."""
    key: str
    reason: str


@dataclass
class Selection:
    keys: List[str] = field(default_factory=list)          # closed, in add order
    picked: List[str] = field(default_factory=list)        # what the file named
    added: List[Addition] = field(default_factory=list)    # what closure added
    missing: List[MissingEdge] = field(default_factory=list)
    # By-name references in the closure that several objects answer to, and
    # field values in a shape the tool does not read. The command that writes
    # the bundle has to say both, not only ``tree``.
    ambiguous: List[str] = field(default_factory=list)
    unhandled: List[str] = field(default_factory=list)
    lines: int = 0
    # Dashboards the source never finished loading that a "select everything"
    # left out. Naming one picks it anyway.
    left_out: List[str] = field(default_factory=list)

    def counts(self, graph: Graph) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for key in self.keys:
            node = graph.nodes.get(key)
            if node is not None:
                out[node.kind] = out.get(node.kind, 0) + 1
        return out

    def missing_dependencies(self) -> List[MissingEdge]:
        """The edges out of this selection a bundle would break without.
        Non-empty means a build is refused."""
        return [g for g in self.missing if is_missing_dependency(g)]

    def not_carried(self) -> List[MissingEdge]:
        """The edges out of this selection to content the tool never carries
        and every instance has anyway: said, and not in the way."""
        return [g for g in self.missing if not is_missing_dependency(g)]


def parse_selection_file(path) -> List[str]:
    """The non-comment, non-blank lines of a selection file."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        runlog.error("selection.unreadable", path=str(path), reason=str(e))
        raise BadSelection(f"cannot read selection file {path}: {e}") from e
    out = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            out.append(line)
    runlog.detail("selection.file_read", path=str(path), lines=len(out))
    return out


def match_line(graph: Graph, line: str) -> List[str]:
    """Every node key a selection line names; empty when it names nothing."""
    kind: Optional[str] = None
    ident = line
    if ":" in line:
        head, tail = line.split(":", 1)
        if head in {n.kind for n in graph.nodes.values()} or head in (
                "dashboard", "view", "supermetric", "customgroup", "symptom",
                "alert", "recommendation", "report", "notificationrule",
                "notificationtemplate", "outboundsetting", "customprofile", "configfile"):
            kind, ident = head, tail
    owner = ""
    if "@" in ident and (kind == "dashboard" or kind is None):
        ident, owner = ident.rsplit("@", 1)
    lowered = ident.lower()
    hits = []
    for node in graph.ordered():
        if kind is not None and node.kind != kind:
            continue
        if owner and node.owner != owner:
            continue
        if lowered in (node.ident.lower(), node.uuid.lower(), node.name.lower()):
            hits.append(node.key)
    return hits


def resolve(graph: Graph, lines: Sequence[str]) -> List[str]:
    """Turn selection lines into node keys, refusing the first line that
    names nothing. Refusing is the point: a bundle that quietly omits what
    the admin asked for is worse than no bundle."""
    keys: List[str] = []
    unknown: List[str] = []
    # A selection line is the admin naming content, the same as an identifier
    # typed on the command line, so the identifiers in it are allowed in the
    # log. Without this a refusal read "the selection names [excluded:id]",
    # which is the one line where the identifier is the whole point.
    for line in lines:
        runlog.content_id(line)
    for line in lines:
        hits = match_line(graph, line)
        if not hits:
            unknown.append(line)
            continue
        for key in hits:
            if key not in keys:
                keys.append(key)
    for line in lines:
        runlog.debug("selection.line", line=str(line),
                     matched=len(match_line(graph, line)))
    if unknown:
        runlog.warn("selection.refused", lines=list(unknown),
                    reason=runlog.prose("the selection names objects this export does not carry; "
                           "continuing would write a bundle quietly missing what was asked "
                           "for, so no bundle is written"))
        raise BadSelection(
            "the selection names " + ("objects" if len(unknown) > 1 else "an object")
            + " this export does not carry: " + ", ".join(unknown))
    runlog.detail("selection.resolved", lines=len(lines), keys=len(keys))
    return keys


def close(graph: Graph, keys: Sequence[str]) -> Selection:
    """Pull in everything the selected nodes depend on, recording why.

    Dependencies the export does not carry are collected here and said, in the
    log and in the report; the closure itself does not refuse, because the
    page shows a selection long before anything is built. Refusing is the
    build's job, through ``refuse_missing_dependencies``.
    """
    with runlog.phase("select", picked=len(keys)):
        return _close(graph, keys)


def _close(graph: Graph, keys: Sequence[str]) -> Selection:
    selection = Selection(picked=list(keys), lines=len(keys))
    for key in keys:
        node = graph.nodes.get(key)
        if node is not None:
            runlog.detail("closure.picked", kind=node.kind, uuid=node.uuid or "",
                          name=node.name, owner=node.owner or None,
                          member=node.member, reason=runlog.prose("named by the selection"))
    queue = deque(keys)
    queued = set(keys)
    seen = set()
    ordered = []
    gaps_by_source = {}
    for gap in graph.missing:
        gaps_by_source.setdefault(gap.source_key, []).append(gap)
    selected_gaps = set()
    while queue:
        key = queue.popleft()
        queued.discard(key)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(key)
        node = graph.nodes.get(key)
        if node is None:
            continue
        for target in graph.edges.get(key, []):
            if target in seen or target in queued:
                continue
            child = graph.nodes.get(target)
            if child is None:
                continue
            selection.added.append(Addition(
                target, f"{child.label()} added: required by {node.label()}"))
            runlog.detail("closure.added", kind=child.kind, uuid=child.uuid or "",
                          name=child.name, owner=child.owner or None,
                          member=child.member,
                          required_by_kind=node.kind, required_by_uuid=node.uuid or "",
                          required_by_name=node.name,
                          reason=runlog.prose("the selected object depends on it, so a bundle without "
                                 "it would point at an object it does not carry"))
            runlog.count("added_by_closure")
            queue.append(target)
            queued.add(target)
        for gap in gaps_by_source.get(key, ()):
            if gap not in selected_gaps:
                selection.missing.append(gap)
                selected_gaps.add(gap)
        # Matched on the node, not on the wording of a string built elsewhere.
        for note in graph.ambiguous:
            if note.source_key == key and note.text not in selection.ambiguous:
                selection.ambiguous.append(note.text)
        for note in graph.unhandled:
            if note.source_key == key and note.text not in selection.unhandled:
                selection.unhandled.append(note.text)
    selection.keys = ordered
    for gap in selection.missing:
        source = graph.nodes.get(gap.source_key)
        fields = dict(wants=gap.kind, ident=gap.ident, via=gap.via,
                      kind=source.kind if source else "", name=source.name if source else "",
                      uuid=(source.uuid or "") if source else "")
        if is_missing_dependency(gap):
            runlog.warn("closure.missing_dependency",
                        reason=runlog.prose(f"{missing_reason(gap)}; a build of this "
                                            "selection is refused while it depends on it"),
                        **fields)
        else:
            runlog.detail("closure.not_carried",
                          reason=runlog.prose(f"{missing_reason(gap)}, so it will be missing "
                                              "on import unless the target already has it"),
                          **fields)
    runlog.info("selection.closed", picked=len(selection.picked),
                carried=len(selection.keys), added=len(selection.added),
                counts=selection.counts(graph),
                missing_dependencies=len(selection.missing_dependencies()),
                not_carried=len(selection.not_carried()),
                ambiguous=len(selection.ambiguous), unhandled=len(selection.unhandled))
    return selection


def refuse_missing_dependencies(graph: Graph, selection: Selection, accepted=()) -> None:
    """Raise ``MissingDependency`` if a bundle of *selection* would break.

    The one gate between a closed selection and the writer, called by the
    command line and by the page alike. By default it refuses every missing
    dependency: a bundle that points at a view or a super metric it does not
    carry imports and then shows an empty widget or a metric that never
    computes, which is worse than no bundle.

    *accepted* is the one way past it, and it is never a blanket switch: it
    is the exact dependencies a person has said, one decision at a time on
    the review step, already exist on the target (issue 64: an export never
    carries some of the definitions that come with the product, and nothing
    in an export says which). Anything not in it still refuses. The command
    line passes nothing, so it refuses as it always has.

    Every refusal is logged with every dependency it names, and so is every
    dependency that was let through.
    """
    accepted = set(accepted)
    for gap in selection.missing_dependencies():
        if gap in accepted:
            source = graph.nodes.get(gap.source_key)
            runlog.warn("build.missing_dependency_accepted", wants=gap.kind, ident=gap.ident,
                        via=gap.via, kind=source.kind if source else "",
                        name=source.name if source else "",
                        uuid=(source.uuid or "") if source else "",
                        reason=runlog.prose("the person confirmed on the review step that this "
                                            "already exists on the target, so the bundle is "
                                            "written without it"))
    gaps = [gap for gap in selection.missing_dependencies() if gap not in accepted]
    if not gaps:
        return
    lines = [human_missing_line(graph, gap) for gap in gaps]
    for gap in gaps:
        source = graph.nodes.get(gap.source_key)
        runlog.error("build.missing_dependency", wants=gap.kind, ident=gap.ident,
                     via=gap.via, kind=source.kind if source else "",
                     name=source.name if source else "",
                     uuid=(source.uuid or "") if source else "",
                     owner=(source.owner or None) if source else None,
                     reason=missing_reason(gap))
    runlog.error("build.refused", missing_dependencies=len(gaps),
                 wants=[f"{gap.kind}:{gap.ident}" for gap in gaps],
                 carried=len(selection.keys),
                 reason=runlog.prose("the selection depends on content this export does not "
                                     "carry; a bundle without it breaks on the target, so no "
                                     "bundle is written and nothing overrides this"))
    raise MissingDependency(gaps, lines)


def select_all(graph: Graph, include_unfinished: bool = False) -> Selection:
    """Every node in the export. Closure is a no-op but still runs, so the
    select-all path and the subset path write bundles the same way.

    A dashboard the source never finished loading is left out unless asked
    for: its references are unknown and a bundle carrying it cannot work on
    the target. Naming it in a selection file still picks it, and so does a
    finished dashboard that navigates to it: that one is carried, not left out.
    """
    nodes = graph.ordered()
    skipped = [] if include_unfinished else [n.key for n in nodes if n.hollow]
    selection = close(graph, [n.key for n in nodes if n.key not in skipped])
    selection.left_out = [k for k in skipped if k not in selection.keys]
    if selection.left_out:
        runlog.info("selection.left_out", items=len(selection.left_out),
                    reason=runlog.prose("dashboards the source never finished loading are left out of "
                                        "a select-everything unless they are named"))
    return selection


def hollow_selected(graph: Graph, selection: Selection) -> List[Node]:
    """The carried dashboards the source never finished loading, whether
    picked by name or pulled in by something that points at them."""
    return [graph.nodes[k] for k in selection.keys if k in graph.nodes and graph.nodes[k].hollow]


def hollow_lines(graph: Graph, selection: Selection) -> List[str]:
    """What a person is told about unfinished dashboards in this selection."""
    lines: List[str] = []
    left_out = [graph.nodes[k] for k in selection.left_out if k in graph.nodes]
    if left_out:
        lines.append(f"Left out: {_hollow.summary_line(len(left_out))}, "
                     + ", ".join(dict.fromkeys(object_label(graph, n) for n in left_out))
                     + ". Select one by name to include it anyway.")
    carried = hollow_selected(graph, selection)
    if carried:
        lines.append(f"Warning: {_hollow.summary_line(len(carried))} "
                     + ("is" if len(carried) == 1 else "are") + " in this selection. "
                     + _hollow.NOT_TRUSTED)
        for node in carried:
            lines.append(f"  {object_label(graph, node)}: "
                         + " ".join(_hollow.detail_lines(node.import_attempts, node.waiting_on)))
    return lines




def content_kind_label(kind: str) -> str:
    return {'customgroup': 'custom groups', 'supermetric': 'super metrics',
            'notificationrule': 'notification rules', 'notificationtemplate': 'notification templates',
            'outboundsetting': 'outbound settings', 'dashboard': 'dashboards', 'view': 'views',
            'symptom': 'symptoms', 'alert': 'alerts', 'report': 'reports',
            'recommendation': 'recommendations', 'customprofile': 'custom profiles',
            'configfile': 'configuration files'}.get(kind, kind)

def ownership_messages(graph: Graph, selection: Selection, target_user='admin', keep_ownership=False):
    dashboards = [graph.nodes[k] for k in selection.keys
                  if graph.nodes[k].kind == 'dashboard' and graph.nodes[k].owner]
    if not dashboards:
        return []
    names = ', '.join(dict.fromkeys(object_label(graph, n) for n in dashboards))
    if keep_ownership:
        owners = ', '.join(dict.fromkeys(graph.owner_names.get(n.owner, 'Unknown owner') for n in dashboards))
        lines = [f'The bundle will keep source owners: {owners}.',
                 f'These dashboards will be skipped unless the same users and directories exist on the target: {names}.']
    else:
        label = 'local admin' if target_user == 'admin' else target_user
        lines = [f'Dashboard ownership will map to {label} on the target.']
        if target_user != 'admin':
            lines.append(f'These dashboards will be skipped unless the exact user {target_user} exists on the target: {names}.')
    directory = [object_label(graph, n) for n in dashboards if n.owner in graph.directory_owners]
    if directory:
        lines.append('Directory-owned dashboards: ' + ', '.join(dict.fromkeys(directory)) + '.')
    elif not graph.ownership_source_known:
        lines.append('Ownership source could not be determined from the export.')
    shared = [object_label(graph, n) for n in dashboards if (n.owner, n.ident) in graph.directory_shared_dashboards]
    if shared and not keep_ownership:
        lines.append('Directory sharing will be removed for: ' + ', '.join(dict.fromkeys(shared))
                     + '. Set sharing on the target.')
    absent = [object_label(graph, n) for n in dashboards
              if (n.owner, n.ident) not in graph.locally_shared_dashboards
              and not (keep_ownership and (n.owner, n.ident) in graph.directory_shared_dashboards)]
    if absent:
        lines.append('No sharing will remain for: ' + ', '.join(dict.fromkeys(absent))
                     + '. These dashboards will be private; set sharing on the target.')
    return lines


def human_warnings(graph: Graph, notes, kind: str):
    """Summarize graph notes without leaking internal fields or identifiers."""
    available = graph.ambiguous if kind == 'ambiguous' else graph.unhandled
    for text in notes:
        note = next((n for n in available if n.text == text), None)
        node = graph.nodes.get(note.source_key) if note else None
        name = object_label(graph, node) if node else 'Selected content'
        if kind == 'ambiguous':
            yield f'{name}: several items share a referenced name; all are included.'
        else:
            yield f'{name}: some references could not be read. Check the source before import.'

def render(graph: Graph, selection: Selection, target_user='admin', keep_ownership=False,
           accepted=()) -> str:
    lines = [f"Selected: {len(selection.picked)}; included with dependencies: {len(selection.keys)}"]
    dashboards = [graph.nodes[k] for k in selection.keys if graph.nodes[k].kind == "dashboard"]
    lines.extend(ownership_messages(graph, selection, target_user, keep_ownership))
    from vcfcf_migrator.bundle import merge_preview
    refusals, merge_notes = merge_preview(graph, selection, keep_ownership)
    lines.extend(merge_notes)
    for line in same_id_dashboard_lines(graph, selection.keys, keep_ownership):
        lines.append(line + ". The build is refused until only one is selected.")
    for line in refusals:
        lines.append(line + ". The build is refused until the selection changes.")
    lines.extend(hollow_lines(graph, selection))
    counts = selection.counts(graph)
    if counts:
        lines.append("Included: " + ", ".join(f"{content_kind_label(k)}: {v}" for k, v in sorted(counts.items())))
    for node in dashboards:
        count = len(dashboard_supermetrics(graph, node.key))
        if count:
            noun = 'super metric' if count == 1 else 'super metrics'
            lines.append(f"{object_label(graph, node)} uses {count} {noun} that must be enabled in a policy on the target.")
    for node in dashboards:
        binding_lines = dashboard_binding_lines(graph, node.key)
        if binding_lines:
            lines.append(f"Target requirements for dashboard {object_label(graph, node)}:")
            lines.extend('  ' + line for line in binding_lines)
    selected_profiles = [object_label(graph, graph.nodes[k]) for k in selection.keys
                         if graph.nodes[k].kind == 'customprofile']
    if selected_profiles:
        lines.append('Switch on these custom profiles in a policy on the target: '
                     + ', '.join(selected_profiles)
                     + '. A custom profile does nothing until a policy uses it.')
    selected_metrics = [object_label(graph, graph.nodes[k]) for k in selection.keys if graph.nodes[k].kind == 'supermetric']
    if selected_metrics:
        lines.append('Enable these super metrics in a policy on the target: ' + ', '.join(selected_metrics)
                     + '. Source policy information may be incomplete; verify it on the source.')
    if selection.added:
        lines.append(f"Automatically included: {len(selection.added)}")
        for add in selection.added:
            lines.append(f"  {object_label(graph, graph.nodes[add.key])} was included automatically")
    if selection.ambiguous:
        lines.append(f"references by name that several objects answer to: "
                     f"{len(selection.ambiguous)}")
        for note in human_warnings(graph, selection.ambiguous, 'ambiguous'):
            lines.append(f"  {note}")
    if selection.unhandled:
        lines.append(f"field values in a shape this tool does not read: "
                     f"{len(selection.unhandled)}")
        for note in human_warnings(graph, selection.unhandled, 'unhandled'):
            lines.append(f"  {note}")
    accepted = set(accepted)
    blocking = [gap for gap in selection.missing_dependencies() if gap not in accepted]
    if blocking:
        lines.append(f"missing dependencies: {len(blocking)}; a build of this selection "
                     "is refused until the export carries them")
        for gap in blocking:
            lines.append("  " + human_missing_line(graph, gap))
    confirmed = [gap for gap in selection.missing_dependencies() if gap in accepted]
    if confirmed:
        lines.append(f"missing dependencies kept in by decision: {len(confirmed)}; the person "
                     "confirmed each already exists on the target")
        for gap in confirmed:
            lines.append("  " + human_missing_line(graph, gap))
    not_carried = selection.not_carried()
    if not_carried:
        lines.append(f"References to check: {len(not_carried)}")
        for gap in not_carried:
            lines.append(f"  {human_missing_line(graph, gap)}")
    return "\n".join(lines) + "\n"


def _gap_dict(gap: MissingEdge) -> dict:
    return {"source": gap.source_key, "kind": gap.kind, "ident": gap.ident, "via": gap.via,
            "missing_dependency": is_missing_dependency(gap), "classification": gap.classification,
            "reason": str(missing_reason(gap))}


def as_dict(graph: Graph, selection: Selection) -> dict:
    return {
        "picked": list(selection.picked),
        "dashboard_requirements": {k: dashboard_binding_lines(graph, k) for k in selection.keys
                                   if graph.nodes[k].kind == 'dashboard'
                                   and dashboard_binding_lines(graph, k)},
        "keys": list(selection.keys),
        "dashboards_not_finished_on_source": [k for k in selection.keys if graph.nodes[k].hollow],
        "left_out": list(selection.left_out),
        "counts": selection.counts(graph),
        "added": [{"key": a.key, "reason": a.reason} for a in selection.added],
        "ambiguous": list(selection.ambiguous),
        "unhandled_shapes": list(selection.unhandled),
        "missing": [_gap_dict(m) for m in selection.missing],
        "missing_dependencies": [_gap_dict(m) for m in selection.missing_dependencies()],
        "not_carried": [_gap_dict(m) for m in selection.not_carried()],
    }


def selected_nodes(graph: Graph, selection: Selection) -> List[Node]:
    return [graph.nodes[k] for k in selection.keys if k in graph.nodes]
