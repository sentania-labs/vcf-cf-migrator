"""The export's containers, and how to write a smaller one of each.

An export does not store one object per file. All 181 views in one corpus zip
live in a single ``views.zip/content.xml``; all 99 super metrics live in one
``supermetrics.json``; an owner's dashboards share one inner zip. Subsetting
therefore means rebuilding the container and copying the documents, which is
exactly the split the spec draws: "Rewriting the container is expected.
Rewriting a document is not."

Every class here does the same two things:

* ``entries()``: what objects the container carries, each with the raw bytes
  of its own document as the export holds them (``rawdoc`` does the slicing).
* ``rebuild(indexes)``: a fresh container holding only those entries, each
  document copied byte for byte.

Container-level tables and localization are narrowed when their association
with selected objects is known. Unattributed material is retained and reported.
Other scaffolding is copied unchanged.

Containers are recognised by content, never by member name, because UI
exports and API exports name members differently. The member name the source
used is kept and reused, so a bundle looks like the export it came from.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from vcfcf_migrator import rawdoc
from vcfcf_migrator.rawdoc import RawDocError

# The export format marker: <digits>L.v1, identical across every corpus zip.
# It is scaffolding the bundle writer copies, not content and not unknown.
MARKER_RE = re.compile(r"^\d+L\.v\d+$")

# The alertContent document, its three wrappers and the kind each carries.
# A Recommendation element is a definition only when it is not a reference:
# an AlertDefinition wraps its references in a <Recommendations> of its own,
# and those carry ``ref`` where a definition carries ``key``.
_IS_DEFINITION = lambda attrib: not attrib.get("ref")  # noqa: E731

ALERT_CONTENT_TAGS = (
    ("SymptomDefinitions", "SymptomDefinition", "symptom", None),
    ("AlertDefinitions", "AlertDefinition", "alert", None),
    ("Recommendations", "Recommendation", "recommendation", _IS_DEFINITION),
)


# Configuration files: one zip member per file, in a folder that says what the
# file is for. A file has no signature of its own (it is whatever XML, JSON or
# text its reader wants), so the folder is the only thing that types it, and it
# is part of the file's identity on import. These three folder names are the
# ones real exports use (8.18.7, two 9.0.2 instances and a 9.1.1); the manifest
# counts exactly the files under them as ``configFiles``. A folder no export on
# hand has shown is not guessed at: its members stay "carried, not inspected".
CONFIG_FILE_FOLDERS = {
    "reskndmetric": "Metric configuration",
    "topowidget": "Topology widget configuration",
    "solutionconfig": "Management pack configuration",
}
# The descriptions people gave their configuration files, keyed
# ``<folder>.<file name>``. Scaffolding: narrowed to the files a bundle carries.
CONFIG_FILE_DESCRIPTIONS = "configfiledescriptions.json"


def config_file_folder(name: str) -> str:
    """The configuration-file folder *name* sits directly under, or ``""``."""
    folder, sep, rest = name.partition("/")
    if sep and rest and "/" not in rest and folder in CONFIG_FILE_FOLDERS:
        return folder
    return ""


# Every zip entry this tool writes carries this timestamp instead of the clock.
# A zip entry's stored time is not content and no import reads it, but leaving
# it as "now" means two builds of the same selection differ in bytes, which
# costs the one comparison that proves the page and the command line write the
# same bundle. 1980-01-01 is the earliest a zip can express.
ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


def zip_directory_entry(name: str) -> zipfile.ZipInfo:
    """A zip directory entry: zero length, stored, name ending in ``/``.

    VCF Operations refuses a bundle whose content sits under ``dashboards/``
    and ``dashboardsharings/`` without those two entries, with
    ``INVALID_FILE_FORMAT`` and an empty operation list, before it reads any
    document. The factory's own packager writes them for the same reason
    (``vcfcf_core/dashboards/packager.py``: "Explicit directory entries mirror
    the real export shape", above a docstring recording an earlier version
    rejected with that code).

    Stored, with the directory bit set. That is not what an export writes: a
    real export's entries are deflated with external_attr 0, because Java wrote
    them. It is what the packager writes, and what a bundle this tool built was
    imported with, so it is the shape with evidence behind it rather than the
    shape that matches the export byte for byte. What matters to the importer
    is that the entry exists.
    """
    info = zipfile.ZipInfo(name if name.endswith("/") else name + "/",
                           date_time=ZIP_EPOCH)
    info.compress_type = zipfile.ZIP_STORED
    info.external_attr = (0o40700 << 16) | 0x10  # directory bit, both conventions
    info.create_system = 3
    return info


def zip_entry(name: str) -> zipfile.ZipInfo:
    """A deflated entry at a fixed timestamp, so a bundle is reproducible.

    ``create_system`` is pinned too. ``ZipInfo`` sets it to 0 on Windows and 3
    everywhere else, so without this the Windows binary and the Linux binary
    write bundles that differ in bytes for the same selection, and an admin
    comparing hashes across the three shipped binaries would be chasing a
    field no importer reads. 3 is Unix, which is what every bundle written so
    far carries.
    """
    info = zipfile.ZipInfo(name, date_time=ZIP_EPOCH)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o600 << 16
    info.create_system = 3
    return info


@dataclass
class Entry:
    """One object inside a container, with its document as exported."""
    kind: str
    ident: str        # uuid where the export carries one, else a stable stand-in
    name: str
    uuid: str         # "" when the export carries no uuid for this kind
    index: int        # position inside its container
    raw: bytes        # the document, byte for byte as the export holds it
    owner: str = ""   # dashboards only: the owner member the copy sits under


class Container:
    """Base class: a zip member carrying many objects of one or more kinds."""

    member: str
    kinds: Tuple[str, ...]

    def entries(self) -> List[Entry]:
        raise NotImplementedError

    def rebuild(self, indexes: Sequence[int],
                carried_names: Optional[Dict[str, set]] = None) -> bytes:
        """A fresh container holding only *indexes*, documents copied.

        *carried_names* is what the whole bundle carries, by kind, for the one
        container that needs to look outside itself: the rule-to-template name
        map lives in ``notificationrules.json`` but the templates it names
        usually live in ``payloadtemplates.json``.
        """
        raise NotImplementedError


def _localization_keys(raw, kind):
    """Explicit localization keys used by one parsed document."""
    if kind == 'view':
        import xml.etree.ElementTree as ET
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            return set()
        return {v for el in root.iter() for k, v in el.attrib.items()
                if k.lower() == 'localizationkey' and v}
    try:
        doc = json.loads(raw)
    except ValueError:
        return set()
    from vcfcf_migrator.graph import _json_strings
    return {v for k, v in _json_strings(doc, skip_prose=False)
            if k.lower() == 'localizationkey' and v}



def _split_records(text):
    return re.findall(r'[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+', text)


def _continued_property(line):
    body = line.rstrip('\r\n')
    return (len(body) - len(body.rstrip('\\'))) % 2 == 1


def _property_key(record):
    """Return a property's key spelling without including its value."""
    logical = ''
    for index, line in enumerate(_split_records(record)):
        part = line.rstrip('\r\n').lstrip(' \t\f')
        if _continued_property(part):
            part = part[:-1]
        logical += part
    escaped = False
    for index, char in enumerate(logical):
        if not escaped and (char in '=:' or char.isspace()):
            return logical[:index]
        escaped = char == '\\' and not escaped
    return logical

def _prune_properties(data, entries, selected, kind, member, notes):
    """Keep selected and unattributed properties; drop only known other keys."""
    selected = set(selected)
    explicit = [_localization_keys(entry.raw, kind) for entry in entries]
    lines = _split_records(data.decode('latin-1'))
    records = []
    for line in lines:
        if (records and not records[-1].lstrip(' \t\f').startswith(('#', '!'))
                and _continued_property(records[-1])):
            records[-1] += line
        else:
            records.append(line)
    kept = []
    dropped = []
    unknown = []
    for record in records:
        stripped = record.lstrip(' \t\f')
        if not stripped.strip(' \t\f\r\n') or stripped.startswith(('#', '!')):
            kept.append(record)
            continue
        if '\\' in record:
            kept.append(record)
            unknown.append(_property_key(record) or '(unnamed entry)')
            continue
        key = re.split(r'[ \t\f\r\n=:]', stripped, maxsplit=1)[0]
        matches = set()
        for i, entry in enumerate(entries):
            ident = entry.ident
            if key in explicit[i] or (
                ident and len(ident) >= 4 and re.search(
                    r'(?<![A-Za-z0-9])' + re.escape(ident) + r'(?![A-Za-z0-9])', key)):
                matches.add(i)
        if matches and matches.isdisjoint(selected):
            dropped.append(key)
        else:
            kept.append(record)
            if not matches:
                unknown.append(key)
    if dropped:
        notes.append(f'{member}: pruned {len(dropped)} localization keys for unselected objects: '
                     + ', '.join(dict.fromkeys(dropped)))
    if unknown:
        notes.append(f'{member}: kept unattributed localization keys: ' + ', '.join(dict.fromkeys(unknown)))
    return ''.join(kept).encode('latin-1')


# ---------------------------------------------------------------------------
# XML containers
# ---------------------------------------------------------------------------

class XmlElementContainer(Container):
    """``views.zip``, ``reports.zip`` and the three ``alertContent`` files.

    When the XML is in a nested zip, unrelated siblings are copied. View
    localization keys tied only to unselected views are removed; keys that
    cannot be attributed are retained and reported.
    """

    def __init__(self, member: str, data: bytes, tag: str, kind: str,
                 inner: Optional[str] = None, id_attr: str = "id",
                 name_path: Optional[str] = None, name_attr: Optional[str] = None,
                 uuid_is_ident: bool = True, siblings: Optional[Dict[str, bytes]] = None):
        self.member = member
        self.siblings = dict(siblings or {})
        self.kinds = (kind,)
        self.kind = kind
        self.data = data
        self.tag = tag
        self.inner = inner
        self.id_attr = id_attr
        self.name_path = name_path
        self.name_attr = name_attr
        self.uuid_is_ident = uuid_is_ident
        self.container = rawdoc.xml_container(data, [tag])

    def entries(self) -> List[Entry]:
        import xml.etree.ElementTree as ET

        out: List[Entry] = []
        for i, el in enumerate(self.container.elements):
            ident = el.attrib.get(self.id_attr, "")
            name = el.attrib.get(self.name_attr or "", "") if self.name_attr else ""
            if not name and self.name_path:
                try:
                    parsed = ET.fromstring(el.raw(self.data))
                except ET.ParseError:
                    parsed = None
                if parsed is not None:
                    name = (parsed.findtext(self.name_path) or "").strip()
            out.append(Entry(kind=self.kind, ident=ident, name=name or "(unnamed)",
                             uuid=ident if self.uuid_is_ident else "",
                             index=i, raw=el.raw(self.data)))
        return out

    def rebuild(self, indexes: Sequence[int], carried_names=None) -> bytes:
        self.notes = []
        picked = [self.container.elements[i] for i in sorted(indexes)]
        xml = self.container.rebuild(picked, self.data)
        if self.inner is None:
            return xml
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(zip_entry(self.inner), xml)
            for name, data in self.siblings.items():
                if self.kind == 'view' and name.endswith('.properties'):
                    data = _prune_properties(data, self.entries(), indexes, 'view',
                                             self.member + '/' + name, self.notes)
                z.writestr(zip_entry(name), data)
        return buf.getvalue()


class AlertContentContainer(Container):
    """One ``alertContent`` document that may carry symptoms, alerts and
    recommendations at once (the corpus splits them across three members, but
    the format does not require that)."""

    def __init__(self, member: str, data: bytes, tags: Sequence[Tuple]):
        self.member = member
        self.data = data
        self.parts: List[Tuple[str, str, rawdoc.XmlContainer]] = []
        for wrapper, tag, kind, where in tags:
            container = rawdoc.xml_container(data, [tag], parent=wrapper, where=where)
            if container.elements:
                self.parts.append((tag, kind, container))
        self.kinds = tuple(kind for _tag, kind, _c in self.parts)

    def entries(self) -> List[Entry]:
        out: List[Entry] = []
        index = 0
        for _tag, kind, container in self.parts:
            for el in container.elements:
                ident = el.attrib.get("id") or el.attrib.get("key") or ""
                name = el.attrib.get("name") or ""
                if not name and kind == "recommendation":
                    import xml.etree.ElementTree as ET
                    try:
                        name = (ET.fromstring(el.raw(self.data)).findtext("Description") or "").strip()
                    except ET.ParseError:
                        name = ""
                out.append(Entry(kind=kind, ident=ident, name=name or "(unnamed)",
                                 uuid=ident, index=index, raw=el.raw(self.data)))
                index += 1
        return out

    def rebuild(self, indexes: Sequence[int], carried_names=None) -> bytes:
        wanted = set(indexes)
        # One rebuilt document with each wrapper that still has something in
        # it, in the order the source wrote them.
        parts = []
        index = 0
        first_container = self.parts[0][2]
        for _tag, _kind, container in self.parts:
            picked = []
            for el in container.elements:
                if index in wanted:
                    picked.append(el)
                index += 1
            if picked:
                parts.append((container, picked))
        if not parts:
            return b""
        body = []
        for container, picked in parts:
            # Only the innermost wrapper differs between the parts; the root
            # start tag is shared, so it is written once around them all.
            body.append(container.open_tags[-1])
            body.append(b"\n")
            for el in picked:
                body.append(el.raw(self.data))
                body.append(b"\n")
            body.append(container.close_tags[0])
            body.append(b"\n")
        out = [first_container.prologue, first_container.open_tags[0], b"\n"]
        out.extend(body)
        out.append(first_container.close_tags[-1])
        out.append(b"\n")
        return b"".join(out)


class ConfigFileContainer(Container):
    """One configuration file: ``reskndmetric/<name>.xml`` and its siblings.

    The export stores each file as its own member, so the container *is* the
    document and a rebuild hands back the bytes it was given. Identity is the
    member name, folder included: two folders can hold a file of the same
    name, and the folder decides which screen of VCF Operations it lands on.
    """

    kinds = ("configfile",)

    def __init__(self, member: str, data: bytes):
        self.member = member
        self.data = data
        self.folder = config_file_folder(member)
        self.file_name = member.split("/", 1)[1]

    def entries(self) -> List[Entry]:
        return [Entry("configfile", self.member, self.file_name, "", 0, self.data)]

    def rebuild(self, indexes: Sequence[int], carried_names=None) -> bytes:
        return self.data if 0 in set(indexes) else b""


def narrow_config_descriptions(data: bytes, carried_members) -> Optional[bytes]:
    """``configfiledescriptions.json`` with only the carried files in it, each
    description copied as the export wrote it. ``None`` when nothing is left
    or the member is not the ``{"<folder>.<file>": "<text>"}`` object the one
    export that carries it (8.18.7) writes."""
    try:
        text = data.decode("utf-8")
        members = rawdoc.json_members(text)
    except (UnicodeDecodeError, RawDocError):
        return None
    wanted = {name.replace("/", ".", 1) for name in carried_members}
    pairs = [(value.key or "", value.raw(text)) for value in members if value.key in wanted]
    if not pairs:
        return None
    return rawdoc.build_object(pairs).encode("utf-8")


# ---------------------------------------------------------------------------
# JSON containers
# ---------------------------------------------------------------------------

class JsonContainer(Container):
    """Shared plumbing: the member decoded once as UTF-8, sliced by
    ``rawdoc`` so every value re-encodes to the bytes it came from."""

    def __init__(self, member: str, data: bytes):
        self.member = member
        self.data = data
        try:
            self.text = data.decode("utf-8")
        except UnicodeDecodeError as e:
            raise RawDocError(f"{member} is not UTF-8: {e}") from e

    def _raw(self, value: rawdoc.RawValue) -> bytes:
        return value.raw(self.text).encode("utf-8")


class SuperMetricsContainer(JsonContainer):
    """``supermetrics.json``: a flat object keyed by super metric uuid."""

    kinds = ("supermetric",)

    def __init__(self, member: str, data: bytes):
        super().__init__(member, data)
        self.members = rawdoc.json_members(self.text)

    def entries(self) -> List[Entry]:
        out: List[Entry] = []
        for i, value in enumerate(self.members):
            try:
                doc = json.loads(value.raw(self.text))
            except ValueError:
                doc = {}
            name = str(doc.get("name") or "(unnamed)") if isinstance(doc, dict) else "(unnamed)"
            out.append(Entry("supermetric", value.key or "", name, value.key or "", i,
                             self._raw(value)))
        return out

    def rebuild(self, indexes: Sequence[int], carried_names=None) -> bytes:
        pairs = [(self.members[i].key or "", self.members[i].raw(self.text)) for i in sorted(indexes)]
        return rawdoc.build_object(pairs).encode("utf-8")


class CustomGroupsContainer(JsonContainer):
    """``customgroups.json``: ``customGroups[]`` plus a ``customGroupTypes``
    registry. The groups carry no uuid on any corpus export, so the group's
    name is its identity."""

    kinds = ("customgroup",)

    def __init__(self, member: str, data: bytes):
        super().__init__(member, data)
        self.top = rawdoc.json_members(self.text)
        groups = rawdoc.member(self.top, "customGroups")
        self.items = rawdoc.json_items(self.text, groups.start) if groups else []

    def entries(self) -> List[Entry]:
        out: List[Entry] = []
        for i, value in enumerate(self.items):
            try:
                doc = json.loads(value.raw(self.text))
            except ValueError:
                doc = {}
            name = str(doc.get("name") or "(unnamed)") if isinstance(doc, dict) else "(unnamed)"
            uuid = ""
            if isinstance(doc, dict) and isinstance(doc.get("id"), str):
                uuid = doc["id"]
            out.append(Entry("customgroup", uuid or name, name, uuid, i, self._raw(value)))
        return out

    def rebuild(self, indexes: Sequence[int], carried_names=None) -> bytes:
        self.notes = []
        picked = rawdoc.build_array([self.items[i].raw(self.text) for i in sorted(indexes)])
        docs = [json.loads(self.items[i].raw(self.text)) for i in indexes]
        types = {doc.get('resourceKind') for doc in docs if isinstance(doc, dict)}
        unknown_type = not all(isinstance(doc, dict) and doc.get('resourceKind') for doc in docs)
        pairs = []
        for value in self.top:
            raw = value.raw(self.text)
            if value.key == 'customGroups':
                raw = picked
            elif value.key == 'customGroupTypes' and not unknown_type:
                items = rawdoc.json_items(self.text, value.start)
                kept = []
                removed = []
                for item in items:
                    doc = json.loads(item.raw(self.text))
                    if not isinstance(doc, dict) or not doc.get('resourceKind') or doc['resourceKind'] in types:
                        kept.append(item.raw(self.text))
                    else:
                        removed.append(str(doc['resourceKind']))
                if removed:
                    self.notes.append(f'{self.member}: pruned {len(removed)} unused custom group types: '
                                      + ', '.join(removed))
                raw = rawdoc.build_array(kept)
            elif value.key == 'customGroupTypes' and unknown_type:
                self.notes.append(f'{self.member}: kept custom group types because a selected group has no type')
            pairs.append((value.key or '', raw))
        return rawdoc.build_object(pairs).encode("utf-8")


class OutboundSettingsContainer(JsonContainer):
    """``outboundsettings.json``: ``plugins[]``, plus ``serviceCredentials``
    and ``exportId``. Values ride through untouched, encrypted ones included
    (spec: the tool never decrypts, edits or strips them). Plugins carry no
    uuid, so identity is ``<pluginType>/<pluginName>``."""

    kinds = ("outboundsetting",)

    def __init__(self, member: str, data: bytes):
        super().__init__(member, data)
        self.top = rawdoc.json_members(self.text)
        plugins = rawdoc.member(self.top, "plugins")
        self.items = rawdoc.json_items(self.text, plugins.start) if plugins else []

    def entries(self) -> List[Entry]:
        out: List[Entry] = []
        for i, value in enumerate(self.items):
            try:
                doc = json.loads(value.raw(self.text))
            except ValueError:
                doc = {}
            doc = doc if isinstance(doc, dict) else {}
            cfg = doc.get("pluginConfig") if isinstance(doc.get("pluginConfig"), dict) else {}
            ptype = str(doc.get("pluginType") or "unknown")
            pname = str(cfg.get("pluginName") or doc.get("pluginName") or "(unnamed)")
            out.append(Entry("outboundsetting", f"{ptype}/{pname}", f"{pname} ({ptype})",
                             str(cfg.get("id") or doc.get("id") or ""), i, self._raw(value)))
        return out

    def rebuild(self, indexes: Sequence[int], carried_names=None) -> bytes:
        picked = rawdoc.build_array([self.items[i].raw(self.text) for i in sorted(indexes)])
        pairs = [(v.key or "", picked if v.key == "plugins" else v.raw(self.text))
                 for v in self.top]
        return rawdoc.build_object(pairs).encode("utf-8")


class DashboardsContainer(JsonContainer):
    """A dashboard document, in every shape an export writes one.

    Three shapes, all carrying the same ``{"entries": {...}, "dashboards":
    [...], "uuid": "..."}`` document and all read by ``read_export``, so all
    three are read here too: an API export's ``dashboards/<ownerUserId>``
    inner zip, a UI export's arbitrarily named archive holding
    ``dashboard/dashboard.json``, and that JSON as a bare top-level member.
    Reading fewer here than ``inspect`` lists is how ``tree`` came to see no
    dashboard in an export ``inspect`` had just listed dashboards from.

    Dashboard documents stay byte-exact. Shared resource tables and
    attributable localization are narrowed to the carried dashboards.
    """

    kinds = ("dashboard",)
    INNER = "dashboard/dashboard.json"

    def __init__(self, member: str, data: bytes, owner: str = "",
                 archive: bool = True):
        self.member = member
        self.owner = owner
        self.archive = archive
        self.extra: Dict[str, bytes] = {}
        if archive:
            found = _dashboard_json(data)
            if found is None:
                raise RawDocError(f"{member} is not a dashboard archive")
            _inner_name, inner, self.extra = found
        else:
            inner = data
        JsonContainer.__init__(self, member, inner)
        self.top = rawdoc.json_members(self.text)
        dashboards = rawdoc.member(self.top, "dashboards")
        if dashboards is None:
            raise RawDocError(f"{member} carries no dashboards array")
        self.items = rawdoc.json_items(self.text, dashboards.start)

    def entries(self) -> List[Entry]:
        out: List[Entry] = []
        for i, value in enumerate(self.items):
            try:
                doc = json.loads(value.raw(self.text))
            except ValueError:
                doc = {}
            doc = doc if isinstance(doc, dict) else {}
            uuid = str(doc.get("id") or "")
            out.append(Entry("dashboard", uuid, str(doc.get("name") or "(unnamed)"),
                             uuid, i, self._raw(value), owner=self.owner))
        return out

    def rebuild(self, indexes: Sequence[int], carried_names=None) -> bytes:
        from vcfcf_migrator.graph import _json_values, dashboard_tokens
        self.notes = []
        picked = rawdoc.build_array([self.items[i].raw(self.text) for i in sorted(indexes)])
        tokens = {'resource': set(), 'resourceKind': set()}
        for i in indexes:
            dashboard = json.loads(self.items[i].raw(self.text))
            for widgets in _json_values(dashboard, 'widgets'):
                if isinstance(widgets, list):
                    for widget in widgets:
                        if isinstance(widget, dict):
                            for kind in tokens:
                                tokens[kind].update(dashboard_tokens(widget, kind))
        pairs = []
        for value in self.top:
            raw = value.raw(self.text)
            if value.key == 'dashboards':
                raw = picked
            elif value.key == 'entries':
                entries = json.loads(raw)
                if isinstance(entries, dict):
                    for kind in tokens:
                        table = entries.get(kind)
                        if not isinstance(table, list):
                            continue
                        kept = [item for item in table if not isinstance(item, dict)
                                or not isinstance(item.get('internalId'), str)
                                or item['internalId'] in tokens[kind]]
                        if len(kept) != len(table):
                            removed = [item for item in table if item not in kept]
                            names = [' / '.join(str(item.get(k)) for k in ('adapterKindKey', 'resourceKindKey', 'name')
                                                if item.get(k)) or 'unnamed item' for item in removed]
                            self.notes.append(f'{self.member}: pruned {len(removed)} unused {kind} entries: '
                                              + ', '.join(names))
                        entries[kind] = kept
                    raw = json.dumps(entries, ensure_ascii=False)
            pairs.append((value.key or '', raw))
        inner = rawdoc.build_object(pairs).encode("utf-8")
        if not self.archive:
            return inner
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(zip_entry(self.INNER), inner)
            for name, data in self.extra.items():
                if name.endswith('.properties'):
                    data = _prune_properties(data, self.entries(), indexes, 'dashboard',
                                             self.member + '/' + name, self.notes)
                z.writestr(zip_entry(name), data)
        return buf.getvalue()


def _nested_list(text: str, entries: List[rawdoc.RawValue], key: str
                 ) -> List[Tuple[int, bool, List[rawdoc.RawValue]]]:
    """Walk ``[{<key>: [...] or {...}}, ...]``, the shape both notification
    members use, and report per outer entry whether the inner value was a
    list, plus the values in it. The shape is preserved on rebuild: 8.x
    writes one object per entry, 9.1.1 writes one entry holding the list."""
    out: List[Tuple[int, bool, List[rawdoc.RawValue]]] = []
    for i, entry in enumerate(entries):
        try:
            members = rawdoc.json_members(text, entry.start)
        except RawDocError:
            continue
        inner = rawdoc.member(members, key)
        if inner is None:
            out.append((i, True, []))
            continue
        head = text[inner.start]
        if head == "[":
            out.append((i, True, rawdoc.json_items(text, inner.start)))
        elif head == "{":
            out.append((i, False, [inner]))
        else:
            out.append((i, True, []))
    return out


class NotificationRulesContainer(JsonContainer):
    """``notificationrules.json``: rules, optionally the templates they use,
    and a rule-name to template-name map.

    The map is the one thing here rebuilt from a parsed value rather than
    copied: it is a lookup table between names, not an object's document, and
    leaving a mapping to an uncarried template in place would point the
    import at something the bundle does not hold.
    """

    kinds = ("notificationrule", "notificationtemplate")

    def __init__(self, member: str, data: bytes):
        super().__init__(member, data)
        # Anything the name map filter could not judge, for the build report.
        self.notes: List[str] = []
        self.top = rawdoc.json_members(self.text)
        block = rawdoc.member(self.top, "NotificationRules")
        self.block = block
        self.block_members = rawdoc.json_members(self.text, block.start) if block else []
        rules = rawdoc.member(self.block_members, "notificationRules")
        self.rule_entries = rawdoc.json_items(self.text, rules.start) if rules else []
        self.rule_slots = _nested_list(self.text, self.rule_entries, "NotificationRule")
        tpls = rawdoc.member(self.block_members, "notificationTemplateDataSet")
        self.tpl_entries = rawdoc.json_items(self.text, tpls.start) if tpls else []
        self.tpl_slots = _nested_list(self.text, self.tpl_entries, "NotificationTemplateData")

    def _flat(self) -> List[Tuple[str, int, int, rawdoc.RawValue]]:
        flat = []
        for entry_i, _is_list, values in self.rule_slots:
            for j, v in enumerate(values):
                flat.append(("notificationrule", entry_i, j, v))
        for entry_i, _is_list, values in self.tpl_slots:
            for j, v in enumerate(values):
                flat.append(("notificationtemplate", entry_i, j, v))
        return flat

    def entries(self) -> List[Entry]:
        out: List[Entry] = []
        for i, (kind, _entry_i, _j, value) in enumerate(self._flat()):
            try:
                doc = json.loads(value.raw(self.text))
            except ValueError:
                doc = {}
            doc = doc if isinstance(doc, dict) else {}
            uuid = _id_text(doc.get("id"))
            name = str(doc.get("Name") or doc.get("name") or "(unnamed)").strip()
            out.append(Entry(kind, uuid or name, name, uuid, i, self._raw(value)))
        return out

    def rebuild(self, indexes: Sequence[int], carried_names=None) -> bytes:
        self.notes = []
        wanted = set(indexes)
        flat = self._flat()
        keep = {(entry_i, j) for i, (kind, entry_i, j, _v) in enumerate(flat)
                if i in wanted and kind == "notificationrule"}
        keep_tpl = {(entry_i, j) for i, (kind, entry_i, j, _v) in enumerate(flat)
                    if i in wanted and kind == "notificationtemplate"}
        kept_rule_names = {json.loads(flat[i][3].raw(self.text)).get("Name")
                           for i, (kind, _e, _j, _v) in enumerate(flat)
                           if i in wanted and kind == "notificationrule"}
        kept_tpl_names = {json.loads(flat[i][3].raw(self.text)).get("Name")
                          for i, (kind, _e, _j, _v) in enumerate(flat)
                          if i in wanted and kind == "notificationtemplate"}
        # The templates a rule maps to usually live in payloadtemplates.json,
        # not here, so a map entry must be judged against what the whole
        # bundle carries. Judging it against this member alone drops every
        # mapping on an export that keeps its templates in the other member.
        if carried_names:
            kept_rule_names |= set(carried_names.get("notificationrule", ()))
            kept_tpl_names |= set(carried_names.get("notificationtemplate", ()))

        block_pairs = []
        for value in self.block_members:
            if value.key == "notificationRules":
                block_pairs.append((value.key, self._rebuild_entries(
                    self.rule_entries, self.rule_slots, "NotificationRule", keep)))
            elif value.key == "notificationTemplateDataSet":
                block_pairs.append((value.key, self._rebuild_entries(
                    self.tpl_entries, self.tpl_slots, "NotificationTemplateData", keep_tpl)))
            elif value.key == "ruleNameToTemplateNameMap":
                rebuilt, notes = _filter_name_map(self.text, value,
                                                  kept_rule_names, kept_tpl_names)
                self.notes.extend(notes)
                block_pairs.append((value.key, rebuilt))
            else:
                block_pairs.append((value.key or "", value.raw(self.text)))
        block_text = rawdoc.build_object(block_pairs)
        pairs = [(v.key or "", block_text if v.key == "NotificationRules" else v.raw(self.text))
                 for v in self.top]
        return rawdoc.build_object(pairs).encode("utf-8")

    def _rebuild_entries(self, entries, slots, key: str, keep) -> str:
        out = []
        for entry_i, is_list, values in slots:
            picked = [v.raw(self.text) for j, v in enumerate(values) if (entry_i, j) in keep]
            if not picked:
                continue
            members = rawdoc.json_members(self.text, entries[entry_i].start)
            pairs = []
            for v in members:
                if v.key == key:
                    pairs.append((key, rawdoc.build_array(picked) if is_list else picked[0]))
                else:
                    pairs.append((v.key or "", v.raw(self.text)))
            out.append(rawdoc.build_object(pairs))
        return rawdoc.build_array(out)


class PayloadTemplatesContainer(JsonContainer):
    """``payloadtemplates.json``:
    ``{"NotificationTemplate": {"notificationTemplateData": [...]}}``."""

    kinds = ("notificationtemplate",)

    def __init__(self, member: str, data: bytes):
        super().__init__(member, data)
        self.top = rawdoc.json_members(self.text)
        block = rawdoc.member(self.top, "NotificationTemplate")
        self.block_members = rawdoc.json_members(self.text, block.start) if block else []
        data_member = rawdoc.member(self.block_members, "notificationTemplateData")
        self.entries_raw = rawdoc.json_items(self.text, data_member.start) if data_member else []
        self.slots = _nested_list(self.text, self.entries_raw, "NotificationTemplateData")

    def _flat(self) -> List[Tuple[int, int, rawdoc.RawValue]]:
        return [(entry_i, j, v) for entry_i, _is_list, values in self.slots
                for j, v in enumerate(values)]

    def entries(self) -> List[Entry]:
        out: List[Entry] = []
        for i, (_e, _j, value) in enumerate(self._flat()):
            try:
                doc = json.loads(value.raw(self.text))
            except ValueError:
                doc = {}
            doc = doc if isinstance(doc, dict) else {}
            uuid = _id_text(doc.get("id"))
            name = str(doc.get("Name") or doc.get("name") or "(unnamed)").strip()
            out.append(Entry("notificationtemplate", uuid or name, name, uuid, i, self._raw(value)))
        return out

    def rebuild(self, indexes: Sequence[int], carried_names=None) -> bytes:
        wanted = set(indexes)
        flat = self._flat()
        keep = {(e, j) for i, (e, j, _v) in enumerate(flat) if i in wanted}
        out = []
        for entry_i, is_list, values in self.slots:
            picked = [v.raw(self.text) for j, v in enumerate(values) if (entry_i, j) in keep]
            if not picked:
                continue
            members = rawdoc.json_members(self.text, self.entries_raw[entry_i].start)
            pairs = []
            for v in members:
                if v.key == "NotificationTemplateData":
                    pairs.append((v.key, rawdoc.build_array(picked) if is_list else picked[0]))
                else:
                    pairs.append((v.key or "", v.raw(self.text)))
            out.append(rawdoc.build_object(pairs))
        block_pairs = [(v.key or "", rawdoc.build_array(out)
                        if v.key == "notificationTemplateData" else v.raw(self.text))
                       for v in self.block_members]
        block_text = rawdoc.build_object(block_pairs)
        pairs = [(v.key or "", block_text if v.key == "NotificationTemplate" else v.raw(self.text))
                 for v in self.top]
        return rawdoc.build_object(pairs).encode("utf-8")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _id_text(value) -> str:
    """An export id as text. 8.x JSON members carry ids as dicts
    (``{"@UUID": "...", "@ObjectType": "..."}``); 9.x carries plain strings."""
    if value is None:
        return ""
    if isinstance(value, dict):
        for key in ("@UUID", "UUID", "uuid", "id", "@id"):
            if value.get(key):
                return str(value[key])
        return ""
    return str(value)


def _filter_name_map(text: str, value: rawdoc.RawValue, rule_names, template_names
                     ) -> Tuple[str, List[str]]:
    """``ruleNameToTemplateNameMap`` with only the pairs both of whose ends
    are carried, and the notes explaining anything it did.

    Three rules, in order of importance. When nothing is dropped, the source's
    own bytes come back untouched, shape and all: 8.x writes ``entry`` as a
    single object where 9.x writes a list, and a select-all must not reshape
    it. When something is dropped, the surviving blocks keep whichever of
    those two shapes the source used, the way ``_nested_list`` does for the
    rules themselves. And anything this tool does not recognise is carried
    through unchanged and named in the build report, never dropped quietly.

    A pair pointing at a template the bundle does not hold would send the
    import looking for something absent, which is the only reason this
    function exists at all.
    """
    raw = value.raw(text)
    notes: List[str] = []
    try:
        blocks = rawdoc.json_items(text, value.start)
    except RawDocError:
        return raw, ["ruleNameToTemplateNameMap is not a JSON array; carried through unchanged"]

    out_blocks: List[str] = []
    dropped = 0
    for block in blocks:
        if text[block.start] != "{":
            out_blocks.append(block.raw(text))
            notes.append("ruleNameToTemplateNameMap: a block that is not an object "
                         "was carried through unchanged")
            continue
        members = rawdoc.json_members(text, block.start)
        entry = rawdoc.member(members, "entry")
        if entry is None:
            out_blocks.append(block.raw(text))
            notes.append("ruleNameToTemplateNameMap: a block with no entry key "
                         "was carried through unchanged")
            continue
        as_list = text[entry.start] == "["
        pairs = rawdoc.json_items(text, entry.start) if as_list else [entry]
        kept: List[str] = []
        for pair in pairs:
            try:
                doc = json.loads(pair.raw(text))
            except ValueError:
                doc = None
            strings = doc.get("string") if isinstance(doc, dict) else None
            if not (isinstance(strings, list) and len(strings) == 2):
                kept.append(pair.raw(text))
                notes.append("ruleNameToTemplateNameMap: a mapping this tool does not "
                             "recognise was carried through unchanged")
                continue
            if strings[0] in rule_names and strings[1] in template_names:
                kept.append(pair.raw(text))
            else:
                dropped += 1
                notes.append(f"ruleNameToTemplateNameMap: dropped the mapping from rule "
                             f"{strings[0]!r} to template {strings[1]!r}, because the "
                             "bundle does not carry both ends")
        if not kept:
            continue
        rebuilt = rawdoc.build_array(kept) if as_list else kept[0]
        out_blocks.append(rawdoc.build_object(
            [(v.key or "", rebuilt if v.key == "entry" else v.raw(text)) for v in members]))

    if dropped == 0 and len(out_blocks) == len(blocks):
        return raw, notes
    return rawdoc.build_array(out_blocks), notes


def _content_xml(member_bytes: bytes) -> Optional[Tuple[str, bytes, Dict[str, bytes]]]:
    """``(inner name, xml bytes, every other member)`` for a nested zip holding
    ``content.xml``. The siblings come back so a rebuild can copy them."""
    try:
        with zipfile.ZipFile(io.BytesIO(member_bytes)) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            for name in names:
                if name.endswith("content.xml"):
                    return name, zf.read(name), {n: zf.read(n) for n in names if n != name}
    except (zipfile.BadZipFile, OSError):
        return None
    return None


def _dashboard_json(member_bytes: bytes) -> Optional[Tuple[str, bytes, Dict[str, bytes]]]:
    """The same, for a nested zip holding ``dashboard/dashboard.json``.

    A UI export writes one, under an arbitrary member name such as
    ``Dashboard-<timestamp>.zip``, where an API export writes
    ``dashboards/<ownerUserId>``. ``read_export`` has always listed both; the
    container layer has to read both or ``inspect`` and ``build`` disagree
    about a shape ``inspect`` claims.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(member_bytes)) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            if "dashboard/dashboard.json" not in names:
                return None
            return ("dashboard/dashboard.json", zf.read("dashboard/dashboard.json"),
                    {n: zf.read(n) for n in names if n != "dashboard/dashboard.json"})
    except (zipfile.BadZipFile, OSError):
        return None


def discover(members: Dict[str, bytes]) -> Tuple[List[Container], List[str]]:
    """Recognise every container in an export's members.

    Returns the containers and the names of the members that carry content
    this tool does not understand. Those are never written into a bundle: the
    spec's "carried, not inspected" listing is what ``inspect`` shows, and a
    member nobody can select is a member nobody asked for.
    """
    containers: List[Container] = []
    unknown: List[str] = []
    for name in sorted(members):
        data = members[name]
        lower = name.lower()
        if name.startswith("dashboards/"):
            try:
                containers.append(DashboardsContainer(name, data, name.split("/", 1)[1]))
            except (KeyError, zipfile.BadZipFile, RawDocError):
                unknown.append(name)
            continue
        if name.startswith("dashboardsharings/") or name == "usermappings.json":
            continue  # dashboard scaffolding, handled by the bundle writer
        if name == "configuration.json" or MARKER_RE.match(name):
            continue  # the manifest and the marker, both written by the builder
        if config_file_folder(name):
            containers.append(ConfigFileContainer(name, data))
            continue
        if name == CONFIG_FILE_DESCRIPTIONS:
            continue  # configuration file scaffolding, narrowed by the bundle writer
        if name == DashboardsContainer.INNER:
            # The dashboard document as a bare top-level member, which a UI
            # export can write; read_export lists it, so it is read here.
            try:
                containers.append(DashboardsContainer(name, data, archive=False))
            except RawDocError:
                unknown.append(name)
            continue
        if lower.endswith(".zip"):
            found = _content_xml(data)
            if found is None:
                # Not a views or reports archive. A UI export's dashboard
                # archive is a zip too, under a name of its own choosing.
                try:
                    containers.append(DashboardsContainer(name, data))
                except RawDocError:
                    unknown.append(name)
                continue
            inner_name, xml, siblings = found
            if b"<ViewDef" in xml:
                containers.append(XmlElementContainer(name, xml, "ViewDef", "view",
                                                      inner=inner_name, name_path="Title",
                                                      siblings=siblings))
            elif b"<ReportDef" in xml:
                containers.append(XmlElementContainer(name, xml, "ReportDef", "report",
                                                      inner=inner_name, name_path="Title",
                                                      siblings=siblings))
            else:
                unknown.append(name)
            continue
        if lower.endswith(".xml"):
            if b"<alertContent" in data[:400]:
                try:
                    container = AlertContentContainer(name, data, ALERT_CONTENT_TAGS)
                except RawDocError:
                    unknown.append(name)
                    continue
                if container.parts:
                    containers.append(container)
                    continue
            if b"<ViewDef" in data:
                containers.append(XmlElementContainer(name, data, "ViewDef", "view",
                                                      name_path="Title"))
                continue
            if b"<customProfileContent" in data[:400]:
                # ``customprofiles.xml``: <customProfileContent><CustomProfiles>
                # <CustomProfile name= profileId= ...>. The root is what is
                # matched: policies.xml names profiles in a CustomProfile
                # element of its own, by reference.
                try:
                    container = XmlElementContainer(name, data, "CustomProfile", "customprofile",
                                                    id_attr="profileId", name_attr="name")
                except RawDocError:
                    unknown.append(name)
                    continue
                if container.container.elements:
                    containers.append(container)
                    continue
            unknown.append(name)
            continue
        if lower.endswith(".json"):
            try:
                doc = json.loads(data)
            except ValueError:
                unknown.append(name)
                continue
            if not isinstance(doc, dict):
                unknown.append(name)
                continue
            try:
                if "customGroups" in doc:
                    containers.append(CustomGroupsContainer(name, data))
                elif "NotificationRules" in doc:
                    containers.append(NotificationRulesContainer(name, data))
                elif "NotificationTemplate" in doc:
                    containers.append(PayloadTemplatesContainer(name, data))
                elif isinstance(doc.get("plugins"), list) and "serviceCredentials" in doc:
                    containers.append(OutboundSettingsContainer(name, data))
                elif doc and all(isinstance(v, dict) and "name" in v for v in doc.values()):
                    containers.append(SuperMetricsContainer(name, data))
                else:
                    unknown.append(name)
            except RawDocError:
                unknown.append(name)
            continue
        unknown.append(name)
    return containers, unknown


def iter_entries(containers: Iterable[Container]) -> Iterable[Tuple[Container, Entry]]:
    for container in containers:
        for entry in container.entries():
            yield container, entry


def documents(members: Dict[str, bytes]) -> Dict[Tuple[str, str, str, str], bytes]:
    """``(member, kind, ident, owner) -> the object's document bytes``.

    The pass-through contract is only a claim until something compares the
    two sides, so this is what both ``corpus-check`` and the test suite use:
    build a bundle, read its documents back, and every one of them must be
    the bytes the source held.
    """
    found, _unknown = discover(members)
    out: Dict[Tuple[str, str, str, str], bytes] = {}
    for container in found:
        for entry in container.entries():
            out[(container.member, entry.kind, entry.ident, entry.owner)] = entry.raw
    return out


def _normalise_xml(data: bytes):
    """An XML document as a comparable tree: tag, attributes, non-blank text
    and children in order. Formatting and whitespace are not part of it,
    because a rebuilt container is allowed to indent differently; structure is
    not allowed to change."""
    import xml.etree.ElementTree as ET

    def walk(el):
        text = (el.text or "").strip()
        return (el.tag, tuple(sorted(el.attrib.items())), text, tuple(walk(c) for c in el))

    return walk(ET.fromstring(data))


def _normalise_member(name: str, data: bytes):
    """One zip member reduced to something two exports can be compared on."""
    if config_file_folder(name):
        return data  # a configuration file is carried whole, whatever it holds
    if name.lower().endswith(".zip") or name.startswith("dashboards/"):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return {n: _normalise_member(n, zf.read(n))
                    for n in sorted(zf.namelist()) if not n.endswith("/")}
    if name.lower().endswith(".xml"):
        return _normalise_xml(data)
    if name.lower().endswith(".json") or name.startswith("dashboardsharings/"):
        return json.loads(data)
    return data


def container_shapes(members: Dict[str, bytes], skip=("configuration.json",)) -> Dict[str, object]:
    """Every member's structure, for comparing a select-all bundle with its
    source. Documents are covered by ``documents()``; this covers the part of
    a container the tool actually rebuilds, which is the part most likely to
    drift. ``configuration.json`` is skipped because it is written fresh on
    purpose.
    """
    out: Dict[str, object] = {}
    for name, data in members.items():
        if name in skip or MARKER_RE.match(name):
            continue
        try:
            out[name] = _normalise_member(name, data)
        except (ValueError, zipfile.BadZipFile):
            continue
    return out
