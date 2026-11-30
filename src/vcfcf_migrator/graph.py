"""The dependency graph over an export's own documents.

**References are read from the parsed document, never with a regex over its
text.** That is a correctness rule, not a style one. The same reference can be
written in several shapes: a widget's scope is an object in one widget and a
list of objects in the next, a notification rule writes that same scope under
another key, an 8.x formula names a super metric where a 9.x one gives its
uuid. A regex matches one shape and says nothing about the others, which is
how three sibling shapes were missed one review round after another. Walking
the parsed structure over a field whose shapes have been enumerated cannot
miss a sibling shape: it either handles it or shows up as one you have not
handled. Two regexes remain, both matching inside a single *value*: the
metric-key spelling ``Super Metric|sm_<uuid>`` and, through
``vcfcf_core.supermetrics.crossref``, the by-name ``@supermetric:"<Name>"``.

An export writes a reference by uuid or by name, and by name is not a
fallback: an export gives custom groups no uuid at all, so everything that
reaches one reaches it by name.

The edges, with how the export writes each:

============================  =============  =====================================
From and to                   Spelling       Where it is read
============================  =============  =====================================
dashboard to view             uuid           widget ``config.viewDefinitionId``
dashboard to supermetric      uuid and name  any string in the widget subtree
dashboard to customgroup      name           widget scope, ``entryKeys.resource``
dashboard to dashboard        uuid           ``dashboardNavigations`` target ``id``
view to supermetric           uuid and name  any attribute or text value
supermetric to supermetric    uuid and name  the ``formula`` field
symptom to supermetric        uuid and name  any attribute or text value
alert to symptom              uuid           ``<SymptomSet ref>``, ``<Symptom ref>``
alert to recommendation       uuid           ``<Recommendation ref>``
customgroup to customgroup    name           membership ``RelationshipRule``
customgroup to policy         uuid           ``policy``, always reported missing
notificationrule to alert     uuid           condition ``AlertDefinitionID``
notificationrule to group     name           condition ``ResourceID``, any shape
notificationrule to outbound  name           rule ``PluginID``
notificationrule to template  name           ``ruleNameToTemplateNameMap``
report to view, dashboard     uuid           section ``ContentKey``
dashboard to customprofile    uuid           a metric key in the widget subtree
view to customprofile         uuid           column ``attributeKey``
dashboard to configfile       file name      widget ``config.resInteractionMode``
configfile to supermetric     uuid and name  a metric configuration's ``attrkey``
configfile to customprofile   uuid           a metric configuration's ``attrkey``
============================  =============  =====================================

The last three were added from real exports. A custom profile is addressed
through its capacity metric, ``Profiles|capacityRemainingProfile_<uuid>``: a
widget writes it in ``metricKey`` and a view in a column's ``attributeKey``,
and the uuid is the profile's ``profileId`` in ``customprofiles.xml``. A
widget names its metric configuration file in ``config.resInteractionMode``,
by file name without the extension, and the file is
``reskndmetric/<name>.xml``. A Text Display widget's ``config.locationFile``
is read too, but no export on hand sets it or carries the file it would name,
so it is reported for the person to carry by hand and never resolved.

Seven are named in the spec's scope section. The rest are here because the
corpus carries them, and leaving one out lets a closed selection still produce
a bundle referencing something it does not carry, which is the one failure
mode subsetting can introduce on its own.

Three deliberate exclusions, each a decision rather than an oversight:

* **Prose.** ``PROSE_KEYS`` is skipped for every kind, not only for super
  metrics: these exports quote another object's uuid in a description
  ("Companion to X (UUID ...)"), and reading that as a reference puts
  something in the report that tells an admin what will break which will not.
  Super metrics are stricter still and are read from ``formula`` alone,
  because the wire format gives them exactly one field a reference can live
  in.
* **Optional by-name values.** A membership rule value or a resource scope
  that names no object here is not a missing dependency: most of them name
  ordinary resources. A miss is silent; only ``policy`` is always reported,
  because ``policies.xml`` is a member this tool never carries.
* **A resource kind that is present and is not a Container** is positive
  evidence the binding is an ordinary resource, so it is skipped. Absent is
  not evidence either way, because two of the three corpus shapes never carry
  one.

The library's walker (``vcfcf_core.common.dep_walker``) resolves factory YAML
models by name within a project scope; an export has no projects, so the
scope-based tie-break does not apply and a name several objects answer to
carries every match instead (see ``_resolve_index``).

A node is identified by ``kind:ident``. ``ident`` is the uuid where the
export carries one; custom groups and outbound settings carry none, so their
identity is the name (and ``<pluginType>/<pluginName>``) the export gives
them. Dashboards get ``@<owner>`` appended, because the same dashboard uuid
appears under two owners on a real export and each copy is its own document.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from vcfcf_core.supermetrics.crossref import crossref_names

from vcfcf_migrator import containers as _containers
from vcfcf_migrator import runlog
from vcfcf_migrator import navigation
from vcfcf_migrator import hollow as _hollow
from vcfcf_migrator.containers import Container

# The only regexes left, and both match inside a *value*, never across a
# document. ``Super Metric|sm_<uuid>`` is a metric key, and a metric key is a
# string; scanning a whole document for it is what let a reference written in a
# sibling shape slip past three times running.
SM_REF_RE = re.compile(r"sm_([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                       r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")
# The capacity metric a custom profile produces. A metric key again, so matched
# inside a value and nowhere else.
PROFILE_REF_RE = re.compile(r"Profiles\|capacityRemainingProfile_([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-"
                            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")
# Where a widget's metric configuration file lives in an export.
METRIC_CONFIG_FOLDER = "reskndmetric"

# Fields that hold prose, not references. These exports quote another object's
# uuid in a description ("Companion to X (UUID ...)"), and reading that as a
# reference puts something in the report that tells an admin what will break
# on import which will not break. Applied to every kind, not only to super
# metrics, so the exclusion is one rule rather than a special case.
PROSE_KEYS = {"description"}

# What a widget's scope is called, in each shape the corpus writes it in. The
# object shape says ``resourceName``; the list shape says ``name``. Reading
# both from the parsed structure is the point: a new sibling shape lands in
# one of these two spellings or is visible as an unhandled shape, where a
# regex for one of them silently matched nothing.
RESOURCE_NAME_KEYS = ("resourceName", "name")

# Only a RelationshipRule names another custom group. A ResourceNameRule or a
# StringMetricPropertyRule carries values like "template", "vms" or "group",
# and taking those as group names would pull a group named any of them into a
# bundle that does not depend on it.
GROUP_RULE_TYPE = "RelationshipRule"

KIND_ORDER = [
    "dashboard", "view", "supermetric", "customgroup", "symptom", "alert",
    "recommendation", "report", "notificationrule", "notificationtemplate",
    "outboundsetting", "customprofile", "configfile",
]


@dataclass(frozen=True)
class Ref:
    """One edge out of a node: what it points at, and where it was found.

    ``optional`` marks a reference whose target is only *sometimes* an object
    in the export. A custom group's membership rule names resources, most of
    which are ordinary VMs; a widget binds to a resource that may or may not
    be a group. Failing to resolve one of those is normal and must not be
    reported as a missing dependency, or the report that tells an admin what
    will break on import fills up with things that will not.
    """
    kind: str
    ident: str
    via: str
    optional: bool = False
    uuid_only: bool = False


@dataclass
class Node:
    kind: str
    ident: str
    name: str
    uuid: str
    member: str
    index: int
    owner: str = ""
    stock_or_derived: bool = False
    refs: List[Ref] = field(default_factory=list)
    description: str = ''
    modified: str = ''
    # A dashboard the source never finished loading: its references are
    # unknown, not absent.
    hollow: bool = False
    import_attempts: int = 0
    waiting_on: List[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        if self.kind == "dashboard" and self.owner:
            return f"{self.kind}:{self.ident}@{self.owner}"
        return f"{self.kind}:{self.ident}"

    def label(self) -> str:
        """Kind, name, uuid and, for a dashboard, the owner whose copy this is.

        Custom groups and outbound settings carry no uuid on any corpus
        export, so for those the name is the identity and there is no bracket
        to print. The owner is part of the label rather than something each
        caller appends, so a note about one of two same-uuid copies stays
        distinct from a note about the other wherever it is printed.
        """
        return (f"{self.kind} {self.name}"
                + (f" [{self.uuid}]" if self.uuid else "")
                + (f" owner {self.owner}" if self.owner else ""))

    def as_dict(self) -> dict:
        return {
            "key": self.key, "kind": self.kind, "name": self.name,
            "uuid": self.uuid, "ident": self.ident, "member": self.member,
            "owner": self.owner or None, "stock_or_derived": self.stock_or_derived,
            "not_finished_on_source": self.hollow,
            "waiting_on": list(self.waiting_on),
            "refs": [{"kind": r.kind, "ident": r.ident, "via": r.via} for r in self.refs],
        }


@dataclass
class Note:
    """Something the admin is told, attributed to the node that caused it.

    Two channels use this. An *ambiguity* is a by-name reference several
    different objects answer to. An *unhandled shape* is a field whose value is
    a shape this tool has never seen, which is the one thing a structural walk
    must not do silently: the whole reason for walking the parsed document
    rather than matching its text is that a shape nobody enumerated announces
    itself instead of resolving to nothing.
    """
    source_key: str
    text: str


@dataclass(frozen=True)
class MissingEdge:
    """An unresolved reference and its classification.

    The classification is worked out from the export alone, and replaced by
    the source's own answer when the export was downloaded and the source was
    asked (``apply_source_answers``): ``source_builtin``, ``source_object`` or
    ``source_gone``. *name* is what the source calls the thing, when it said.
    """
    source_key: str
    kind: str
    ident: str
    via: str
    classification: str = 'blocking'
    name: str = ''


@dataclass
class Graph:
    nodes: Dict[str, Node] = field(default_factory=dict)
    containers: List[Container] = field(default_factory=list)
    unknown_members: List[str] = field(default_factory=list)
    directory_owners: set = field(default_factory=set)
    owner_names: Dict[str, str] = field(default_factory=dict)
    _label_cache: Dict[str, str] = field(default_factory=dict, repr=False)
    _label_cache_size: int = field(default=-1, repr=False)
    _missing_index: Dict[str, list] = field(default_factory=dict, repr=False)
    _missing_index_size: int = field(default=-1, repr=False)
    directory_shared_dashboards: set = field(default_factory=set)
    locally_shared_dashboards: set = field(default_factory=set)
    # (owner, dashboard id) -> [(group name, is a directory group)], in the
    # order the sharing file lists them, so a screen can say who a dashboard
    # is shared with rather than only that it is.
    dashboard_shares: Dict[tuple, List[tuple]] = field(default_factory=dict)
    ownership_source_known: bool = False
    policy_names: Dict[str, str] = field(default_factory=dict)
    metric_policies: Dict[str, List[str]] = field(default_factory=dict)
    metric_kinds: Dict[str, List[str]] = field(default_factory=dict)
    policy_data_available: bool = False
    policy_file_present: bool = False
    # custom profile id -> [(source policy id, the kind of object it is used for)]
    profile_policies: Dict[str, List[tuple]] = field(default_factory=dict)
    # Kinds whose member is in the export with the count the manifest gives.
    complete_types: set = field(default_factory=set)
    # What the source said about references the export does not satisfy:
    # how many were asked about, and whether the asking stopped early.
    source_asked: int = 0
    source_unanswered: int = 0
    dashboard_bindings: Dict[str, List[dict]] = field(default_factory=dict)
    missing: List[MissingEdge] = field(default_factory=list)
    # By-name references that several different objects answer to; every match
    # is carried, and the admin is told rather than left to find out.
    ambiguous: List[Note] = field(default_factory=list)
    # Field values in a shape this tool does not handle. Never silent.
    unhandled: List[Note] = field(default_factory=list)
    # node key -> resolved target keys, in the order the references appear
    edges: Dict[str, List[str]] = field(default_factory=dict)

    def hollow_dashboards(self) -> List[Node]:
        """Dashboards the source never finished loading, in listing order."""
        return [n for n in self.ordered() if n.hollow]

    def by_kind(self, kind: str) -> List[Node]:
        return [n for n in self.ordered() if n.kind == kind]

    def ordered(self) -> List[Node]:
        def key(node: Node):
            rank = KIND_ORDER.index(node.kind) if node.kind in KIND_ORDER else len(KIND_ORDER)
            return (rank, node.name.lower(), node.ident, node.owner)
        return sorted(self.nodes.values(), key=key)

    def counts(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for node in self.nodes.values():
            out[node.kind] = out.get(node.kind, 0) + 1
        return out

    def roots(self) -> List[Node]:
        """Nodes nothing in the export points at: the top of the printed tree."""
        pointed_at = {t for targets in self.edges.values() for t in targets}
        return [n for n in self.ordered() if n.key not in pointed_at]

    def missing_for(self, key: str) -> List[MissingEdge]:
        # Indexed once per length of the list: a screen asks this for every
        # row, and scanning the whole list each time is quadratic.
        if self._missing_index_size != len(self.missing):
            index: Dict[str, List[MissingEdge]] = {}
            for gap in self.missing:
                index.setdefault(gap.source_key, []).append(gap)
            self._missing_index, self._missing_index_size = index, len(self.missing)
        return list(self._missing_index.get(key, ()))

    def notes_for(self, key: str) -> List[Note]:
        return [n for n in self.ambiguous + self.unhandled if n.source_key == key]




def object_label(graph: Graph, node: Node) -> str:
    """One consistent human label, adding details only to distinguish peers."""
    if graph._label_cache_size != len(graph.nodes):
        groups = {}
        for item in graph.nodes.values():
            groups.setdefault((item.kind, item.name), []).append(item)
        labels = {}
        for peers in groups.values():
            if len(peers) == 1:
                labels[peers[0].key] = peers[0].name
                continue
            # Copies of one dashboard under several owners are told apart by
            # whose copy each is; different objects that merely share a name
            # are told apart by owner.
            copies = len({item.ident for item in peers}) == 1 and all(item.owner for item in peers)

            def whose(item):
                owner = graph.owner_names.get(item.owner, 'Unknown owner')
                return f"{owner}'s copy" if copies else f"owner {owner}"
            details = {item.key: ([whose(item)] if item.owner else []) for item in peers}
            def signature(item):
                return tuple(details[item.key])
            for field_name in ('modified', 'description'):
                partitions = {}
                for item in peers:
                    partitions.setdefault(signature(item), []).append(item)
                for same in partitions.values():
                    values = {getattr(item, field_name) for item in same}
                    if len(same) > 1 and len(values) > 1 and any(values):
                        for item in same:
                            details[item.key].append(getattr(item, field_name) or 'not recorded')
            partitions = {}
            for item in peers:
                partitions.setdefault(signature(item), []).append(item)
            for same in partitions.values():
                if len(same) < 2:
                    continue
                ids = [item.uuid or item.ident for item in same]
                width = 4
                while width < max(map(len, ids), default=0) and len({v[-width:] for v in ids}) < len(ids):
                    width += 1
                suffixes = [v[-width:] for v in ids]
                for index, (item, suffix) in enumerate(zip(same, suffixes), 1):
                    detail = ('id …' + suffix) if suffix else 'copy ' + str(index)
                    if suffixes.count(suffix) > 1:
                        detail += f', copy {index}'
                    details[item.key].append(detail)
            for item in peers:
                labels[item.key] = (item.name + ' (' + ' · '.join(details[item.key]) + ')'
                                    if details[item.key] else item.name)
        graph._label_cache, graph._label_cache_size = labels, len(graph.nodes)
    return graph._label_cache.get(node.key, node.name)


def _display_metadata(raw: bytes):
    """Read optional human descriptions and modification dates from a document."""
    doc = _json(raw)
    if isinstance(doc, dict):
        description = doc.get('description') or doc.get('Description') or ''
        modified = next((doc.get(key) for key in ('lastModified', 'lastModifiedTime',
                         'modifiedTime', 'lastUpdated') if doc.get(key)), '')
    else:
        root = _xml(raw)
        description = (root.findtext('Description') or '') if root is not None else ''
        modified = ((root.get('lastModified') or root.findtext('LastModified') or '')
                    if root is not None else '')
    description = ' '.join(description.split()) if isinstance(description, str) else ''
    from datetime import datetime, timezone
    import os
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    def local_label(moment):
        try:
            zone_name = os.environ.get('TZ')
            if zone_name is not None:
                zone = ZoneInfo(zone_name.lstrip(':') or 'UTC')
                local = moment.astimezone(zone)
            else:
                local = moment.astimezone()
            label = local.strftime('%Y-%m-%d %H:%M %Z').strip()
            if local.tzname():
                return label
        except (ValueError, OverflowError, OSError, ZoneInfoNotFoundError):
            pass
        return moment.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')

    try:
        if isinstance(modified, (int, float)) and not isinstance(modified, bool):
            seconds = modified / 1000 if modified > 100000000000 else modified
            modified = local_label(datetime.fromtimestamp(seconds, timezone.utc))
        elif isinstance(modified, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', modified.strip()):
            modified = modified.strip()
        elif isinstance(modified, str) and modified.strip():
            date = datetime.fromisoformat(modified.strip().replace('Z', '+00:00'))
            modified = local_label(date) if date.tzinfo else ''
        else:
            modified = ''
    except (ValueError, OverflowError, OSError):
        modified = ''
    return description, modified

def dashboard_supermetrics(graph: Graph, key: str) -> List[Node]:
    """Super metrics reachable from one dashboard, including through views."""
    stack = list(graph.edges.get(key, []))
    seen = set()
    metrics = []
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        node = graph.nodes.get(current)
        if node is None:
            continue
        if node.kind == 'dashboard':
            continue
        if node.kind == 'supermetric':
            metrics.append(node)
        stack.extend(graph.edges.get(current, []))
    return metrics

def _resolve_index(nodes: Dict[str, Node]) -> Dict[Tuple[str, str], List[str]]:
    """(kind, identifier) -> node keys, for every identifier an object can be
    named by: its uuid, its export ident, and its display name.

    Two nodes can answer to one identifier, and both cases are deliberate. A
    dashboard uuid under two owners resolves to both, because a reference to
    it means both documents and the admin who wants one says so with
    ``kind:uuid@owner``. Two super metrics sharing a display name also resolve
    to both: the factory picks one by project scope
    (``dep_walker._pick_sm_by_name``), but an export has no projects to pick
    by, and guessing wrong here means a bundle missing the super metric its
    formula actually meant. Carrying both is the error that can be undone.
    """
    index: Dict[Tuple[str, str], List[str]] = {}
    for node in nodes.values():
        identifiers = [node.ident, node.uuid, node.name]
        if node.kind == "configfile" and "." in node.name:
            # A widget names its configuration file without the extension.
            identifiers.append(node.ident.rsplit(".", 1)[0])
        for identifier in identifiers:
            if not identifier:
                continue
            keys = index.setdefault((node.kind, identifier), [])
            if node.key not in keys:
                keys.append(node.key)
    return index


# ---------------------------------------------------------------------------
# Reference extraction, per kind, from the raw document
# ---------------------------------------------------------------------------

def _json(raw: bytes):
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _xml(raw: bytes):
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        return None


def _json_strings(node, key: str = "", skip_prose: bool = True):
    """Every string leaf of a parsed JSON value, with the key it sat under.

    Structural, so a value that is an object here and a list of objects there
    is walked the same way. The alternative, a regex over the serialized
    document, matches exactly one of those shapes.
    """
    if isinstance(node, str):
        yield key, node
    elif isinstance(node, dict):
        for k, value in node.items():
            if skip_prose and str(k).lower() in PROSE_KEYS:
                continue
            yield from _json_strings(value, str(k), skip_prose)
    elif isinstance(node, list):
        for item in node:
            yield from _json_strings(item, key, skip_prose)


def _json_values(node, wanted_key: str):
    """Every value stored under *wanted_key*, at any depth of a parsed value.

    A match is yielded *and* descended into, because the keys this is used for
    nest inside themselves: a widget list holds widgets whose configs hold
    widget lists of their own.
    """
    if isinstance(node, dict):
        for key, value in node.items():
            if key == wanted_key:
                yield value
            yield from _json_values(value, wanted_key)
    elif isinstance(node, list):
        for item in node:
            yield from _json_values(item, wanted_key)


def _xml_strings(el, skip_prose: bool = True):
    """Every attribute value and text node of an element tree, same idea.

    Not ``el.iter()``: a prose element has to be skipped with its children,
    and ``iter`` has no way to prune.
    """
    if el is None:
        return
    if skip_prose and el.tag.lower() in PROSE_KEYS:
        return
    for name, value in el.attrib.items():
        if not (skip_prose and str(name).lower() in PROSE_KEYS):
            yield name, value
    if el.text:
        yield el.tag, el.text
    for child in el:
        yield from _xml_strings(child, skip_prose)


def _sm_refs_in(values, where: str, skip_ident: str = "", skip_name: str = "") -> List[Ref]:
    """Super metric references inside the given *values*, in both spellings.

    ``Super Metric|sm_<uuid>`` is the resolved form. ``Super
    Metric|@supermetric:"<Name>"`` is the by-name form an 8.x export writes in
    a formula, found with the factory's own
    ``vcfcf_core.supermetrics.crossref``, which is where that spelling is
    defined, rather than a second regex that could drift from it.
    """
    out: List[Ref] = []
    seen = set()
    for value in values:
        for match in SM_REF_RE.finditer(value):
            ident = match.group(1)
            if ident in (skip_ident, "") or ident in seen:
                continue
            seen.add(ident)
            out.append(Ref("supermetric", ident, f"{where} Super Metric|sm_<uuid>"))
        for name in crossref_names(value):
            if not name or name in seen or name == skip_name:
                continue
            seen.add(name)
            out.append(Ref("supermetric", name,
                           f'{where} Super Metric|@supermetric:"<name>"'))
    return out


def _profile_refs_in(values, where: str) -> List[Ref]:
    """Custom profile references inside the given *values*: the capacity
    metric key ``Profiles|capacityRemainingProfile_<profileId>``."""
    out: List[Ref] = []
    seen = set()
    for value in values:
        for match in PROFILE_REF_RE.finditer(value):
            ident = match.group(1)
            if ident not in seen:
                seen.add(ident)
                out.append(Ref("customprofile", ident, where, uuid_only=True))
    return out


def _own_strings(widget):
    """A widget's own string values, without the widgets nested inside it:
    those are walked as widgets in their own right."""
    def strip(value):
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k != 'widgets'}
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value
    return [v for _k, v in _json_strings(strip(widget))]


def _resource_names(node, where: str, unhandled: List[str]) -> List[str]:
    """The names a resource scope is written with, in every shape it takes.

    One reader for one binding, used by every field that carries it: a widget's
    ``config.resource``, a dashboard's ``entryKeys.resource``, a notification
    rule's ``ResourceID``. Reading the same thing two ways in two places is the
    asymmetry that produced the shape this function exists to stop missing.

    Shapes handled: an object, with a resource kind or without one; a list of
    objects; a bare string, and a list of bare strings, which no corpus export
    writes but which cost one branch against another silent drop; null; an
    empty list; the key absent. Anything else is appended to *unhandled* and
    reaches the report, because a shape that resolves to nothing quietly is
    indistinguishable from a scope that is genuinely empty.
    """
    out: List[str] = []
    if node is None:
        return out
    items = node if isinstance(node, list) else [node]
    for item in items:
        if isinstance(item, str):
            if item:
                out.append(item)
            continue
        if not isinstance(item, dict):
            unhandled.append(f"{where}: a resource scope written as "
                             f"{type(item).__name__}, which this tool does not read")
            continue
        # A resource kind that is present and is not a Container is positive
        # evidence this is an ordinary resource, not a group. Absent is not
        # evidence either way: two of the corpus shapes never carry one. When
        # both kind keys are present and disagree, the Container one wins: a
        # scope that says Container anywhere is a scope worth resolving, and
        # over-carrying a group is the recoverable error. No object in any of
        # the five corpus exports carries both keys, so this says what is
        # intended rather than settling anything observed.
        kinds = [item[k] for k in ("resourceKindId", "adapterKindKey")
                 if isinstance(item.get(k), str)]
        if kinds and all("Container" not in kind for kind in kinds):
            continue
        if True:
            for key in RESOURCE_NAME_KEYS:
                value = item.get(key)
                if isinstance(value, str) and value:
                    out.append(value)
                    break
            else:
                unhandled.append(f"{where}: a resource scope object with no "
                                 f"{' or '.join(RESOURCE_NAME_KEYS)} key "
                                 f"({', '.join(sorted(item)) or 'no keys'})")
    return out


TOKEN_PATTERNS = {kind: re.compile(re.escape(kind) + r":id:\d+_::_")
                  for kind in ("resource", "resourceKind", "adapterKind")}


def dashboard_tokens(value, kind="resource"):
    """Tokens used in a parsed widget subtree, including embedded filter paths."""
    return {match.group() for _, text in _json_strings(value, skip_prose=False)
            for match in TOKEN_PATTERNS[kind].finditer(text)}


def dashboard_entry_tables(container):
    """File-local token bindings, keyed by family and unchanged internal ID."""
    doc = _json(container.text.encode("utf-8"))
    entries = doc.get("entries", {}) if isinstance(doc, dict) else {}
    result = {}
    for kind in TOKEN_PATTERNS:
        table = entries.get(kind, []) if isinstance(entries, dict) else []
        result[kind] = {item["internalId"]: item for item in table
                        if isinstance(item, dict) and isinstance(item.get("internalId"), str)
                        } if isinstance(table, list) else {}
    return result


def _own_widget_tokens(widget, kind):
    def strip_children(value):
        if isinstance(value, dict):
            return {k: strip_children(v) for k, v in value.items() if k != 'widgets'}
        if isinstance(value, list):
            return [strip_children(v) for v in value]
        return value
    return dashboard_tokens(strip_children(widget), kind)


def _ordinal(n: int) -> str:
    suffix = 'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')
    return f"{n}{suffix}"


def _widget_label(widget: dict, position: int) -> str:
    """A widget's name, or its type and place on the dashboard when it has none."""
    named = widget.get('name') or widget.get('title')
    if named:
        return str(named)
    kind = widget.get('type')
    return f"{kind if isinstance(kind, str) and kind else 'Widget'}, {_ordinal(position)} widget"


def _dashboard_widget_labels(doc) -> List[tuple]:
    """Every widget object in the document with its label, in document order."""
    out = []
    for widgets in _json_values(doc, 'widgets'):
        if not isinstance(widgets, list):
            continue
        for widget in widgets:
            if isinstance(widget, dict):
                out.append((widget, _widget_label(widget, len(out) + 1)))
    return out


def _dashboard_bindings(doc, tables):
    result = []
    for widget, label in _dashboard_widget_labels(doc):
        for kind in TOKEN_PATTERNS:
            for token in sorted(_own_widget_tokens(widget, kind)):
                binding = tables[kind].get(token)
                row = {'widget': label, 'token': token, 'family': kind, 'entry': binding}
                if row not in result:
                    result.append(row)
    return result


def is_directory_group(group) -> bool:
    """A sharing group whose source type is present and is not LOCAL."""
    if not isinstance(group, dict):
        return False
    source_type = group.get("sourceType")
    return bool(source_type) and source_type != "LOCAL"


def same_id_dashboard_lines(graph: Graph, keys: Sequence[str], keep_ownership: bool = False) -> List[str]:
    """Name copies that cannot be merged into the same target owner."""
    if keep_ownership:
        return []
    copies = {}
    for key in keys:
        node = graph.nodes.get(key)
        if node and node.kind == 'dashboard' and node.owner:
            copies.setdefault(node.ident, []).append(node)
    return ['Dashboard copies ' + ', '.join(object_label(graph, n) for n in nodes)
            + ' have the same ID; choose one copy to carry'
            for nodes in copies.values() if len({n.owner for n in nodes}) > 1]


def dashboard_binding_lines(graph: Graph, key: str) -> List[str]:
    """Explain target requirements without asserting target presence."""
    rows = graph.dashboard_bindings.get(key, [])
    if not rows:
        return []
    adapters = set()
    lines = []
    groups = {}
    for node in graph.nodes.values():
        if node.kind == 'customgroup':
            groups.setdefault(node.name, []).append(node)
    for row in rows:
        binding = row['entry']
        widget = row['widget']
        if not isinstance(binding, dict):
            lines.append(f"Widget {widget}: an object or kind could not be identified in this export; check the source.")
            continue
        adapter = str(binding.get('adapterKindKey') or binding.get('adapterKind') or '')
        kind = str(binding.get('resourceKindKey') or binding.get('resourceKind') or '')
        name = str(binding.get('name') or '')
        if row['family'] == 'adapterKind' and not adapter:
            adapter = name
        if adapter:
            adapters.add(adapter)
        details = ' / '.join(part for part in (adapter, kind, name) if part) or 'an unnamed resource'
        if row['family'] != 'resource':
            lines.append(f"Widget {widget}: requires {details} on the target; the dashboard may stay loading if it is absent.")
        elif adapter == 'Container' and name in groups:
            labels = ', '.join(object_label(graph, node) for node in groups[name])
            noun = 'custom group' if len(groups[name]) == 1 else 'custom groups'
            verb = 'is' if len(groups[name]) == 1 else 'are'
            lines.append(f"Widget {widget}: {noun} {labels} {verb} included; check the target policy and adapter.")
        elif name.lower().endswith(' world') or kind.lower().endswith('world'):
            lines.append(f"Widget {widget}: {details} looks like a world object (inferred); its adapter and at least one collecting instance are needed on the target.")
        else:
            lines.append(f"Widget {widget}: {details} will not resolve unless the target has this object; the dashboard may stay loading.")
    if adapters:
        lines.insert(0, 'Required adapter kinds: ' + ', '.join(sorted(adapters)))
    lines.append('Target presence has not been checked.')
    return lines

def _dashboard_refs(raw: bytes, unhandled: List[str], resource_entries=None) -> List[Ref]:
    """A dashboard's views, metrics, group scopes and navigation destinations.

    ``widgets`` is walked **wherever the key appears**, not only at the top and
    not only through ``config.widgets``. A dashboard document holds widget
    lists in at least three places: its own ``widgets``, a tab or group
    widget's ``config.widgets``, and each entry of ``dashboardNavigations``,
    which is keyed by widget uuid and whose values are ``{id, widgets}``
    objects. Destination dashboard IDs are followed separately, and nested
    widget IDs are checked against the destination document. Enumerating the places a field can
    appear is the same trap as enumerating the shapes a value can take, so the
    walk takes the key by name at any depth instead.

    A string in a widget list is a widget id naming a sibling inline: a tab
    widget lists its members that way rather than repeating them (36 such on
    this corpus, every one resolving to a widget id in the same document).
    That is checked, not assumed. A string that is not one of the document's
    own widget ids is reported, because an export writing a nested widget by
    name or by a content uuid would otherwise be dropped in silence, which is
    how three reference classes were missed before.

    ``entryKeys.resource`` is read too. It is per dashboard and carries the
    resource binding in a third shape (``{resourceKindKey, internalId,
    adapterKindKey, identifiers, name}``); on this corpus its ten values are
    all worlds and adapter instances, but a dashboard that scoped a group
    there and not in a widget would be missed exactly as one was before.
    """
    doc = _json(raw)
    if not isinstance(doc, dict):
        unhandled.append("dashboard: a document that is not a JSON object")
        return []
    out: List[Ref] = []
    seen_views = set()
    metric_values: List[str] = []
    links, errors = navigation.links(doc)
    out.extend(Ref('dashboard navigation', error, 'dashboard navigation')
               for error in dict.fromkeys(errors))

    widget_lists = [v for v in _json_values(doc, "widgets")]
    widget_ids = {w["id"] for lst in widget_lists if isinstance(lst, list)
                  for w in lst if isinstance(w, dict) and isinstance(w.get("id"), str)}
    labelled = _dashboard_widget_labels(doc)
    widget_labels = {id(w): label for w, label in labelled}
    widget_names = {w['id']: label for w, label in labelled if isinstance(w.get('id'), str)}
    for source, target, _receivers in links:
        ref = Ref('dashboard', target, 'navigation from widget ' + widget_names.get(source, 'an unknown widget'),
                  uuid_only=True)
        if ref not in out:
            out.append(ref)

    def add_group(name: str, where: str, optional: bool = True) -> None:
        ref = Ref("customgroup", name, where, optional=optional)
        if ref not in out:
            out.append(ref)

    resource_entries = resource_entries or {}

    for widgets in widget_lists:
        if widgets is None:
            continue
        if not isinstance(widgets, list):
            unhandled.append(f"dashboard: widgets written as "
                             f"{type(widgets).__name__}, which this tool does not read")
            continue
        for widget in widgets:
            if isinstance(widget, str):
                if widget not in widget_ids:
                    unhandled.append(
                        f"dashboard: a widget list holds {widget!r}, which is not a "
                        "widget id in this document, so this tool does not know what "
                        "it names")
                continue
            if not isinstance(widget, dict):
                unhandled.append("dashboard: a widget that is neither an object "
                                 "nor a widget id")
                continue
            config = widget.get("config")
            if config is not None and not isinstance(config, dict):
                unhandled.append("dashboard: a widget config that is not an object")
                config = None
            config = config or {}
            view_id = config.get("viewDefinitionId")
            widget_name = widget_labels.get(id(widget), 'a widget')
            widget_key = (view_id, str(widget.get('id') or widget_name))
            if isinstance(view_id, str) and view_id and widget_key not in seen_views:
                seen_views.add(widget_key)
                out.append(Ref("view", view_id, f"widget {widget_name} viewDefinitionId", uuid_only=True))
            for token in sorted(dashboard_tokens(widget)):
                binding = resource_entries.get(token)
                if binding and binding.get("adapterKindKey") == "Container" and binding.get("name"):
                    add_group(binding["name"], "widget resource token", optional=False)
            scope = config.get("resource")
            scopes = scope if isinstance(scope, list) else [scope]
            for item in scopes:
                if dashboard_tokens(item) & resource_entries.keys():
                    continue
                for name in _resource_names(item, "dashboard widget config.resource", unhandled):
                    kinds = [item.get(k) for k in ("adapterKindKey", "resourceKindId") if isinstance(item, dict)]
                    add_group(name, "widget resource scope, by name", optional=not any(
                        isinstance(k, str) and "Container" in k for k in kinds))
            metric_values.extend(v for _k, v in _json_strings(widget))
            for ref in _profile_refs_in(_own_strings(widget),
                                        f"widget {widget_name} capacity profile"):
                if ref not in out:
                    out.append(ref)
            # The metric configuration a widget reads its list of metrics
            # from, by file name without the extension. Null on most widgets.
            metric_config = config.get("resInteractionMode")
            if isinstance(metric_config, str) and metric_config.strip():
                ref = Ref("configfile", f"{METRIC_CONFIG_FOLDER}/{metric_config.strip()}",
                          f"widget {widget_name} metric configuration")
                if ref not in out:
                    out.append(ref)
            elif metric_config is not None and not isinstance(metric_config, str):
                unhandled.append("dashboard: a widget metric configuration written as "
                                 f"{type(metric_config).__name__}, which this tool does not read")
            # A Text Display widget can show a file kept on the server. Empty
            # on every export seen, and no export carries such a file, so the
            # name is passed on for the person to carry by hand.
            text_file = config.get("locationFile") if widget.get("type") == "TextDisplay" else None
            if isinstance(text_file, str) and text_file.strip():
                ref = Ref("widgetfile", text_file.strip(), f"widget {widget_name} text file")
                if ref not in out:
                    out.append(ref)

    if "widgets" not in doc:
        unhandled.append("dashboard: a document with no widgets key")
    entry_keys = doc.get("entryKeys")
    if entry_keys is not None:
        if not isinstance(entry_keys, dict):
            unhandled.append("dashboard: entryKeys written as "
                             f"{type(entry_keys).__name__}, which this tool does not read")
        else:
            for name in _resource_names(entry_keys.get("resource"),
                                        "dashboard entryKeys.resource", unhandled):
                add_group(name, "dashboard entryKeys resource, by name")
    # A super metric can be addressed from several widget config keys
    # (``metric``, ``metricKey``, ``configs`` all carry one in the corpus), so
    # the metric-key regex runs over every string value in the widget subtree
    # rather than over a list of key names that would need extending each time
    # a new one is found.
    return out + _sm_refs_in(metric_values, "widget metric")


def _view_refs(raw: bytes) -> List[Ref]:
    values = [v for _n, v in _xml_strings(_xml(raw))]
    return (_sm_refs_in(values, "column attributeKey")
            + _profile_refs_in(values, "column capacity profile"))


def _symptom_refs(raw: bytes) -> List[Ref]:
    values = [v for _n, v in _xml_strings(_xml(raw))]
    return (_sm_refs_in(values, "symptom Condition key")
            + _profile_refs_in(values, "symptom capacity profile"))


def _supermetric_refs(raw: bytes, self_ident: str, self_name: str = "") -> List[Ref]:
    """Read the formula, and only the formula.

    Stricter than the prose-key exclusion the other kinds get, and it can be:
    the wire format gives a super metric exactly one field a reference can
    live in. These exports quote another super metric's uuid in a description,
    so anything looser reports a dependency that is not one.
    """
    doc = _json(raw)
    formula = doc.get("formula") if isinstance(doc, dict) else None
    if not isinstance(formula, str):
        # Not the shape this tool knows; fall back to every string value
        # rather than silently finding no dependencies at all.
        values = [v for _k, v in _json_strings(doc)] if doc is not None else []
        return _sm_refs_in(values, "formula", self_ident, self_name)
    return (_sm_refs_in([formula], "formula", self_ident, self_name)
            + _profile_refs_in([formula], "formula capacity profile"))


def _customgroup_refs(raw: bytes, unhandled: List[str]) -> List[Ref]:
    """A membership RelationshipRule naming another group, and the policy.

    Custom groups carry no uuid in an export, so the group reference is by
    name and stays one. A value naming no group in this export is *not*
    reported missing: most rule values name ordinary resources, and reporting
    each one would drown the report an admin reads to find out what will
    break. The policy is the opposite case and is always reported: it lives in
    ``policies.xml``, which this tool does not understand and never carries,
    so a carried group's policy is always going to be absent on the target.
    """
    doc = _json(raw)
    if not isinstance(doc, dict):
        unhandled.append("custom group: a document that is not a JSON object")
        return []
    out: List[Ref] = []
    seen = set()
    membership = doc.get("membershipDefinition")
    if membership is not None and not isinstance(membership, dict):
        unhandled.append("custom group: membershipDefinition written as "
                         f"{type(membership).__name__}, which this tool does not read")
    membership = membership if isinstance(membership, dict) else {}
    rule_groups = membership.get("ruleGroups")
    if rule_groups is not None and not isinstance(rule_groups, list):
        unhandled.append("custom group: ruleGroups written as "
                         f"{type(rule_groups).__name__}, which this tool does not read")
    # ``rules`` directly under membershipDefinition is a sibling shape of
    # ``ruleGroups[].rules``; neither corpus export uses it, and handling it
    # costs one line against another round of this same finding.
    buckets = list(rule_groups if isinstance(rule_groups, list) else [])
    buckets.append(membership)
    for bucket in buckets:
        rules = bucket.get("rules") if isinstance(bucket, dict) else None
        if rules is not None and not isinstance(rules, list):
            unhandled.append("custom group: rules written as "
                             f"{type(rules).__name__}, which this tool does not read")
        for rule in rules if isinstance(rules, list) else []:
            if not isinstance(rule, dict) or rule.get("ruleType") != GROUP_RULE_TYPE:
                continue
            value = rule.get("ruleStringValue")
            if isinstance(value, str) and value and value not in seen:
                seen.add(value)
                out.append(Ref("customgroup", value,
                               "membership RelationshipRule, by name", optional=True))
    policy = doc.get("policy")
    if isinstance(policy, str) and policy:
        out.append(Ref("policy", policy, "group policy, which lives in policies.xml"))
    return out


def _configfile_refs(entry, unhandled: List[str]) -> List[Ref]:
    """The metrics a metric configuration file lists, where one is a super
    metric or a custom profile's capacity metric.

    A metric configuration is ``<AdapterKinds><AdapterKind><ResourceKind>
    <Metric attrkey="..." .../>``: the metric keys a widget shows. Every real
    file read lists ordinary metrics only, so that an ``attrkey`` can hold
    ``Super Metric|sm_<uuid>`` rests on it being a metric key like a view
    column's, not on an export that does it. Only the ``attrkey`` values are
    read, wherever the attribute sits, and only in this folder: the other
    configuration files are whatever their reader wants.
    """
    if not entry.ident.startswith(METRIC_CONFIG_FOLDER + "/"):
        return []
    root = _xml(entry.raw)
    if root is None:
        unhandled.append("metric configuration: a file that is not XML, so the metrics it lists "
                         "were not read")
        return []
    values = [value for el in root.iter() for name, value in el.attrib.items() if name == "attrkey"]
    return (_sm_refs_in(values, "metric configuration attrkey")
            + _profile_refs_in(values, "metric configuration capacity profile"))


def _alert_refs(raw: bytes) -> List[Ref]:
    el = _xml(raw)
    if el is None:
        return []
    out: List[Ref] = []
    seen = set()
    for child in el.iter():
        ref = child.get("ref")
        if not ref:
            continue
        if child.tag in ("SymptomSet", "Symptom"):
            kind, via = "symptom", f"<{child.tag} ref>"
        elif child.tag == "Recommendation":
            kind, via = "recommendation", "<Recommendation ref>"
        else:
            continue
        if (kind, ref) in seen:
            continue
        seen.add((kind, ref))
        out.append(Ref(kind, ref, via))
    return out


def _report_refs(raw: bytes) -> List[Ref]:
    el = _xml(raw)
    if el is None:
        return []
    out: List[Ref] = []
    for section in el.iter("Section"):
        content_type = (section.findtext("ContentType") or "").strip()
        key = (section.findtext("ContentKey") or "").strip()
        if not key:
            continue
        if content_type == "View":
            out.append(Ref("view", key, "section ContentKey"))
        elif content_type == "Dashboard":
            out.append(Ref("dashboard", key, "section ContentKey"))
    return out


def _rule_refs(raw: bytes, unhandled: List[str]) -> List[Ref]:
    """A notification rule's conditions and its endpoint.

    The conditions are walked structurally, so the alert ids come out whichever
    nesting the version used. A resource condition's scope goes through
    ``_resource_names``, the same reader the widget path uses: it is the same
    binding in a different document under a different key, and reading it with
    a weaker rule here than there is how a shape gets missed on one side only.
    """
    doc = _json(raw)
    if not isinstance(doc, dict):
        unhandled.append("notification rule: a document that is not a JSON object")
        return []
    out: List[Ref] = []
    seen_alerts, seen_groups = set(), set()
    entries = doc.get("entry")
    if entries is not None and not isinstance(entries, list):
        unhandled.append(f"notification rule: entry written as "
                         f"{type(entries).__name__}, which this tool does not read")
        entries = None
    for entry in entries or []:
        if not isinstance(entry, dict):
            unhandled.append("notification rule: a condition that is not an object")
            continue
        for key, value in _json_strings(entry):
            if key == "AlertDefinitionID" and value not in seen_alerts:
                seen_alerts.add(value)
                out.append(Ref("alert", value, "condition AlertDefinitionID"))
        for resource_id in _json_values(entry, "ResourceID"):
            for name in _resource_names(resource_id,
                                        "notification rule ResourceID", unhandled):
                if name not in seen_groups:
                    seen_groups.add(name)
                    out.append(Ref("customgroup", name,
                                   "condition resource scope, by name", optional=True))
    plugin = doc.get("PluginID")
    if isinstance(plugin, dict):
        ptype = plugin.get("@pluginType") or doc.get("PluginType")
        pname = plugin.get("@pluginName")
        if ptype and pname:
            out.append(Ref("outboundsetting", f"{ptype}/{pname}", "rule PluginID"))
    return out


_REF_EXTRACTORS = {
    "dashboard": lambda entry, notes: _dashboard_refs(entry.raw, notes),
    "view": lambda entry, notes: _view_refs(entry.raw),
    "supermetric": lambda entry, notes: _supermetric_refs(entry.raw, entry.ident, entry.name),
    "customgroup": lambda entry, notes: _customgroup_refs(entry.raw, notes),
    # A symptom's threshold can be on a super metric attribute:
    # <Condition key="Super Metric|sm_<uuid>" type="metric" .../>.
    "symptom": lambda entry, notes: _symptom_refs(entry.raw),
    "alert": lambda entry, notes: _alert_refs(entry.raw),
    "report": lambda entry, notes: _report_refs(entry.raw),
    "notificationrule": lambda entry, notes: _rule_refs(entry.raw, notes),
    "configfile": lambda entry, notes: _configfile_refs(entry, notes),
}


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------

def build_graph(members: Dict[str, bytes]) -> Graph:
    """Every content object in *members*, with its edges resolved."""
    with runlog.phase("graph", members=len(members)):
        return _build_graph(members)


def _build_graph(members: Dict[str, bytes]) -> Graph:
    found, unknown = _containers.discover(members)
    manifest = _json(members.get('configuration.json', b''))
    manifest = manifest if isinstance(manifest, dict) else {}
    # Presence of a type and a matching manifest count supports an offline
    # inference, not proof that the source export is complete.
    complete_types = set()
    for kind, count_key in (('view', 'views'), ('dashboard', 'dashboards'),
                            ('customprofile', 'customProfiles'), ('configfile', 'configFiles')):
        relevant = [c for c in found if kind in c.kinds]
        actual = sum(len(c.entries()) for c in relevant)
        if relevant and isinstance(manifest.get(count_key), int) and manifest[count_key] == actual:
            complete_types.add(kind)
    declared_dashboards = sum(len(c.entries()) for c in found if 'dashboard' in c.kinds)
    problem = _hollow.incomplete_export_message(manifest, declared_dashboards)
    if problem:
        from vcfcf_migrator.export_reader import IncompleteExport
        runlog.error("input.incomplete_export", declared=_hollow.declared_dashboards(manifest) or 0,
                     items=declared_dashboards, reason=runlog.prose(problem))
        raise IncompleteExport(problem, _hollow.declared_dashboards(manifest) or 0,
                               declared_dashboards)
    graph = Graph(containers=found, unknown_members=unknown, complete_types=complete_types)
    file_descriptions = _json(members.get(_containers.CONFIG_FILE_DESCRIPTIONS, b''))
    file_descriptions = file_descriptions if isinstance(file_descriptions, dict) else {}
    mappings = _json(members.get("usermappings.json", b""))
    if isinstance(mappings, dict):
        users = mappings.get("users") or []
        graph.owner_names = {str(user.get('userId')): str(user.get('userName') or user.get('displayName'))
                             for user in users if isinstance(user, dict) and user.get('userId')
                             and (user.get('userName') or user.get('displayName'))}
        graph.directory_owners = {str(user.get("userId")) for user in users
                                  if isinstance(user, dict) and user.get("userSourceId")}
        graph.ownership_source_known = bool(mappings.get("sources")) or bool(graph.directory_owners)
    owner_ids = sorted({c.owner for c in found if isinstance(c, _containers.DashboardsContainer) and c.owner})
    for index, owner in enumerate(owner_ids, 1):
        if not graph.owner_names.get(owner) or graph.owner_names[owner] == owner:
            graph.owner_names[owner] = f'Owner {index}'
    for index, owner in enumerate(owner_ids, 1):
        if sum(1 for other in owner_ids if graph.owner_names[other] == graph.owner_names[owner]) > 1:
            graph.owner_names[owner] += f' (owner {index})'
    for member, data in members.items():
        if not member.startswith("dashboardsharings/"):
            continue
        owner = member.split("/", 1)[1]
        groups = _json(data)
        for group in groups if isinstance(groups, list) else []:
            if not isinstance(group, dict):
                continue
            target = (graph.directory_shared_dashboards if is_directory_group(group)
                      else graph.locally_shared_dashboards)
            group_name = group.get("groupName") or group.get("name") or ""
            for dash in group.get("dashboards", []) or []:
                if isinstance(dash, dict) and dash.get("dashboardId"):
                    target.add((owner, str(dash["dashboardId"])))
                    shares = graph.dashboard_shares.setdefault((owner, str(dash["dashboardId"])), [])
                    share = (str(group_name) if isinstance(group_name, str) else "",
                             is_directory_group(group))
                    if share not in shares:
                        shares.append(share)
    policy_root = _xml(members.get("policies.xml", b""))
    graph.policy_file_present = "policies.xml" in members
    if policy_root is not None:
        for policy in policy_root.iter():
            if policy.tag.split('}')[-1].lower() != 'policy':
                continue
            # A real export identifies a policy by ``key``.
            ident = policy.get('key') or policy.get('id') or policy.get('uuid') or ''
            name = policy.get('name') or policy.findtext('Name') or ident
            if not ident:
                continue
            graph.policy_names[ident] = name
            graph.policy_data_available = True
            for metric in policy.iter():
                if (metric.tag.split('}')[-1].lower() == 'supermetric'
                        and (metric.get('enabled') or '').lower() == 'true' and metric.get('id')):
                    graph.metric_policies.setdefault(metric.get('id'), []).append(ident)
            # <PolicySettings adapterKind= resourceKind=><CustomProfileSettings>
            # <CustomProfile profileId=>: the kind of object a policy works
            # the profile out for, which is where it is switched on.
            for settings in policy.iter():
                object_kind = settings.get('resourceKind') or ''
                for profile in ([] if settings.tag.split('}')[-1] != 'PolicySettings' else settings.iter()):
                    if profile.tag.split('}')[-1] == 'CustomProfile' and profile.get('profileId'):
                        uses = graph.profile_policies.setdefault(profile.get('profileId'), [])
                        if (ident, object_kind) not in uses:
                            uses.append((ident, object_kind))
    dashboard_docs = {}
    for container in found:
        runlog.detail("container.found", member=container.member,
                      container=type(container).__name__,
                      entries=len(container.entries()))
    for name in unknown:
        runlog.detail("member.unknown", member=name,
                      reason=runlog.prose("this tool does not read this member's content, so nothing "
                             "in it can be selected and none of it is carried"))

    for container in found:
        tables = (dashboard_entry_tables(container)
                  if isinstance(container, _containers.DashboardsContainer) else None)
        resource_entries = tables['resource'] if tables is not None else None
        for entry in container.entries():
            if entry.kind == 'configfile':
                # The file is whatever its reader wants; nothing in it is a
                # description. What it is for comes from its folder.
                described = file_descriptions.get(entry.ident.replace('/', '.', 1))
                description = ' '.join(described.split()) if isinstance(described, str) else ''
                modified = ''
            else:
                description, modified = _display_metadata(entry.raw)
            if entry.kind == 'customprofile' and not description:
                profile_el = _xml(entry.raw)
                described = profile_el.get('Description') if profile_el is not None else ''
                description = ' '.join((described or '').split())
            node = Node(kind=entry.kind, ident=entry.ident, name=entry.name,
                        uuid=entry.uuid, member=container.member, index=entry.index,
                        owner=entry.owner, description=description, modified=modified)
            # Identifiers reach the log through here, where the tool knows they
            # came out of a content document rather than out of a user record.
            runlog.content_id(node.ident)
            runlog.content_id(node.uuid)
            shapes: List[str] = []
            if entry.kind == "dashboard" and isinstance(container, _containers.DashboardsContainer):
                dashboard_doc = _json(entry.raw)
                node.stock_or_derived = bool(dashboard_doc.get('adapterName')) if isinstance(dashboard_doc, dict) else False
                unfinished = _hollow.unfinished(dashboard_doc)
                if unfinished is not None:
                    node.hollow = True
                    node.import_attempts = unfinished.attempts
                    node.waiting_on = list(unfinished.waiting_on)
                    runlog.warn("node.hollow", kind=node.kind, uuid=node.uuid or "",
                                name=node.name, owner=node.owner or None,
                                reason=runlog.prose("the source never finished loading this dashboard, so "
                                       "its references are unknown rather than absent"))
                node.refs = _dashboard_refs(entry.raw, shapes, resource_entries)
            else:
                node.refs = list(
                    _REF_EXTRACTORS.get(entry.kind, lambda _e, _n: [])(entry, shapes))
            if node.kind == 'supermetric':
                metric_doc = _json(entry.raw)
                kinds = metric_doc.get('resourceKinds', []) if isinstance(metric_doc, dict) else []
                graph.metric_kinds[node.ident] = [
                    ' / '.join(str(k.get(part)) for part in ('adapterKindKey', 'resourceKindKey')
                               if k.get(part)) for k in kinds if isinstance(k, dict)] if isinstance(kinds, list) else []
                node.refs.extend(Ref('policy', policy, 'source policy enables super metric')
                                 for policy in dict.fromkeys(graph.metric_policies.get(node.ident, [])))
            for ref in node.refs:
                runlog.content_id(ref.ident)
            runlog.debug("node.found", kind=node.kind, uuid=node.uuid or "",
                         ident=node.ident, name=node.name, member=node.member,
                         index=node.index, owner=node.owner or None,
                         refs=len(node.refs))
            for text in shapes:
                runlog.warn("shape.unhandled", kind=node.kind, uuid=node.uuid or "",
                            name=node.name, note=text,
                            reason=runlog.prose("a field value in a shape this tool does not read; it "
                                   "is named rather than resolved, never dropped quietly"))
                note = Note(node.key, f"{node.label()}: {text}")
                if note not in graph.unhandled:
                    graph.unhandled.append(note)
            if node.kind == 'dashboard':
                dashboard_docs.setdefault(node.key, []).append(_json(entry.raw))
                binding_rows = graph.dashboard_bindings.setdefault(node.key, [])
                for row in _dashboard_bindings(_json(entry.raw), tables):
                    if row not in binding_rows:
                        binding_rows.append(row)
            if node.key in graph.nodes:
                runlog.detail("node.duplicate", kind=node.kind, uuid=node.uuid or "",
                              name=node.name, member=container.member,
                              reason=runlog.prose("the same object in a second member; the first member "
                                     "keeps the node and the bundle still carries both copies"))
                # The same object in two members (a full export writes the
                # notification templates into both notificationrules.json and
                # payloadtemplates.json). The first member wins the node; the
                # bundle writer still carries both copies.
                # Every retained dashboard copy contributes its dependencies,
                # even when its display identity is duplicated.
                if node.kind == 'dashboard':
                    graph.nodes[node.key].stock_or_derived |= node.stock_or_derived
                    graph.nodes[node.key].hollow |= node.hollow
                    existing = graph.nodes[node.key].refs
                    for ref in node.refs:
                        if ref not in existing:
                            existing.append(ref)
                continue
            graph.nodes[node.key] = node
    runlog.count("nodes", len(graph.nodes))

    _add_rule_template_refs(found, graph)

    index = _resolve_index(graph.nodes)
    uuid_index = {}
    for node in graph.nodes.values():
        if node.uuid:
            uuid_index.setdefault((node.kind, node.uuid), []).append(node.key)
    seen_gaps: set = set()
    for node in graph.nodes.values():
        targets: List[str] = []
        for ref in node.refs:
            hits = (uuid_index if ref.uuid_only else index).get((ref.kind, ref.ident))
            if not hits:
                # Two widgets on one dashboard can name the same absent
                # object, which is one thing to tell the admin about, not
                # two. Membership is checked against a set rather than by
                # scanning the list, which on a 430-object export with 201
                # such edges is the difference between linear and quadratic.
                classification = _classify_miss(node, ref, complete_types)
                gap = MissingEdge(node.key, ref.kind, ref.ident, ref.via, classification)
                if not ref.optional and gap not in seen_gaps:
                    seen_gaps.add(gap)
                    graph.missing.append(gap)
                    runlog.detail("ref.missing", kind=node.kind, uuid=node.uuid or "",
                                  name=node.name, owner=node.owner or None,
                                  wants=ref.kind, ident=ref.ident,
                                  spelling=_spelling(ref.ident), via=ref.via,
                                  reason=missing_reason(gap))
                elif ref.optional:
                    runlog.debug("ref.optional_miss", kind=node.kind, name=node.name,
                                 wants=ref.kind, ident=ref.ident, via=ref.via,
                                 reason=runlog.prose("this reference is only sometimes an object in the "
                                        "export, so not resolving it is normal"))
                continue
            # One reference, several nodes, is ambiguous only when those
            # nodes are different objects. A dashboard uuid under two owners
            # resolves to two nodes of one object, which is the deliberate
            # two-owner case, not an ambiguity. Comparing the nodes' own
            # idents is what separates them; comparing key suffixes cannot,
            # because a dashboard key ends in ``uuid@owner`` and never equals
            # the bare uuid a reference carries.
            if len({graph.nodes[h].ident for h in hits}) > 1:
                note = Note(node.key, (
                    f"{node.label()} names {ref.kind} {ref.ident!r}, which "
                    f"{len(hits)} different objects answer to; all are carried ("
                    + ", ".join(sorted(graph.nodes[h].uuid or graph.nodes[h].ident
                                       for h in hits)) + ")"))
                if note not in graph.ambiguous:
                    graph.ambiguous.append(note)
                    runlog.warn("ref.ambiguous", kind=node.kind, uuid=node.uuid or "",
                                name=node.name, wants=ref.kind, ident=ref.ident,
                                spelling=_spelling(ref.ident), via=ref.via,
                                answered_by=sorted(graph.nodes[h].uuid or graph.nodes[h].ident
                                                   for h in hits),
                                reason=runlog.prose("several different objects answer to this name; every "
                                       "one is carried rather than one being guessed at"))
            for hit in hits:
                if hit != node.key and hit not in targets:
                    targets.append(hit)
                    child = graph.nodes[hit]
                    runlog.detail("ref.resolved", kind=node.kind, uuid=node.uuid or "",
                                  name=node.name, owner=node.owner or None,
                                  to_kind=child.kind, to_uuid=child.uuid or "",
                                  to_name=child.name, to_owner=child.owner or None,
                                  spelling=_spelling(ref.ident), via=ref.via)
        graph.edges[node.key] = targets
        runlog.count("edges", len(targets))
    _navigation_widget_gaps(graph, dashboard_docs, uuid_index)
    runlog.info("graph.built", counts=graph.counts(),
                nodes=len(graph.nodes),
                edges=sum(len(v) for v in graph.edges.values()),
                missing=len(graph.missing), ambiguous=len(graph.ambiguous),
                unhandled_shapes=len(graph.unhandled),
                unknown_members=len(graph.unknown_members))
    return graph


def _classify_miss(node: Node, ref: Ref, complete_types) -> str:
    """What an unresolved reference means, from the export alone."""
    if ref.kind == 'widgetfile':
        # No export carries a text widget's file, so no export can settle it.
        return 'manual_file'
    if ref.kind == 'customprofile':
        # Every instance has profiles that are not custom (Average is one),
        # and an export never carries those. Nothing in an export tells such
        # a profile from a custom one that was left out or deleted, and an
        # instance with no custom profiles exports no member at all, so
        # refusing here would refuse a bundle no export could ever satisfy.
        return 'profile_not_carried'
    if ref.kind == 'configfile':
        # An export that carries configuration files carries all of them, so
        # one it does not hold is already missing on the source. An export
        # with none was not asked for them, and then nothing says whether the
        # file is the person's own or one every instance has. Either way it is
        # said, with what to do, and a bundle is not refused over it: the
        # evidence for this field is one published dashboard, which is enough
        # to follow it and not enough to stop someone's work on it.
        return 'config_not_carried'
    if node.kind == 'dashboard' and ref.kind == 'customgroup':
        return 'target_binding'
    if node.kind == 'dashboard' and ref.kind in complete_types and ref.kind in ('view', 'dashboard'):
        return 'inferred_dangling'
    return 'blocking'


# Which unresolved references the source can be asked about, and what each
# answer becomes. ``builtin``: the source has it and an export of custom
# content left it out. ``object``: it is an object on the source, not content.
# ``gone``: the source does not have it either. ``profile``: the source has a
# capacity profile the export does not hold, which the target then needs.
SOURCE_VERDICTS = {'builtin': 'source_builtin', 'object': 'source_object', 'gone': 'source_gone',
                   'profile': 'source_profile'}
ASKABLE_KINDS = ('supermetric', 'customprofile', 'customgroup', 'symptom', 'alert', 'recommendation')
_ASKABLE_CLASSES = ('blocking', 'target_binding', 'profile_not_carried')


def unresolved_references(graph: Graph) -> List[Tuple[str, str]]:
    """``(kind, identifier)`` for each reference the export does not satisfy
    that a signed-in source could explain, once each, in the order found."""
    out: List[Tuple[str, str]] = []
    for gap in graph.missing:
        if gap.kind in ASKABLE_KINDS and gap.classification in _ASKABLE_CLASSES \
                and (gap.kind, gap.ident) not in out:
            out.append((gap.kind, gap.ident))
    return out


def apply_source_answers(graph: Graph, answers: Dict[Tuple[str, str], Tuple[str, str]],
                         asked: int = 0, unanswered: int = 0) -> int:
    """Replace the offline guess with what the source said.

    *answers* maps ``(kind, identifier)`` to ``(verdict, name)``, the verdict
    being a key of ``SOURCE_VERDICTS``. A reference with no answer keeps its
    offline classification, so a lookup that failed or was never made changes
    nothing. Returns how many edges were reclassified.
    """
    changed = 0
    rewritten: List[MissingEdge] = []
    kept: set = set()
    for gap in graph.missing:
        answer = answers.get((gap.kind, gap.ident))
        if (answer and answer[0] in SOURCE_VERDICTS and gap.kind in ASKABLE_KINDS
                and gap.classification in _ASKABLE_CLASSES):
            gap = MissingEdge(gap.source_key, gap.kind, gap.ident, gap.via,
                              SOURCE_VERDICTS[answer[0]], answer[1] or '')
            changed += 1
            source = graph.nodes.get(gap.source_key)
            runlog.detail("ref.source_answer", wants=gap.kind, ident=gap.ident,
                          kind=source.kind if source else "", name=source.name if source else "",
                          verdict=answer[0], reason=missing_reason(gap))
        if gap not in kept:
            kept.add(gap)
            rewritten.append(gap)
    graph.missing = rewritten
    graph._missing_index_size = -1
    graph.source_asked, graph.source_unanswered = asked, unanswered
    runlog.info("graph.source_answers", asked=asked, answered=len(answers),
                unanswered=unanswered, reclassified=changed)
    return changed


def _navigation_widget_gaps(graph, docs, uuid_index):
    """A dashboard can exist while its named receiving widget is missing."""
    widgets = {key: [navigation.widget_ids(doc) for doc in copies if isinstance(doc, dict)]
               for key, copies in docs.items()}
    for key, copies in docs.items():
        gaps = []
        for doc in copies:
            if not isinstance(doc, dict):
                continue
            source_widgets = navigation.widget_ids(doc)
            for source, target, receivers in navigation.links(doc)[0]:
                if source not in source_widgets:
                    gaps.append(MissingEdge(key, 'dashboard widget', source,
                                            'dashboard navigation source widget', 'inert'))
                destinations = uuid_index.get(('dashboard', target), [])
                # A missing dashboard already has a blocking gap. Validate
                # every retained copy, not the union of their widget IDs.
                for destination in destinations:
                    for receiver in receivers:
                        if any(receiver not in defined for defined in widgets[destination]):
                            gaps.append(MissingEdge(key, 'dashboard widget', receiver,
                                                    'dashboard navigation destination widget', 'inert'))
        for gap in dict.fromkeys(gaps):
            graph.missing.append(gap)
            runlog.content_id(gap.ident)
            runlog.detail('ref.missing', source_key=key, wants=gap.kind,
                          ident=gap.ident, via=gap.via, reason=missing_reason(gap))


def _spelling(ident: str) -> str:
    """How the export wrote this reference. Which spelling was used is half of
    what makes a missing edge diagnosable: an 8.x document names a super metric
    where a 9.x one gives its uuid, and the two fail differently."""
    return "uuid" if _UUID_SHAPE.match(str(ident)) else "name"


_UUID_SHAPE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

def _add_rule_template_refs(found: Sequence[Container], graph: Graph) -> None:
    """``ruleNameToTemplateNameMap`` is a container-level table, so the edge
    it describes is added once the rules are nodes."""
    for container in found:
        if not isinstance(container, _containers.NotificationRulesContainer):
            continue
        raw = _containers.rawdoc.member(container.block_members, "ruleNameToTemplateNameMap")
        if raw is None:
            continue
        try:
            doc = json.loads(raw.raw(container.text))
        except ValueError:
            continue
        pairs: List[Tuple[str, str]] = []
        for block in doc if isinstance(doc, list) else []:
            entry = block.get("entry") if isinstance(block, dict) else None
            items = entry if isinstance(entry, list) else ([entry] if isinstance(entry, dict) else [])
            for item in items:
                strings = item.get("string") if isinstance(item, dict) else None
                if isinstance(strings, list) and len(strings) == 2:
                    pairs.append((str(strings[0]), str(strings[1])))
        # Several objects can share a display name, so this is a list per
        # name, not a dict keyed by it: a last-wins dict silently picked one
        # rule of several sharing a name and left the rest without the edge.
        by_name: Dict[Tuple[str, str], List[Node]] = {}
        for node in graph.nodes.values():
            by_name.setdefault((node.kind, node.name), []).append(node)
        for rule_name, template_name in pairs:
            for rule in by_name.get(("notificationrule", rule_name), []):
                # The reference carries the template's *name*, not the ident of
                # whichever node happened to be found first. Resolution then
                # does what it does for every other by-name reference: carry
                # every object that answers to the name, report the ambiguity,
                # and report a miss when nothing does.
                ref = Ref("notificationtemplate", template_name,
                          "ruleNameToTemplateNameMap")
                if ref not in rule.refs:
                    rule.refs.append(ref)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def render_tree(graph: Graph, roots: Optional[Sequence[Node]] = None,
                max_depth: int = 40) -> str:
    """The readable tree: one line per node, children indented under it."""
    lines: List[str] = []
    counts = graph.counts()
    lines.append("items: " + (", ".join(f"{k}={counts[k]}" for k in KIND_ORDER if k in counts)
                              or "none"))
    if graph.hollow_dashboards():
        lines.append(_hollow.summary_line(len(graph.hollow_dashboards())))
    seen_global = set()
    starts = list(roots) if roots is not None else graph.roots()

    def walk(node: Node, depth: int, seen: set) -> None:
        pad = "  " * depth
        lines.append(pad + node.label() + (f" ({_hollow.NOT_FINISHED}; references unknown)" if node.hollow else ""))
        if node.hollow and node.key not in seen:
            for text in _hollow.detail_lines(node.import_attempts, node.waiting_on):
                lines.append(f"{pad}  {text}")
        if node.key in seen or depth >= max_depth:
            if graph.edges.get(node.key):
                lines.append(f"{pad}  (already shown above)")
            return
        seen = seen | {node.key}
        for target in graph.edges.get(node.key, []):
            child = graph.nodes.get(target)
            if child is not None:
                walk(child, depth + 1, seen)
        for gap in graph.missing_for(node.key):
            lines.append(f"{pad}  MISSING {gap.kind} [{gap.ident}] (via {gap.via})")

    for node in starts:
        walk(node, 0, set())
        seen_global.add(node.key)

    shown = _reachable(graph, starts)
    orphans = [n for n in graph.ordered() if n.key not in shown]
    if orphans:
        lines.append("")
        lines.append("also carried, reachable only as a dependency above:")
        for node in orphans:
            lines.append("  " + node.label())
    if graph.missing:
        blocking = [g for g in graph.missing if is_missing_dependency(g)]
        lines.append("")
        lines.append(f"edges to objects a bundle cannot carry: {len(graph.missing)}"
                     + (f", of which {len(blocking)} are missing dependencies: a build "
                        "refuses any selection that depends on one" if blocking else ""))
        for gap in graph.missing:
            lines.append("  " + ("MISSING DEPENDENCY " if is_missing_dependency(gap)
                                 else "referenced but not carried: ")
                         + missing_line(graph, gap))
    if graph.ambiguous:
        lines.append("")
        lines.append(f"references by name that several objects answer to: {len(graph.ambiguous)}")
        for note in graph.ambiguous:
            lines.append(f"  {note.text}")
    if graph.unhandled:
        lines.append("")
        lines.append(f"field values in a shape this tool does not read: {len(graph.unhandled)}")
        for note in graph.unhandled:
            lines.append(f"  {note.text}")
    if graph.unknown_members:
        lines.append("")
        lines.append("members this tool does not understand (never carried unless selected, "
                     "and they cannot be selected): " + ", ".join(graph.unknown_members))
    return "\n".join(lines) + "\n"


# Policies are never carried. Other references may be non-blocking when
# evidence supports a dangling source reference or an inert navigation link.
NOT_A_DEPENDENCY: Dict[str, str] = {
    "policy": ("policies.xml is in the export but is a member this tool never carries "
               "into a bundle; check the group policy assignment and super metric enablement on the target"),
}


def is_missing_dependency(gap: MissingEdge) -> bool:
    """Whether a bundle built without this target would break on the target,
    which is what makes a build refuse the selection."""
    return gap.kind not in NOT_A_DEPENDENCY and gap.classification == 'blocking'


def missing_reason(gap: MissingEdge) -> str:
    """Why the bundle will not hold this, in the words that are true of it,
    and what follows from that.

    A policy is in the export; it is the bundle that will not hold it, and
    every instance has policies, so that is information. Everything else is
    not in this export, and nothing in an export says whether it ships with
    the product or was left out, so the line says why the build refuses it
    rather than printing "not in this export" and letting the admin guess.
    """
    if gap.classification == 'inferred_dangling':
        effect = ('the widget may show that the view does not exist' if gap.kind == 'view'
                  else 'the navigation link may be absent')
        return runlog.prose('inferred to be already missing on the source because this export includes '
                            'this content type; the export may be incomplete, so verify the source. '
                            + effect + ' unless the target has it')
    if gap.classification == 'target_binding':
        return runlog.prose('this Container object is not in the custom groups export; the dashboard may stay loading unless the target has it')
    if gap.classification == 'inert':
        return runlog.prose('this navigation widget reference is inert; the affected link or selection may not work')
    if gap.classification == 'source_builtin':
        return runlog.prose('the source has it, and an export of custom content leaves it out, so it comes '
                            'with VCF Operations or a management pack; the target needs the same one')
    if gap.classification == 'source_object':
        return runlog.prose('the source says this is an object, not content; objects are not moved, so '
                            'the widget has to be pointed at an object on the target')
    if gap.classification == 'source_gone':
        return runlog.prose('the source does not have it either, so what uses it is already broken there')
    if gap.classification == 'source_profile':
        return runlog.prose('the source has this capacity profile and the export does not hold it; '
                            'the target needs a profile like it')
    if gap.classification == 'manual_file':
        return runlog.prose('a text widget shows a file kept on the source; an export does not carry '
                            'that file, so it has to be added on the target by hand')
    if gap.classification == 'profile_not_carried':
        return runlog.prose('this capacity profile is not among the custom profiles in this export; it '
                            'comes with VCF Operations, was left out of the export, or was deleted on the source')
    if gap.classification == 'config_not_carried':
        return runlog.prose('the widget names a configuration file this export does not hold; if the '
                            'export holds configuration files it is already missing on the source, and '
                            'if it holds none, export them as well; the widget may show nothing')
    if gap.kind in NOT_A_DEPENDENCY:
        return runlog.prose(NOT_A_DEPENDENCY[gap.kind])
    if gap.kind == 'dashboard widget':
        return runlog.prose('the navigation names a widget absent from its dashboard; '
                            'repair the link on the source and export again, or remove '
                            'the affected dashboard from the selection; bundle creation is blocked')
    if gap.kind == 'dashboard navigation':
        return runlog.prose('the navigation structure cannot be resolved; repair the '
                            'link on the source and export again; bundle creation is blocked')
    if gap.kind == 'view' and gap.source_key.startswith('report:'):
        return runlog.prose('a report section names a view absent from this export; '
                            'export it as well or remove the report from the selection; '
                            'bundle creation is blocked')
    if gap.kind == 'dashboard':
        return runlog.prose('the referenced dashboard is absent from this export; '
                            'export it as well or remove the dashboard that needs it; '
                            'bundle creation is blocked even if it may exist on the target')
    if gap.kind in ("outboundsetting", "notificationtemplate"):
        what = ("an outbound setting is the admin's own endpoint configuration"
                if gap.kind == "outboundsetting"
                else "a payload template is the admin's own")
        return runlog.prose(f"it is not in this export; {what}, not something every "
                            "instance ships with, so the rule that names it cannot be "
                            "carried without it")
    return runlog.prose(f"it is not in this export; completeness has not been established for "
                        f"this {gap.kind}, so one that ships with the product or a management pack "
                        "cannot be distinguished from one left out of the export, and a bundle "
                        "built without it is refused rather than guessed at")



def human_missing_line(graph: Graph, gap: MissingEdge) -> str:
    """Describe an unresolved reference without internal field names."""
    node = graph.nodes.get(gap.source_key)
    source = object_label(graph, node) if node else 'Selected content'
    via = gap.via
    if via.startswith('widget ') and via.endswith(' viewDefinitionId'):
        widget = via[len('widget '):-len(' viewDefinitionId')]
        subject = f'Dashboard {source}, widget {widget}: the view is missing from the export'
    elif gap.kind == 'dashboard' and via.startswith('navigation from widget '):
        widget = via[len('navigation from widget '):]
        subject = f'Dashboard {source}, widget {widget}: a linked dashboard is missing from the export'
    elif gap.kind == 'dashboard widget':
        subject = f'Dashboard {source}: a navigation link refers to a missing widget'
    elif gap.kind == 'view' and node and node.kind == 'report':
        subject = f'Report {source}: a required view is missing from the export'
    elif gap.kind == 'policy':
        subject = f'{source}: check the policy assignment on the target'
    elif gap.kind == 'widgetfile':
        return (f'{source}: a text widget shows the file {gap.ident}, which an export does not carry. '
                'Add that file on the target by hand.')
    else:
        kind = {'supermetric': 'super metric', 'customgroup': 'custom group',
                'outboundsetting': 'outbound setting', 'notificationtemplate': 'notification template',
                'customprofile': 'custom profile', 'configfile': 'configuration file'}.get(gap.kind, gap.kind)
        name = (f' {gap.ident}' if gap.kind == 'supermetric' and not _UUID_SHAPE.match(gap.ident) else '')
        if gap.kind == 'configfile':
            name = ' ' + gap.ident.split('/', 1)[-1]
        if gap.name:
            name = ' ' + gap.name
        subject = f'{source}: a required {kind}{name} is missing from the export'
    if gap.classification == 'source_builtin':
        return (subject + '. The source has it, so it comes with VCF Operations or a management pack. '
                'Check that the target has it too.')
    if gap.classification == 'source_object':
        return (subject + '. The source says it is an object, not content. Point the widget at an '
                'object on the target.')
    if gap.classification == 'source_gone':
        return subject + '. The source does not have it either, so this is already broken there.'
    if gap.classification == 'source_profile':
        return (subject + '. The source has it, so the target needs a capacity profile like it. '
                'Create it there if it is missing.')
    if gap.classification == 'profile_not_carried':
        return (subject + '. If it is a profile that comes with VCF Operations, nothing needs doing. '
                'Otherwise create it on the target.')
    if gap.classification == 'config_not_carried':
        if graph.counts().get('configfile'):
            return subject + '. It is most likely already missing on the source. Check the widget on the target.'
        return (subject + '. This export holds no configuration files: export them as well, or check '
                'the widget on the target.')
    if gap.classification == 'inferred_dangling':
        return subject + '. This may already be missing on the source. This is an inference; the export may be incomplete. Check the source and target.'
    if gap.classification == 'inert':
        return subject + '. The link may not work; check it on the target.'
    if gap.classification == 'target_binding':
        return subject + '. The dashboard may remain loading unless the object exists on the target.'
    if gap.kind == 'policy':
        return subject + '.'
    return subject + '. Export the required content or remove the affected selection.'

def missing_line(graph: "Graph", gap: MissingEdge) -> str:
    """One line naming a missing edge: what, wanted by whom, via which field,
    and why. The same line in ``tree``, in the build report and in a refusal,
    so an admin can match them up."""
    source = graph.nodes.get(gap.source_key)
    return (f"{gap.kind} [{gap.ident}] wanted by "
            f"{source.label() if source else gap.source_key} (via {gap.via}); "
            f"{missing_reason(gap)}")


def _reachable(graph: Graph, starts: Sequence[Node]) -> set:
    """Every node key reachable from *starts*, computed once."""
    stack = [n.key for n in starts]
    seen: set = set()
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(graph.edges.get(current, []))
    return seen


def as_dict(graph: Graph) -> dict:
    return {
        "counts": graph.counts(),
        "dashboards_not_finished_on_source": len(graph.hollow_dashboards()),
        "dashboard_bindings": graph.dashboard_bindings,
        "nodes": [n.as_dict() for n in graph.ordered()],
        "edges": {k: v for k, v in sorted(graph.edges.items()) if v},
        "roots": [n.key for n in graph.roots()],
        "missing": [{"source": m.source_key, "kind": m.kind, "ident": m.ident, "via": m.via,
                     "missing_dependency": is_missing_dependency(m), "classification": m.classification,
                     "reason": str(missing_reason(m))}
                    for m in graph.missing],
        "ambiguous": [n.text for n in graph.ambiguous],
        "unhandled_shapes": [n.text for n in graph.unhandled],
        "unknown_members": list(graph.unknown_members),
    }
