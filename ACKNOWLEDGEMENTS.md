# Acknowledgements

## Brock Peterson

Several ideas in this tool come from Brock Peterson's VCF Operations dashboard
exporter, which he published in November 2026:

- his post, [Export VCF Operations Dashboards with Everything Included](https://www.brockpeterson.com/post/export-vcf-operations-dashboards-with-everything-included)
- his code, [vcf_ops_dashboard_exporter](https://github.com/brockpeterson/miscellaneous/tree/main/vcf_ops_dashboard_exporter)

What this project took from his work, as ideas and approaches:

- **Custom profiles and configuration files are dashboard dependencies.** His
  exporter follows a dashboard to the custom profile behind a capacity widget
  and to the configuration files its widgets read. This tool did not, so such
  a dashboard passed review and arrived with an empty widget.
- **Waiting for an export that is reported finished before its ZIP is ready.**
  He noticed that the server can answer the download with HTTP 400 and error
  1517 for a moment after the export job says it is done, and waits.
- **Carrying on without a content type an older build does not know.** He
  drops custom profiles from the request when the server rejects them.
- **Asking the source about identifiers the export cannot explain.** While
  still signed in, he asks the API whether an unknown id is a super metric, a
  custom profile, a custom group or an ordinary object.

No code was copied. His repository carries no licence, so only the ideas were
adopted, and everything here was written for this project against the public
VCF Operations API and exports from our own instances. Where the two tools
differ (for example, this one reads references from parsed fields and never
contacts the target), that is a difference of design, not a correction of his.

Thank you, Brock.
