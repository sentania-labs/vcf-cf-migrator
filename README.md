# VCF Content Migrator

[![Release](https://img.shields.io/github/v/release/sentania-labs/vcf-cf-migrator?sort=semver)](https://github.com/sentania-labs/vcf-cf-migrator/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Move selected custom content between VCF Operations instances. Open a content
export, preview what is in it, and select the content to move. The tool adds the
available dependencies and writes a smaller ZIP file to import on the target.

It runs on the local workstation. The ZIP workflow needs no instance credentials
or connection to either VCF Operations instance. Previews use sample values, not
live monitoring data.

> This README describes the current source. The latest packaged release is
> available from the release page. Its interface may differ until the next
> release.

## Download and open

Download the file for the operating system from the
[latest release](https://github.com/sentania-labs/vcf-cf-migrator/releases/latest)
and extract the archive:

| Computer | Download |
| --- | --- |
| Mac with Apple silicon (M-series chip) | `vcfcf-migrator-macos-arm64-app.zip` |
| Linux x86-64 | `vcfcf-migrator-linux.tar.gz` |
| Windows x86-64 | `vcfcf-migrator-windows.zip` |

On a Mac, extract the archive, drag **VCF Content Migrator.app** to **Applications**, and open it.
The app opens its own window without a Terminal window. Mac app downloads are
signed and notarized, with the notarization ticket attached to the app.

On Windows, extract the archive and double-click the Authenticode-signed `vcfcf-migrator.exe`.
On Linux, extract the archive, open a terminal in the extracted folder and run:

```sh
./vcfcf-migrator
```

If extracting removed the executable permission, run `chmod +x vcfcf-migrator`
first. Keep the terminal open while the Linux app runs. All three platforms open
a native window. The application does not start a local web server.

Linux requires a graphical desktop and the Qt system libraries. The
[Ubuntu 24.04 package list](packaging/linux-runtime.txt) names the required
runtime packages. Other distributions use different package names. The
command-line tools also work without a graphical session.

If the download is blocked, follow the software approval process of the
organization. A startup problem report includes the release version and the
exact message.

When the app opens, it checks GitHub for a newer stable release in the
background. If one is available, an **Update available** button appears at the
top of the window and opens the release page in the default browser. Downloading
and installing the update is optional. If the computer is offline or the app is
current, no button appears. The check sends no export content and no VCF
Operations credentials. Command-line commands do not check for updates.

## Create a migration bundle

The window has seven steps, shown at the top of every screen. Each screen asks for
one decision, and the button at the bottom right is always the next step.
Completed steps stay clickable.

![Selecting content: the list, and the dependencies of the selected dashboard](docs/selection-and-dependencies.png)

1. **Open export.** On the source, open **Administration > Content > Export**,
   select the content to move and the option to include dependencies, and save
   the ZIP file. If VCF Operations asks for a password, keep it for the import on
   the target. The migrator does not need it. In the app, click **Select export
   file…** (the file dialog opens in Downloads) or drop the ZIP file on the
   window. A file that is damaged, is not an export, is missing its dashboards or
   is empty is refused with the reason and the action, and the open export stays
   open.
2. **Select content.** Select a type on the left or type part of a name in **Find
   by name**. The list narrows as the name is typed. Click a name to show what it
   is, its dependencies and what uses it, or **Preview** for a picture. Select
   the content to move. Dependencies are added automatically and marked **Added
   automatically** with the selection that needs them. **Add all** and **Add 157
   of 200** add everything shown that needs no decision. The button shows the
   count and the number of dependencies it brings along before it is pressed,
   and the number of rows that need a decision and are skipped.
3. **Check target.** This optional step logs in to the target for read-only name
   lookups of dashboard owners, required adapters, missing dependencies and super
   metrics. Credentials are used once and discarded. Certificate handling is the
   same as source login. Each named result is present, not present, present but
   disabled, or could not be checked with a reason. An exact, unambiguous match
   settles the corresponding dependency decision and is recorded in the report;
   **Undo target answer** restores manual verification. Names establish presence,
   not equivalent definitions. Present but disabled applies to users only. A
   present super metric is answered Present with the note that its enabled state
   was not checked, because the API does not report it, and the checklist task to
   enable it stays. Unsupported lookups remain unconfirmed. No target content is changed. **Skip target
   check** preserves the existing manual checks.
4. **Dashboard owner.** Every dashboard belongs to a user. **Built-in admin
   user** is the default and the safest option, because that user exists on every
   target. **Same owner as on the source** keeps sharing as it is and can fail
   when a user does not exist on the target. A table shows the result for every
   dashboard. If two copies of the same dashboard under different owners are in
   the bundle, the step asks which copy to keep.
5. **Review.** **Decisions required** lists what cannot be corrected after the
   import: a dashboard that never finished loading on the source, a dashboard that
   replaces a built-in dashboard, or content with a missing dependency. A
   decision about content with a missing dependency names the missing object.
   Selections that need the same missing object share one decision. **Leave out**
   shows the number of selections and dependencies it removes. **Warnings** lists
   what needs no decision. Saving is blocked until every decision under
   **Decisions required** is answered. **Dependencies** shows selected content,
   direct dependencies and further dependencies in three fixed columns. Selecting
   or hovering over a box traces its route. Large columns fold content by type
   into counted, expandable lists; unresolved dependencies and their routes stay
   visible. The selection list, name search and unresolved filter narrow the
   picture. **After import** contains the checklist.
6. **Save.** The bundle is saved to Downloads unless **Change name or folder…**
   selects another folder. A report and a checklist are saved beside it, and both
   can be read in the app. The migrator saves the bundle and does not import it.
7. **Import on target.** The last screen is the checklist for the bundle, one
   task at a time with the menu path for each step: import the file, enable the
   super metrics, check custom group policies, share dashboards again where
   sharing was not carried. A task that lists names, such as the super metrics to
   enable, lists every name. Mark tasks done as they are completed. The saved
   checklist file has the same list.

![Dashboard preview with sample values](docs/preview-dashboard.png)

The preview helps to recognize content before it is moved. It shows the titles,
layout and columns of the export, with sample values. It cannot confirm that the
target has the adapters or resources that a dashboard needs.

### Missing dependencies

A content export never carries some of the definitions that ship with VCF
Operations or with a management pack, and nothing in an export says which. A
missing dependency therefore blocks saving until Review records an answer. At
**Review**, the options are **Leave out**, **Open export with dependencies…**, or
**Keep in bundle: dependency exists on the target**. The last option is offered
only when the missing object can be identified. A symptom definition, alert
definition or recommendation that the export knows only by ID is shown by that
ID, with the menu path to search for it on the target. The answer is written in the
report, and the checklist gains a task to verify it after the import. The command
line has no override: `build` refuses a selection with a missing dependency.

When the app downloaded the export, it also queries the source before logging
out about each reference that the export does not hold. The answer replaces
"missing" with what is true, and none of the answers blocks a bundle:

- **Built in.** The source has the content, and an export of custom content
  omits it, so it ships with VCF Operations or a management pack. The checklist
  gains a task to check that the target has it.
- **Inventory object.** A widget is bound to one object on the source. Objects
  are not moved. The checklist says to bind the widget to an object on the
  target.
- **Deleted on the source.** The source does not have the content either, so
  that part is already broken there and stays broken.

A capacity profile has its own answer: if the source has the profile and the
export does not, the checklist says to ensure that the target has a similar
profile.

The queries are read-only, limited to 200 questions and one minute. A question
that the source does not answer leaves the reference as it was: missing, and
awaiting a decision. An export opened from a file is never queried.

## Download the export from VCF Operations

Click **Log in and download…** on the first screen. Type the address of the
source, the user name and the password, and an export password (typed twice).
**Authentication source** starts as Local and offers the sources that the server
returns. This is a user name and password login, not browser SSO.

**Test login** checks the address, user name and password without starting an
export. If the certificate of the server is not trusted by the computer, the test
says so and offers two options: **Select certificate file…** (the safe option) or
**Skip certificate check**, which does not verify the identity of the server.
Either option applies to that one server and that one download. A different
address, or the next export, starts with the certificate check on.

**Log in and download** shows five stages and can be cancelled. VCF Operations
exports the supported custom content, and the content is selected as usual when
the download finishes. If the source is an older version that does not export
custom profiles or configuration files, the app continues without them and says
so when the export opens and again at **Review**. If the source reports the
export as finished a moment before the file can be fetched, the app waits up to
one minute instead of failing. Keep the export password: the import on the target
asks for it, and it must meet the password requirements of the source instance.

A downloaded export is named by its server and the time it was fetched, for
example `ops.example.com, fetched 12 Nov 2026 13:05`, in the window and in the
file name of the bundle, so two downloads from one server can be told apart.

The user name and passwords are used once and are not saved. The downloaded
export is held in a private temporary folder until it is replaced or the app
closes, so the bundle must be saved before closing. After an abnormal shutdown,
temporary files can remain on the workstation.

Do not run another content export with the same account while a download runs.
The VCF Operations API serves the latest export of the account. The migrator
checks the job identity before and after the download, but cannot fully rule out
a competing export that started at the same time. If a download fails, times out
or is cancelled after the source began preparing an export, check the export job
on the source before retrying. The open export stays open when a replacement
cannot be loaded. After a switch to another export, the selections are restored
in it wherever the same content exists, and the app states how many were found.

## What carries across

Supported content includes dashboards, views, super metrics, custom groups,
symptom definitions, alert definitions, recommendations, reports, notification
rules, notification templates, outbound settings, custom profiles and
configuration files.

A dashboard or view that shows remaining capacity for a custom profile brings
that profile along, and a dashboard whose widget takes its metrics from a
configuration file brings that file. A custom profile has no effect until a
policy uses it, so the checklist names where to enable it, with the policy
that the source used where the export records it. A capacity profile that is not
among the custom profiles of the export (Average, which ships with VCF
Operations, is the usual one) is flagged for checking and does not block the
bundle. A Text Display widget that shows a file kept on the server is flagged as
well: an export does not carry that file, so the checklist says to copy it
manually. When creating the export manually, select custom profiles and
configuration files on the export page of the source.

Documents of selected content are copied unchanged, except that colliding local
resource tokens are rewritten when dashboards of several owners are merged.
Encrypted settings stay encrypted, and the original export stays as the source
copy. Dashboard ownership maps to the built-in `admin` user on the target by
default. The **Dashboard owner** step can keep the source owners and their
directory sharing instead. Those users and directories must exist on the target,
or their dashboards are skipped. By default, sharing with directory groups is not
carried and must be set up again. The checklist names the dashboards. From the
command line, `--target-owner USER` gives every dashboard to one named user and
`--keep-directory-ownership` keeps the source owners. The window does not offer
the named-user option. If the same dashboard is selected under more than one
owner, or the localization files of the owners cannot be combined safely, the
owner step asks before anything is saved.

Three files are saved together: the bundle, `<name>-report.txt` and
`<name>-checklist.txt`. The report states what is inside, what was added and why,
who owns the dashboards, what was checked and what was kept by decision. Its last
section is the technical detail that support may ask for. The command line writes
the same checklist beside its bundle.

Policies are not included. The checklist names the super metrics to enable and
the custom groups that had a policy of their own on the source, with the name of
the policy where the export records it. The migrator does not verify the target.

Linked dashboards are included automatically, including their dependencies.
Missing navigation targets and orphan widget links are reported. They do not
block when the export supports an inference that the target is already absent on
the source. After the import, check links and widget data on the target.

## Troubleshooting

- **Missing dependencies:** export the required content from the source as well,
  or leave out the content that depends on it. If the target already has the
  dependency, **Keep in bundle** at Review records that decision.
- **Unexpected inventory count:** a manifest total does not necessarily equal the
  selectable inventory. One reported dashboard-count discrepancy remains
  unresolved in [#37](https://github.com/sentania-labs/vcf-cf-migrator/issues/37).
- **Empty widgets after import:** allow VCF Operations time to finish processing,
  then check the adapters, objects and widget configuration of the target.
- **Slow loading or selection:** let the current action finish before trying
  again. A problem report includes the export size and the operation that was
  running.

In **Help and settings**, click **Save support report**. It is saved to Downloads
under a dated name. Attach that file to an
[issue](https://github.com/sentania-labs/vcf-cf-migrator/issues) (**Report
problem on GitHub** opens that page) with the steps taken and the result.

The support report keeps counts, timings and operation results while replacing
paths, account details, machine details and content identifiers with anonymous
labels. **A log file is private, not an anonymized report.** Do not attach a log
file, a source export or screenshots with private content to a public issue.
Previously saved reports are not changed by an upgrade.

**Help and settings** also has the light or dark appearance (light is the
default, and the selection is saved for the next launch), the **Write log file**
check box, the version and the **Glossary**.

## Command-line use

Inspection, tree and JSON output, selection-file input and `corpus-check` are
command-line tools. They are not controls in the desktop app. The saved
`corpus_dir` setting, the `VCFCF_MIGRATOR_CORPUS` environment variable and the
`--corpus` override continue to work. Connecting to a live VCF Operations source
is available only in the window.

On a Mac, move the app to Applications first, then install the command-line
launcher from Terminal:

```sh
"/Applications/VCF Content Migrator.app/Contents/MacOS/vcfcf-migrator" install-cli
```

This creates a symlink in `/usr/local/bin` when that directory is writable,
otherwise in `~/.local/bin`. If the command reports that the directory is not on
the PATH, add it to the PATH of the shell. Keep the app in Applications. Moving
or removing it breaks the link. The launcher can also run directly from that path.

The same tools are available from a terminal. These examples assume that the
executable is named `vcfcf-migrator` and is on the PATH. Otherwise, use the full
path or the downloaded file name.

```sh
vcfcf-migrator ui source-export.zip
vcfcf-migrator inspect source-export.zip
vcfcf-migrator tree source-export.zip
vcfcf-migrator preview source-export.zip 'Dashboard name' --out preview.html
vcfcf-migrator build source-export.zip --select selection.txt --out migration.zip
```

In `selection.txt`, type one object name or identifier on each line. Blank lines
and lines that start with `#` are ignored. Use an identifier when names are not
unique. `vcfcf-migrator build --help` lists the build options.

A dashboard that VCF Operations never finished loading is marked in the desktop
window, `inspect` and `tree`, with what it was waiting on. Its references are
unknown, so it is excluded from the bulk **Add all** button and from
`build --select-all`. Selecting it, or naming it in a selection file, still
includes it, and the window asks for confirmation at Review. An export that says
it holds dashboards but does not carry them is refused. Export again from the
source.

For Python users, the release also includes a wheel. Install it with
`python -m pip install /path/to/the-downloaded.whl` using Python 3.9 or newer.
The installation downloads dependencies. Working with local exports afterward
needs no instance connection.

Built on the [VCF Content Factory](https://github.com/sentania-labs/vcf-content-factory)
core library. Development and design notes are in [docs](docs/README.md).
Ideas adopted from the work of others are credited in
[ACKNOWLEDGEMENTS.md](ACKNOWLEDGEMENTS.md).
