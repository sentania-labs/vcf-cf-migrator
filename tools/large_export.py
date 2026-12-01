"""An invented content export at the size of a busy VCF Operations.

Every name is made up. It reuses the shapes of ``tools/demo_export.py`` so the
app reads it as a real export, and holds what only shows at volume: more than
a dozen super metrics behind one checklist task, alert definitions that use
symptom definitions the export does not carry (known by ID only, so the same
missing object is shared by many decisions), and lists long enough that a bulk
button has to say how many it adds.

    python tools/large_export.py OUTPUT.zip [dashboards]
"""
from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demo_export as demo  # noqa: E402

ADMIN = demo.ADMIN
TEAMS = ['Capacity', 'Storage', 'Network', 'Compute', 'Database', 'Service desk']
TOPICS = ['cluster headroom', 'datastore growth', 'host hardware', 'VM rightsizing', 'snapshot age',
          'licence use', 'power draw', 'backup windows', 'patch level', 'alert volume']
SITES = ['Austin', 'Leeds', 'Osaka', 'Tulsa']
# How many distinct symptom definitions the alert definitions use without the export carrying them.
MISSING_SYMPTOMS = 7


def _sm(number: int) -> str:
    return demo._id('5', number)


def _view_id(number: int) -> str:
    return demo._id('e', number)


def _view_xml(number: int, super_metrics) -> str:
    columns = [('summary|name', 'Name', True)] + [
        (f'Super Metric|sm_{_sm(n)}', f'Metric {n}', False) for n in super_metrics]
    items = ''.join(
        '<Item><Value><Property name="objectType" value="RESOURCE"/>'
        f'<Property name="attributeKey" value="{key}"/>'
        f'<Property name="isStringAttribute" value="{str(text).lower()}"/>'
        '<Property name="preferredUnitId" value=""/>'
        f'<Property name="isProperty" value="{str(text).lower()}"/>'
        f'<Property name="displayName" value="{label}"/></Value></Item>' for key, label, text in columns)
    return (f'<ViewDef id="{_view_id(number)}"><Title>{SITES[number % 4]} {TOPICS[number % 10]} list '
            f'{number:03d}</Title><Description>Invented.</Description>'
            '<SubjectType adapterKind="VMWARE" resourceKind="ClusterComputeResource" type="self"/>'
            '<Usage>dashboard</Usage><Controls><Control id="attributes-selector_id_1" '
            'type="attributes-selector" visible="false"><Property name="attributeInfos"><List>'
            f'{items}</List></Property></Control></Controls><DataProviders>'
            f'<DataProvider dataType="list-view" id="dp-{_view_id(number)}"/></DataProviders>'
            '<Presentation type="list"/></ViewDef>')


def build(dashboards: int = 60, super_metrics: int = 30, alerts: int = 80) -> bytes:
    views = dashboards * 2
    sm_docs = {}
    for number in range(1, super_metrics + 1):
        sm_docs[_sm(number)] = {
            'name': f'{TEAMS[number % 6]} {TOPICS[number % 10]} ratio {number:03d}',
            'formula': 'avg(${adaptertype=VMWARE, objecttype=HostSystem, attribute=cpu|usage_average, depth=1})',
            'description': '', 'unitId': '', 'resourceKinds': []}
    views_doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Content><Views>'
                 + ''.join(_view_xml(n, [1 + n % super_metrics]) for n in range(1, views + 1))
                 + '</Views></Content>')
    docs = []
    for number in range(1, dashboards + 1):
        widgets = []
        for w in range(2):
            view = 1 + (number * 2 + w - 2) % views
            widget = {'id': demo._id('a', number * 100 + w), 'type': 'View', 'title': f'Widget {w + 1}',
                      'gridsterCoords': demo._box(1 + w * 6, 1, 6, 4),
                      'config': {'title': f'Widget {w + 1}', 'viewDefinitionId': _view_id(view)}}
            widget['config'].update(demo.VC)
            widgets.append(widget)
        docs.append({'id': demo._id('d', number),
                     'name': f'{TEAMS[number % 6]} - {SITES[number % 4]} {TOPICS[number % 10]} {number:03d}',
                     'gridsterMaxColumns': 12, 'widgets': widgets, 'widgetInteractions': []})
    symptoms = ''.join(
        f'<SymptomDefinition adapterKind="VMWARE" id="SymptomDefinition-inv-{n:03d}" '
        f'name="{TOPICS[n % 10]} is out of range {n:03d}" resourceKind="ClusterComputeResource">'
        f'<State severity="warning"><Condition key="Super Metric|sm_{_sm(1 + n % super_metrics)}" '
        'operator="&lt;" thresholdType="static" type="metric" value="15.0" valueType="numeric" '
        'instanced="false"/></State></SymptomDefinition>' for n in range(1, 41))
    alert_xml = []
    for n in range(1, alerts + 1):
        # One alert in four uses a symptom definition that ships with the product: the export has no name for it.
        ref = (f'SymptomDefinition-VMWARE-BuiltIn{n % MISSING_SYMPTOMS}' if n % 4 == 0
               else f'SymptomDefinition-inv-{1 + n % 40:03d}')
        alert_xml.append(
            f'<AlertDefinition adapterKind="VMWARE" id="AlertDefinition-inv-{n:03d}" '
            f'name="{TEAMS[n % 6]}: {TOPICS[n % 10]} needs attention {n:03d}" '
            'resourceKind="ClusterComputeResource" type="16" subType="19"><State severity="critical">'
            f'<SymptomSet ref="{ref}" aggregation="all"/></State></AlertDefinition>')
    wrap = '<?xml version="1.0" encoding="UTF-8"?><alertContent>%s</alertContent>'
    manifest = {'dashboards': dashboards, 'views': views, 'superMetrics': super_metrics,
                'symptomDefs': 40, 'alertDefs': alerts, 'type': 'CUSTOM',
                'dashboardsByOwner': [{'owner': ADMIN, 'count': dashboards}]}
    entries = {'resourceKind': [], 'adapterKind': [
        {'internalId': 'adapterKind:id:0_::_', 'adapterKindKey': 'VMWARE', 'name': 'VMWARE'}], 'resource': []}
    members = [(demo.MARKER, ADMIN), ('configuration.json', json.dumps(manifest)),
               ('views.zip', demo._inner('content.xml', views_doc)),
               ('usermappings.json', json.dumps({'sources': [], 'users': [{'userName': 'admin', 'userId': ADMIN}]})),
               (f'dashboards/{ADMIN}', demo._dash_zip(docs, entries)),
               (f'dashboardsharings/{ADMIN}', json.dumps([])),
               ('supermetrics.json', json.dumps(sm_docs)),
               ('symptomdefs.xml', wrap % f'<SymptomDefinitions>{symptoms}</SymptomDefinitions>'),
               ('alertdefs.xml', wrap % f'<AlertDefinitions>{"".join(alert_xml)}</AlertDefinitions>')]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(zipfile.ZipInfo('dashboards/'), b'')
        archive.writestr(zipfile.ZipInfo('dashboardsharings/'), b'')
        for name, data in members:
            archive.writestr(name, data)
    return buffer.getvalue()


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 2
    out = Path(argv[0])
    out.write_bytes(build(int(argv[1]) if len(argv) > 1 else 60))
    print(out, out.stat().st_size, 'bytes')
    return 0


if __name__ == '__main__':
    sys.exit(main())
