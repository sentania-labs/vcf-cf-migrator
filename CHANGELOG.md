# Changelog

## Unreleased

- All on-screen text is rewritten in the voice of VCF Operations itself, and a
  test guards it. Headings are nouns, buttons are a verb and an object, the
  words are the product's own terms (alert definition, symptom definition,
  custom group, policy, import, export), one to nine are spelled out inside a
  sentence, and nothing speaks to the reader as "you". The term list and the
  style rules are in [docs/ui-terms.md](docs/ui-terms.md). The saved report
  and checklist, the glossary, the errors from the source and the README
  follow the same rules.
  - Review lists decisions under "Decisions required", "Decisions made",
    "Warnings" and "Summary", and states the condition ("Decisions required: 3")
    instead of telling the reader what to do next.
  - A decision names the missing object. A symptom definition, alert
    definition or recommendation that the export knows only by ID is shown by
    that ID with the menu path to search for it on the target, and "keep in
    bundle" is not offered when nothing identifies the missing object.
    Selections that need the same missing object share one decision, and
    "Leave out" shows what it removes and how many dependencies go with it.
  - The checklist and the saved checklist file list every super metric, every
    policy and every custom group, one per line. No list ends in "and N more".
  - "Add 150 of 200" shows how many it adds, how many dependencies it brings
    and how many rows need a decision. The note under a long list says what
    the button does.
  - "Sign in" is "Log in", "tick" is "select", and the steps are "Open export",
    "Select content", "Dashboard owner", "Review", "Save" and "Import on target".

- Custom profiles and configuration files are content the app understands, and
  dependencies it follows. Before, an export's `customprofiles.xml` and its
  configuration file folders were listed as not understood and never carried,
  and a dashboard that used one passed Review with nothing flagged and arrived
  with an empty widget.
  - A dashboard widget or a view column that shows remaining capacity for a
    custom profile brings that profile into the bundle. A widget that takes its
    list of metrics from a configuration file brings that file. Both kinds can
    also be chosen on their own, and are copied byte for byte with the bundle's
    counts matching.
  - A metric configuration file that lists a super metric or a custom
    profile's capacity metric brings those along too, and one that lists a
    super metric the export does not hold stops the bundle as a view would.
  - The checklist gains "Switch on N custom profiles": a custom profile does
    nothing until a policy uses it. It names the source policy and the kind of
    object the profile was switched on for, where the export records them.
  - What cannot be carried is said, with what to do, and does not stop a
    bundle: a capacity profile that is not one of the export's custom profiles
    (usually one that comes with VCF Operations), a configuration file the
    source no longer has or that an export without configuration files cannot
    show, and a text file a Text Display widget shows from the server. Review's
    "Ready to save" counts these, and the saved report lists them under their
    own heading.
  - Not covered: no export available to this project shows how a topology
    widget names its configuration file, or where a text widget's file sits in
    an export, so neither is followed.
- Getting the export from VCF Operations:
  - The app asks for custom profiles and configuration files as well. A source
    whose version does not offer one of them for export no longer fails the
    download: the app leaves that kind out, says so when the export opens and
    at Review, and carries on. Everything else about the request is checked as
    strictly as before.
  - If the source reports the export finished a moment before the file can be
    fetched, the app waits up to a minute for it instead of failing.
  - Before signing out, the app asks the source about each thing the export
    refers to and does not hold (super metrics, custom profiles, symptoms,
    alerts, recommendations and the objects widgets are fixed to). Review then
    says "built in", "an object to point the widget at again" or "deleted on
    the source" instead of "missing", each with a checklist task, and none of
    the three stops a bundle. A capacity profile the source has and the export
    does not is said as one the target needs. Read-only, at most 200 questions
    and one minute; an unanswered question changes nothing.
- The bulk add button on Choose content says how many things it adds before
  it is pressed ("Add all 60 of these", "Add 220 of these 240"), and the line
  under a list longer than 300 rows says what the button really adds.
- Source policy names now appear on the checklist for real exports. A real
  export identifies a policy by `key`; the app only read `id`, so "Enabled in
  source policies" always said the policy file could not be read.
- Review has a dependency picture, and the window has an optional read-only
  target check. The window is now seven steps, with "Check target" between
  "Select content" and "Dashboard owner".
  - Review has three tabs: Decisions, Dependencies and After import. Dependencies
    draws selected content, what it shows and uses, and what those need in three
    fixed columns. Selecting or hovering over a box traces its route. A kind
    folds into a counted list past about twelve boxes in a column; what is
    missing, and the route to it, never folds.
  - Check target logs in to the target once, looks up only the names in the
    bundle and signs out. Nothing on the target is changed and nothing is saved.
    An exact, unambiguous name match settles the matching decision, is recorded
    in the report, and can be undone. Skipping the step leaves the manual checks
    as they were.
- New `ACKNOWLEDGEMENTS.md`, crediting Brock Peterson's VCF Operations dashboard
  exporter for the ideas above. No code was copied.
- The app has its own icon (two instances with content moving across), in the same
  family as the Telegraf helper's. It shows on the window, the Windows
  executable and the Mac app. The source is `src/vcfcf_migrator/assets/app.svg`;
  `python tools/make_icons.py` regenerates the `.ico`, `.icns` and `.png`.
- The desktop window is redesigned as six steps with one question each: Open an
  export, Choose content, Dashboard owner, Review, Save, Import on the target.
  A step bar shows where you are, the next step is always the button at the
  bottom right, and no screen scrolls as a page (only lists scroll, inside
  their own panel) at 1280 x 860 or at 1024 x 700. Nothing is folded away.
  Internal type names, ids and file formats are out of the flow.
  - **Open.** The file window opens first and in Downloads, and a ZIP can be
    dropped on the window. A damaged file, a ZIP that is not an export, an
    export that lost its dashboards and an export with nothing in it each get
    their own message with what to do. An empty export is now refused instead
    of opened. Reading can be cancelled. Opening a different export asks in the
    page and ticks your choices again in the new one, saying how many were
    found. Anything decided at Review is asked again, because the same choice
    can need something different in another export.
  - **Choose.** Search filters as you type, by name. One panel shows what an
    item is, what it needs as a tree (with anything missing in red) and what
    uses it. "Add all of these" replaces the three selection buttons, skips
    anything that needs a decision and can be undone. Emptying the bundle asks
    first.
  - **Dashboard owner** is its own step with two choices that apply at once:
    the built-in admin user (default) or the same user as on the source, which
    carries its warning on the choice itself. A table shows the owner and the
    sharing each dashboard ends up with. Two copies of one dashboard are asked
    about first, side by side. Giving every dashboard to one named user is no
    longer offered in the window; `--target-owner` on the command line is
    unchanged.
  - **Review** is a short list in two groups. "Decide before saving" must be
    answered before Save comes on: a dashboard that never finished loading,
    one that replaces a built-in dashboard, or a missing dependency. "Good to
    know" needs no answer. Leaving something out can be undone.
  - **Save** defaults to Downloads for every export, asks in the page before
    replacing a file, and writes three files: the bundle, `<name>-report.txt`
    (readable, with the technical detail at the end) and
    `<name>-checklist.txt`. Both can be read in the app. They replace
    `<name>-build-report.txt` and `<name>-post-import.txt`; the command line
    writes the same checklist.
  - **Import on the target** is the checklist as a screen: one ordered list of
    tasks made for this bundle, each with why it matters and numbered steps,
    ticked off as you go.
  - **Sign in to the source** is one screen. The certificate options appear
    only when the sign-in test reports a certificate problem, and the answer
    holds for that one server and that one download only. The export
    password is typed twice, the download shows four stages and can be
    cancelled, and a wrong password asks for the password again without
    clearing the rest. A downloaded export is named by its server and when
    it was fetched, in the window and in the bundle's file name.
  - **Help and settings** saves a support report in one click, straight to
    Downloads under a dated name, and has the appearance (applies at once), a
    log-file tick box, the version, and a glossary.
- A missing dependency no longer makes a save impossible in the window. It is
  still refused by default; at Review the person can leave the item out
  (recommended), open a fuller export, or answer "I have checked this already
  exists on the target. Keep it in anyway". Each such answer is written in the
  report and adds a task to the checklist to confirm it on the target. The
  command line still refuses, with no override. This is how issue #64 is
  settled: an export never carries some definitions that ship with the product,
  and nothing in an export says which. (#64)
- Dashboards the source never finished loading are detected instead of read as
  clean. They are marked "not finished loading on the source" in the picker,
  the dependency tree and `inspect`, with what they were waiting on and how
  many times the source tried, and `inspect` reports how many there are. Their
  references are shown as unknown, never as none. They are left out of a bulk
  add and of `build --select-all`; naming one still picks it, and Review and
  the build report then warn that it will not work on the target.
  An export whose contents list says it holds dashboards that are not there
  (empty or missing dashboard files, or a different number read than declared)
  is refused with a plain message to take the export again, before any
  dependency tree is built. (#62)
- The desktop window's start page offers to open an export zip or to connect to
  VCF Operations. Connecting asks for the address, user name and password (with
  a login-source picker that defaults to Local and is filled from the server),
  has a **Test connection** button, and offers certificate choices when the
  server's certificate cannot be checked. Replacing a loaded source asks before
  discarding your selection. Light and dark themes (light by default) are on
  the Help and settings screen. Inspect, tree/JSON, selection-file and
  corpus-check controls are removed from the desktop window and remain
  command-line only.
- Dashboard navigation now includes linked dashboards automatically. Navigation
  gap counts use the complete export. (#3)
- Bundles are built to import on a target that shares no login source with the
  source: dashboard ownership maps to local `admin` (several owners are merged),
  and directory-group sharing is removed and reported. Custom groups referenced
  anywhere in a dashboard's widgets are carried or reported, and unused
  container scaffolding is pruned. A checklist (beside the ZIP) lists super
  metrics to enable and group policy assignments. References already dangling
  on the source (missing views, dashboards, navigation targets) are reported
  as inferences and no longer block. The desktop app saves the report and
  checklist beside the ZIP as `<name>-report.txt` and `<name>-checklist.txt`.
  (#56, #57, #58, #59, #60, #61)
- Each Mac download is now one signed and notarized app archive that
  holds both the Finder app and the `vcfcf-migrator` command line, at
  `VCF Content Migrator.app/Contents/MacOS/vcfcf-migrator`. Running
  `vcfcf-migrator install-cli` from there links it into `/usr/local/bin` or
  `~/.local/bin`. The separate Mac command-line zips are no longer published.
  Mac builds are Apple silicon only; the Intel Mac archive is no longer
  published.

## 0.5.2

- A small link beside the app version appears when a newer stable release is
  available. The startup check runs in the background and stays quiet offline.

## 0.5.1

- Mac downloads now include a Finder `.app` with a stapled notarization
  ticket, alongside the separate command-line executable. Apple silicon
  and Intel archives remain separate. (#45)

- Connect directly to Operations from the native window to download supported
  custom content. Credentials are session-only, TLS is verified, and failed
  acquisition preserves the current inventory. (#32)

- Builds now refuse missing required dependencies in both the native window
  and command line, before touching the output file. Policy references remain
  visible but do not block a build. (#31)
- Linux now uses a native Qt window. Removed the local web server, browser
  fallback, and `--server`, `--port`, and `--no-browser` options.
- The window opens before loading an initial export, so loading feedback is
  visible instead of leaving the application apparently stuck at startup.
- Platform downloads are archives that extract to `vcfcf-migrator` or
  `vcfcf-migrator.exe`. Apple silicon and Intel Mac remain separate. (#16)
- Rewrote the README around installation, migration steps, and troubleshooting.

- **Inventory workspace and bundle review.** Browse one row per object with
  content-type and search filters, separate Select shown and Select all
  actions, and an inspector for previews, dependencies and details. Selection
  totals remain visible. Review lists picks and automatic inclusions and
  refuses a UI build when references are missing. Support settings move out
  of the inventory; previews can expand to fill the window. CLI build policy
  and native startup loading are unchanged.

- **No arguments opens the window.** A bare `vcfcf-migrator`, or a
  double-clicked binary, now runs `ui` instead of printing help and exiting 2.
  `--help` still prints help. (#28)

- **A "driven by" badge that runs out of room ends in an ellipsis** and
  carries the full list as a tooltip, instead of cutting names off
  mid-word with no sign. (#25)

- **CI and release actions moved to their Node 24 releases**: checkout
  v5.1.0, setup-python v6.3.0, upload-artifact v6.0.0, download-artifact
  v7.0.0, still pinned by full SHA. (#15)

- **No version handling at all.** `--source-version`, the
  `VCFCF_MIGRATOR_SOURCE_VERSION` environment variable, the saved
  `source_version` setting and its control on the page are gone, along with
  the 8.10 floor, the refusal, the malformed-declaration usage error and
  every line of version language in `inspect`, `tree`, `build`, `preview`,
  `corpus-check` and the run header. `corpus-check` no longer reads a
  `versions.json` beside the corpus: every zip in the directory is checked
  the same way. The first command is now `vcfcf-migrator ui my-export.zip`.

  Scott, 2026-09-15: "But those could be settings from the export and not
  necessarily be version artifacts. Until we have proof drop all version
  stuff." Every cross-version difference the matched pairs showed was
  provenance, an instance-local counter, a rename or an author's setting, and
  a bundle built from an 8.18.7 export imported into a 9.0.2 instance and came
  back fully bound with no translation. The one real difference, an 8.x export
  carrying no sharing member, is container scaffolding the bundle writer
  already synthesizes silently, and that is the model for the class: best
  effort, invisible, recorded in the log. The gate was friction in the first
  command a user runs, and it could refuse an export that would have worked.

  What the tool read is still on the record: the input fingerprint (size,
  member list, manifest counts) is the version-free statement of what the
  export was. No member of any of the five corpus exports names a product
  version, so there is nothing else to observe.

  Two things to tidy on your own machine, neither of which the tool touches.
  A `versions.json` beside your corpus zips is never read now and can be
  deleted. And a `source_version` left in your settings file by an earlier
  release is dropped the next time anything is saved; `VCFCF_MIGRATOR_SOURCE_VERSION`
  is named on stderr if it is still set, rather than obeyed or ignored in
  silence.

## v0.1.0 (2026-09-15)

- Three from the external review, each on a guarantee this release makes.
  A carried dashboard owner always gets a `dashboardsharings/<owner>` member
  now, whatever the source held: a source member that is empty, unparseable,
  or about dashboards the selection left behind narrows to nothing, and that
  used to suppress the synthesis as surely as an absent member did, producing
  a bundle the target refuses. A credential written as a number is excluded
  like any other: the exception that let an export's manifest counts through
  was "an int under a credential key", which is a hole shaped like a type, and
  counts are now recognised by name. And a log destination that goes bad after
  it was opened, a full disk or a broken pipe, no longer reaches the caller:
  the stream is dropped, the loss is recorded in the events still held in
  memory and in `run.end`, and the command carries on.

- Logging, after the whole-branch review: the person pattern names its own
  replacement through named groups, so the match and the replacement come from
  one expression rather than from `re.I` and `str.lower()` agreeing by
  coincidence on ASCII and raising `KeyError` on the 77 pairs where they do
  not; a logging call can no longer end a command, since a failure inside one
  is recorded as `log.failed` and the event that could not be redacted is
  dropped rather than written; and the person rules have no exemption at all
  now keyed on a field name, because the old one covered `detail=str(e)` at
  fourteen call sites and wrote an exception message carrying a name straight
  into the log and the diagnostics file. It is a value type instead,
  `runlog.prose(...)`: a sentence this package wrote is exempt from the person
  rules wherever it appears, and anything computed from a document, an
  exception or a path is data and is scanned.

- Logging, after review: a person's name is excluded in any case and wherever
  it starts a token; an account uuid written as 32 hex digits without hyphens
  is excluded like a hyphenated one; a person value that is also an ordinary
  word (the built-in `admin`) is never taught, and the tool's own sentences are
  never person-substituted, so a log can still be paired with what VCF
  Operations says about a named object; the page carries its redactor across a
  log setting change rather than forgetting every person it had harvested; file
  paths are logged as typed everywhere, and the contents line and the README
  both say so; the in-memory buffer never drops the header events and says when
  it truncates; the page ends its log; the census logs the code it exits with;
  and a build now logs the hash of each carried document, not only of each
  member.

- **Bundles are refused by VCF Operations no longer.** Every bundle this tool
  had built was rejected with `INVALID_FILE_FORMAT` and an empty operation
  list, on any source version, including one built from an instance's own
  export and fed straight back to it. The cause was the two zip directory
  entries: an export carries `dashboards/` and `dashboardsharings/` as
  zero-length entries, the reader dropped every entry whose name ends in `/`,
  and the writer never put them back. The factory's own packager writes them
  with the comment "Explicit directory entries mirror the real export shape",
  above a docstring recording an earlier version rejected with that same code.

  A bundle now carries a directory entry for every directory it writes into,
  in the source's own spelling, and never one with nothing under it. Where a
  source has no `dashboardsharings/<owner>` (the 8.18.7 export carries the
  directory and no file in it) the bundle synthesizes an empty sharing list,
  which is the container half of the contract: the document is the source's,
  the scaffolding is the tool's.

  **The check that was lying.** Every comparison went through the reader, which
  dropped directory entries on both sides, so the tool agreed with itself about
  something neither side could see. `corpus-check` and the suite now compare the
  two zips' own entry lists with `zipfile`: a select-all bundle must carry every
  entry the export has except the members this tool never carries, must add
  nothing but a scaffolding member the target requires, and must have a
  directory entry for everything it writes.

- `preview`: three reads of a field corrected, all the same shape as the
  `instanced="false"` finding, a field's truthiness taken for its content.
  `viewModeHTML` is a flag saying a text widget's words are markup, not the
  words: all 25 TextDisplay widgets in the corpus carry it as `True` with the
  text in `editorData`, so every one of them rendered as the single word
  "True". A heatmap's `colorBy` and `sizeBy` are `{metricKey, value}` pairs on
  all 41 corpus heatmaps, and `str()` on one printed the document itself onto
  the page. Both now go through one reader that the renderer and the emptiness
  rule share. A health chart no longer draws in the product's healthy green
  over a value this page invented.

- `preview`: heatmaps draw in the colours the widget declares in
  `color.thresholds.colors`, and in VCF Operations' own green-to-red ramp where
  it declares none. The page's blue is chart ink and no longer appears in a
  heat scale. Table headers wrap instead of being cut mid-word.

- `--log FILE`: a run log, off until asked for, with `--log-level`
  (error, warn, info, detail, debug; detail by default) and `--log-format`
  (`jsonl`, one JSON object per line, or `text`, the same events as lines a
  person reads). `log-render FILE` turns a captured jsonl log into that text.
  Both flags work before or after the subcommand, and the page has a control
  for each.

  The bar is a support case: a log plus whatever VCF Operations said when an
  import failed has to be enough to say what the tool did and why, without the
  export. So the log carries the run header (tool, library, Python, platform,
  the argument vector, the declared source version and where it came from, and
  a fingerprint of the input), every decision with the object it concerns and
  the reason for it, every refusal and every swallowed failure, per-phase
  counts and timings, and the output fingerprint with a hash per member.

  What it never carries is enforced by the logging layer rather than by each
  call site: credentials and encrypted values, people, and metric or mock
  values. Key rules exclude a field by its name whatever it holds; values
  harvested from the export's own user documents are replaced everywhere they
  appear; and a uuid that was never declared to be a content identifier is
  excluded, so a caller cannot log an account uuid by accident. Dashboard
  owners appear as `owner-1`, `owner-2`, stable within a run, with no table
  written anywhere. The log says in its first line what classes of thing it
  holds, so an admin can decide before sending it.

  The page also writes one diagnostics file, holding the run header, the input
  fingerprint, every event and the bundle's manifest, with the button naming
  what is in it.

- `preview`: an HTML page per object, so an admin can recognise it before
  deciding to carry it. A dashboard is laid out widget by widget in the
  columns the dashboard puts them in, each frame showing its title, its type
  and content appropriate to that type (an embedded view shows that view's
  columns, a scoreboard its tiles, a chart a chart, a text widget its text).
  A view shows the column headers it defines with mock rows under them. A
  super metric shows its formula, and the formula again with every reference
  replaced by the name of the object it points at. An alert states its
  symptom sets in words with its recommendations in priority order. Every
  other kind states the facts its document carries.

  Thirteen widget types are laid out on purpose; the list lives in
  `preview.WIDGET_RENDERERS` and nowhere else, and the fixture carries one
  widget of every one of them, so a new renderer fails the suite until
  something exercises it. Every other type is named rather than drawn, and the
  page counts how many it met: drawing a Geo widget as a bar chart would be
  worse than drawing nothing, because the admin would believe it. The same
  applies to a view whose presentation is not a list: its type is stated, its
  attributes listed, and no donut is drawn over buckets this tool does not
  read.

  **No box ever says nothing.** Every widget and every object resolves to one
  of three statements, visually distinct: drawn; carried but of a type this
  page does not lay out, named; or carrying nothing, with what is missing said
  plainly. The third wins over the second, because "this widget carries no
  configuration at all" is a fact about the admin's content and "this preview
  does not lay out Skittles" is a fact about the tool. It covers objects too:
  a view with no columns, a super metric with an empty formula, an alert with
  no symptom sets, a group with no membership rules, a dashboard with no
  widgets. Every one of those branches carries its own code, one per branch
  rather than one shared by three, and the suite asserts the fixture
  exercises all of them, so a new one fails until something does. The notes
  count every box the page shows, grouped by reason rather than by sentence.

  A fourth state covers content that is real and lives where this page cannot
  follow, and it carries more widgets than the third. A widget whose column
  layout lives in the saved state VCF Operations writes (`states[].value`,
  the ExtJS grammar the factory captured in
  `knowledge/context/api-surface/resourcelist_column_state_wire_format.md`)
  is configured, and calling it unconfigured was false; a state whose whole
  value is `o:`, an object with no fields, is not a layout and stays empty. A
  widget naming a view the export does not carry is pointing at content an
  export cannot hold, since an export declares `type=CUSTOM`, so a view that
  ships in a management pack is never in one and nothing in an export tells
  that apart from a view that is genuinely gone. And a widget that drives
  others is the dashboard's control: the renderers themselves refuse to say
  it shows nothing, which is what makes that structural rather than a habit
  of one caller.

  Corpus figures come from `tools/corpus_census.py`, which states the identity
  rule it implements, is order independent, and reports where two copies of
  one identity disagree rather than letting whichever was read first win.

  **The preview shows the dashboard's wiring.** `widgetInteractions` is read
  and rendered: a summary above the grid naming which widget drives which, a
  badge and a coloured edge per provider and receiver, and on a receiver a
  line saying whose selection its mock values stand for. Values are shown
  rather than an empty frame, because the preview exists so a widget can be
  recognised and a blank box shows neither its columns nor its metrics; the
  label is what keeps that honest. `selfProvider` is read in both the nested
  and the flat spelling (every corpus widget nests it). How a widget comes by
  its subject has five answers and the preview gives the right one, deciding
  from the wiring before it looks at the configuration: it picks its own; it
  is fed by a named widget; it is a selector, which the wiring decides,
  because it drives other widgets, whatever its own configuration looks like,
  and whether it also picks its own subject is a separate question the export
  answers per widget; it is driven from outside the dashboard, which is how a
  dashboard opened in an object's context works; or it waits on a selection
  nothing on the dashboard provides, which is the only one of the five that
  will never show data and the only one counted as state 3. Asking the
  configuration first is what let a widget carry a badge saying how many
  widgets it drives directly above a box saying it showed nothing.

  Widths and order are the dashboard's own, heights are the preview's (taken
  from the content, so nothing is clipped), and the banner on every page says
  so. A widget the dashboard places outside its own declared columns widens
  the grid rather than being squashed into a sliver; if anything still has to
  be clamped, the notes name the widget and what happened to it.

  Values are made up and derived by hash from the keys and names the export
  already carries, never from the clock or a random source, so the same
  export previews identically on every run and in every process. Magnitudes
  follow the unit the export declares. Names, titles, columns and keys are
  never invented. A text widget's markup is shown as text, never injected.
  One self-contained file: inline CSS, inline SVG, no script, no font, no
  image, no CDN.

- `ui`: the selection page, which is now the whole job without a command
  line. The dependency tree with a checkbox per object, grouped by kind and
  with each object's dependencies in a nested disclosure, so 66 dashboards
  and 430 objects stay readable. Checking something pulls in what it needs
  and says what it pulled in; anything pulled in is labelled with what
  requires it; unchecking something another selection still needs is refused
  and names what needs it, and nothing changes on a refusal. The preview of
  any object shows in place. The counts of what a build would carry sit above
  a Build button that writes the bundle and says where it went. Controls for
  every command (`inspect`, `tree`, `preview`, `build`, `corpus-check`), a
  text box that takes a selection the way `build --select` takes a file, and
  a button that hands back the equivalent command line.

  A bundle built through the page is byte for byte the bundle the command
  line writes for the same selection: the page calls the same closure and the
  same writer, and the page's state object holds every rule in one place so
  the two ways in cannot drift. Still 127.0.0.1 only, still a same-origin
  check on every POST (now on endpoints that write files and read paths, not
  only on settings), still no external resource of any kind, and it works
  with the keyboard alone and at a narrow window.

- Bundles are reproducible. Every zip entry the tool writes carries a fixed
  timestamp rather than the clock, and a fixed `create_system`: neither is
  content and no import reads either, but leaving the time as "now" meant two
  builds of one selection differed in bytes, which cost the one comparison
  that proves the page and the command line agree, and leaving
  `create_system` to the platform meant the Windows binary and the Linux
  binary disagreed on the same selection.

- `corpus-check` now previews every object in every zip as well as running
  inspect, tree and the select-all build, and its ok line says how many. The
  preview is the command an admin looks at most, and the only proof it
  survived a real export used to be a one-off script.

- `tree`: the dependency tree over the export's own documents, readable by
  default and `--json` for machines. Every reference is read from the parsed
  document, never with a regex over its text, because one reference class is
  written in several shapes and a regex matches one of them. The edges:

  | From | To | Written as |
  |---|---|---|
  | dashboard | view | uuid, widget `viewDefinitionId` |
  | dashboard | super metric | any string in the widget subtree, by uuid or by name |
  | dashboard | custom group | widget scope or `entryKeys.resource`, by name, in any of its shapes |
  | view | super metric | column `attributeKey`, by uuid or by name |
  | super metric | super metric | the `formula` field, by uuid or by name |
  | symptom | super metric | `<Condition key=...>`, by uuid or by name |
  | alert | symptom, recommendation | uuid, `ref=` |
  | custom group | custom group | membership `RelationshipRule`, by name |
  | custom group | policy | uuid; always reported missing, since `policies.xml` is never carried |
  | notification rule | alert | uuid, condition `AlertDefinitionID` |
  | notification rule | custom group | condition resource scope, by name |
  | notification rule | outbound endpoint, template | by name |
  | report | view, dashboard | uuid, section `ContentKey` |

  Every reference is read from the parsed document by walking the field, so a
  value that is an object in one widget and a list in the next is read the
  same way, and a shape this tool has never seen is reported rather than
  resolving to nothing. An edge to something a bundle cannot carry is shown
  as missing, named and counted, saying which it is: not in the export at
  all, or in it but in a member never carried, as a custom group's policy is; a by-name value that names no object here, which is the normal case
  for a membership rule or a resource scope, is not. A name several different
  objects answer to carries every match and says so, in `tree` and in `build`.
  A uuid quoted in a description is prose, not a reference, and is not
  followed.
- `build`: an import bundle carrying only the closed selection.
  `--select FILE` takes uuid or `kind:uuid` lines (`kind:uuid@owner` for a
  dashboard two owners share), `--select-all` takes everything. Selecting
  a node pulls in what it depends on, and the output says what was added
  and why. A line naming something the export does not carry is refused
  with exit 1 and no bundle on disk.
- Each carried object's document is copied into the bundle as the bytes
  the export held; only containers are rebuilt. `configuration.json` is
  written fresh with the counts actually carried, and `usermappings.json`
  and `dashboardsharings/<owner>` are narrowed to what the bundle holds.
  Members the tool does not understand are never carried, and the report
  names them.
- `corpus-check`: inspect, tree and a select-all build over every zip in
  the corpus directory, then the bundle read back and compared with the
  source document by document and container by container. One line per zip, exit non-zero only on an
  error. It never writes into the corpus directory and never guesses a
  source version (read-only `versions.json` beside the zips, or
  `--source-version`).
- The ui page keeps working; its controls for the three new commands land
  in the next change, and until then their buttons hand back the exact
  command line for what the page is set to.
- M3 skeleton: `vcfcf_migrator` package on `vcf-cf-tooling-core` 0.1.0,
  `version`, `inspect`, `ui`; `tree`, `build`, `corpus-check` stubbed.
- `--source-version` (flag, environment, settings file, ui control):
  exports carry no product version, so the admin declares it; the 8.10
  floor is enforced on the declaration.
- The ui page refuses cross-origin POSTs (403).
- CI on pull requests and pushes to main; release on `vX.Y.Z` tags with
  Linux, macOS (arm64 and x86_64) and Windows binaries plus the wheel.
