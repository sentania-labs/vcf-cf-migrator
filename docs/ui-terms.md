# On-screen text: terms and rules

The app is a tool for VCF Operations administrators, so its words are the words of VCF Operations. This page is the term list and the short style guide for every string a person reads: screens, dialogs, tooltips, notices, errors, the saved checklist and report, the glossary and the README. `tests/test_ui_text.py` fails on the banned patterns below.

The rules are rule 12 of the lab's UX guidance and sections 4, 8, 8.2 and 8A of the HOL manual style guide.

## Terms

One term per concept. The first column is the only spelling used on screen.

| Term | Means | Do not use |
| --- | --- | --- |
| source, target | The VCF Operations that content is exported from, and the one it is imported into | old, new, origin, destination |
| export, import | The VCF Operations actions (Administration, Content, Export and Import) | transfer, move (as a noun), upload |
| bundle | The ZIP file this app saves with the selected content | package, archive |
| content | Dashboards, views, super metrics and the other kinds below, as a mass noun | things, items, objects (for content) |
| dashboard | A page of widgets | page |
| view | A table or chart shown by dashboards and reports | |
| super metric | A metric calculated from other metrics | formula metric |
| symptom definition | A condition to watch for | symptom (alone, in text about a definition) |
| alert definition | Defines when an alert is raised | alert (alone, in text about a definition) |
| recommendation | Advice shown with an alert | |
| report | A document built from views and dashboards | |
| custom group | A named set of objects | group (alone), folder |
| custom profile | A machine size used for capacity numbers | |
| configuration file | A file a widget or adapter reads | config |
| notification rule, notification template, outbound setting | As in VCF Operations | |
| policy | The rules VCF Operations applies to objects | profile, settings |
| management pack, adapter | Add-ons that bring content or data | plugin |
| object | An object in the VCF Operations inventory, such as a virtual machine | content |
| dependency | Content that other content needs. The export option is "include dependencies" | requirement, prerequisite |
| selection | Content that was selected by hand. Dependencies are "added automatically" | choice, pick |
| decision | A question that Review needs answered before saving | issue |
| warning | A condition that needs no decision | |
| checklist, task | What to do on the target after the import | to-do, item |
| log in | The verb. "Login" is the noun, as in "login failed" | sign in, sign-in |

Product names are written in full on first use on a screen: VCF Operations, VMware vCenter, VMware vSAN, VMware NSX, Microsoft SQL Server. Never "vROps", "Ops" or "VCFO". The app's own name, VCF Content Migrator, is the exception.

## Style rules

- Headings and group titles are nouns or short noun phrases. Not questions, not clauses.
- Buttons and steps are a verb and an object: "Open export", "Save bundle", "Test login". The verbs are the product's own: Open, Select, Type, Click, Expand, Ensure for instructions. Text that is typed is "type", never "enter".
- No second-person pronouns: no "you", "your". Use the bare imperative ("Select an export") or state the fact.
- No sentence that tells the reader what to do next in place of stating the condition. Write "Decisions required: 3", not "Decide the 3 things at the top of the list to continue".
- Numbers: inside a sentence, one to nine in words and 10 and up in digits. A count, badge, table cell or label that is only a number and a noun uses digits: "In bundle: 12", "157 of 200", "1 super metric".
- Singular and plural are both written properly. No "thing(s)".
- Name the object type. No vague nouns: thing, stuff, item, bit, place.
- No chatty openers, reassurance or teaching sentences. No explanation of the UI inside the UI: fix the label or use a tooltip.
- Refer to a control by its exact label.
- Sentence case. No exclamation marks, no em-dashes. A full stop only ends a full sentence.
- Never "above" or "below" for position. Name the thing.
- Banned as agent-speak: load-bearing, wire up, mint, hydrate, under the hood, plumbing, glue, stitch, blast radius, source of truth, happy path, smoke test, gotcha, sanity check, idempotent, knob, lever, surface, contract, envelope, first-class, out of the box, baked in, end to end, simply, obviously, just, merely, single pane of glass.
- A list that a person works through is complete. Never "and 12 more" where the names are needed.
