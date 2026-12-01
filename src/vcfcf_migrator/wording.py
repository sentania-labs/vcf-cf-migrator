"""Wording every surface shares.

On-screen text follows rule 12 of the lab's UX guidance and ``docs/ui-terms.md``:
nouns for headings, the product's own terms, one to nine spelled out inside a
sentence, no second-person pronouns. The helpers here keep that in one place.
"""
from __future__ import annotations

_SPELLED = ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine')


def plural(count: int, noun: str, plural_form: str = "") -> str:
    """``1 widget``, ``3 widgets``: a count in a label, always in digits.

    *plural_form* is for the nouns English does not pluralise with an s.
    """
    if count == 1:
        return f"{count} {noun}"
    return f"{count} {plural_form or noun + 's'}"


def spell(count: int) -> str:
    """``one`` to ``nine`` in words, ``10`` and up in digits: a number inside a sentence."""
    return _SPELLED[count] if 0 <= count < 10 else str(count)


def sp(count: int, noun: str, plural_form: str = "") -> str:
    """``one widget``, ``three widgets``, ``12 widgets``: a counted noun inside a sentence."""
    return f"{spell(count)} {noun if count == 1 else (plural_form or noun + 's')}"


def cap(text: str) -> str:
    """The first letter upper case, the rest left as it is."""
    return text[:1].upper() + text[1:]


def are(count: int) -> str:
    return 'is' if count == 1 else 'are'


def was(count: int) -> str:
    return 'was' if count == 1 else 'were'


LOGIN_SOURCE_HELP = ("Where the account is managed: Local, or a directory or SSO source configured in "
                     "VCF Operations. Local is the default. A source name can be typed. This form logs in "
                     "with a user name and password, not with browser SSO.")
EXPORT_PASSWORD_HELP = "Required when importing the bundle."
BUILD_PASSWORD_REMINDER = "The import of the bundle requires the export password."
SOURCE_SWITCH_HELP = "A successful switch to another source discards the current selection."


# The plain name of each kind of content: one of them, several of them, and
# one sentence saying what it is. The words are the ones VCF Operations uses,
# because the person has to find the same things on the target.
KINDS = {
    'dashboard': ('Dashboard', 'Dashboards', 'A page of widgets that show data about objects.'),
    'view': ('View', 'Views', 'A table or chart that dashboards and reports display.'),
    'supermetric': ('Super metric', 'Super metrics',
                    'A metric calculated from other metrics, such as an average across a cluster.'),
    'customgroup': ('Custom group', 'Custom groups', 'A named set of objects, such as all production clusters.'),
    'symptom': ('Symptom definition', 'Symptom definitions',
                'A condition to watch for, such as a metric that exceeds a limit.'),
    'alert': ('Alert definition', 'Alert definitions',
              'Defines when an alert is raised and which symptoms trigger it.'),
    'recommendation': ('Recommendation', 'Recommendations', 'Advice displayed with an alert.'),
    'report': ('Report', 'Reports', 'A document built from views and dashboards.'),
    'notificationrule': ('Notification rule', 'Notification rules',
                         'Defines who is notified when an alert is raised.'),
    'notificationtemplate': ('Notification template', 'Notification templates',
                             'The wording of a notification.'),
    'outboundsetting': ('Outbound setting', 'Outbound settings',
                        'A destination that notifications are sent to, such as a mail server.'),
    'customprofile': ('Custom profile', 'Custom profiles',
                      'A machine size, such as 4 CPUs and 8 GB of memory, used to calculate how many '
                      'more machines of that size fit.'),
    'configfile': ('Configuration file', 'Configuration files',
                   'A file that a widget or an adapter reads settings from, such as the metrics a widget '
                   'displays.'),
}


def kind_one(kind: str) -> str:
    """``Super metric`` for ``supermetric``; an unknown kind is shown as it is."""
    return KINDS[kind][0] if kind in KINDS else kind.capitalize()


def kind_many(kind: str) -> str:
    return KINDS[kind][1] if kind in KINDS else kind.capitalize()


def kind_what(kind: str) -> str:
    return KINDS[kind][2] if kind in KINDS else ''


def listing(items) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    items = [str(item) for item in items]
    if len(items) < 2:
        return ''.join(items)
    return ', '.join(items[:-1]) + ' and ' + items[-1]


def short_listing(items, limit: int = 6) -> str:
    """Like ``listing``, but a long list ends in ``and 12 more``."""
    items = [str(item) for item in items]
    if len(items) <= limit:
        return listing(items)
    return ', '.join(items[:limit]) + f' and {len(items) - limit} more'


def kind_counts(counts: dict, order) -> str:
    """``2 dashboards, 1 view, 3 super metrics`` in the given kind order."""
    kinds = [k for k in order if counts.get(k)] + sorted(k for k in counts if k not in order and counts[k])
    return ', '.join(f"{counts[k]} {(kind_one(k) if counts[k] == 1 else kind_many(k)).lower()}" for k in kinds)
