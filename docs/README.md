# docs

`redesign/` holds a before-and-after picture of each screen from the change that
made the window six steps (one image per screen, today's app above the new
one). Sheets 16 to 18 show three fixes made after an independent walk of that
change: the change as it was walked above, the fix below at both window sizes.

`source-deps/` holds a before-and-after picture of each screen changed when
custom profiles and configuration files became content the app follows, and
the source download learned to carry on without a content type and to ask the
source about what an export leaves out (today's app above, the change below,
both on the same invented export). Sheets 03 to 07 use a stand-in VCF
Operations that refuses custom profiles and answers the app's questions, one
sheet per answer; sheet 08 is the new rows on an invented export of 2,511
things.

`design/` is why this tool is the way it is: the pass-through contract, the
evidence from importing bundles into a live instance, the reasoning behind
dropping version handling, and the release log. `reviews/` holds the review
records that produced it.

Both lived in the VCF Content Factory until v0.3.0, because that is where this
tool was built. They are here now, so a change to this repo can be judged
against the reasons for it without leaving the repo.

What stayed behind is the library's own record. `vcf-cf-tooling-core` is
maintained in the factory, and `tooling-core-carveout-v1.md` plus the
`m2-row*` reviews there explain how it was carved out and where its boundary
is. This repo is a consumer of that library, not its owner.

## Depending on vcfcf_core

`pyproject.toml` pins a wheel built by a `core-v*` release of the factory, by
URL. That is deliberate and not a step on the way to publishing on PyPI.

A pinned wheel URL means a build of this tool is reproducible from two git
tags and nothing else: no package index, no account, no risk of a version
being yanked from under it, and it still works on a machine with no route to
the internet beyond GitHub. Scott, verbatim: "each build of the thing can be
fine to always be pinned against a certain set of version of the VCF Content
Factory tooling."

So when this repo needs something from the library, the path is: open an issue
on `sentania-labs/vcf-content-factory`, the change lands and is released as a
new `core-vX.Y.Z`, and the pin here moves in its own PR. The library is not
changed from this side.

Every fix in v0.3.0 was made here without touching the library, which is the
evidence that this arrangement costs little.

## Checking that nothing here came from the corpus

    python3 tools/corpus_leak_scan.py              # the whole repo
    python3 tools/corpus_leak_scan.py --history .  # every blob in every revision

It harvests every uuid, and every display name long enough to be evidence,
from every member of every corpus zip, nested zips included, and fails if one
of them turns up. Run it before opening a PR that quotes an export.

Scan the whole repo, not a corner of it. The first version of this document
suggested `docs README.md`, and the leak the scan found on the day it was
written was in `src/`: a comment naming a corpus super metric by uuid. A
command that would have missed the thing it just caught is not a check.

`--history` matters for the same reason. A value committed and later deleted
is still publicly reachable, so a clean working tree proves nothing about what
is already out there.

`tools/corpus_leak_allow.txt` records strings that come from the corpus and
are fine to keep, each with a reason: content the factory itself publishes,
mostly. A gate with no way to record a decision gets switched off the first
time it is wrong.

Four of the documents in `reviews/` and `design/` discuss values that were
copied out of the corpus while describing a leak. Those are redacted here as
`<corpus-uuid, redacted>`: the reasoning is what the records are for, and the
literal identifier is not. The unredacted originals remain in the factory
repo, which is a separate decision and Scott's to make.

This scan is deliberately **not** in CI. CI has no corpus, so it would report
"nothing scanned" and pass forever, which is worse than no gate: it looks like
one. It is a local check, and it reads text only, which is why the screenshot
rule below exists separately.

# The screenshots in this directory

Both images (and the "after" half of each sheet in `redesign/`) are rendered
from the invented export that `tools/demo_export.py` writes. Every name in it
is made up, so they carry nothing from the lab's instance.

Before the redesign these pictures were rendered from
`corpus/devel-9.0.2.0-2026-09-14-full.zip`, the lab's own development instance,
and showed its dashboard names, content uuids and owner account uuid. Using
that export is authorized. Scott, verbatim, 2026-09-14: "As long as the references are
my devel, who cares." The same message ruled out the other exports, and that
rule stands: **screenshots come from the devel export only.** Not from the prod
export, and not from either of the exports carrying another admin's content,
because those carry other people's names and account ids and nobody has
authorized those.

One thing to know before adding an image here. The corpus leak scan reads text:
it walks every blob in every revision and matches needles generated from the
corpus. It cannot read a PNG. A screenshot taken from prod would therefore pass
the scan, be committed, and still put a real account uuid in a public repo as
pixels. The scan is not the control for images; this rule is.
