# -*- coding: utf-8 -*-
"""POL-327: move recent SeqViewer / JBrowse 2 tracking entries to the grouped keys.

SubscriptionControl.get_filtered_uri now stores SeqViewer and JBrowse 2 views in
UserTrackPages under one key per host. An entry written in the last 24 hours under
the old full-URL key would no longer be found, so the user would be charged again
before the 24 hours are up. This moves those entries to the new key and keeps their
timestamps. Older entries have expired anyway, and URIs that are not paid views
(static assets, config files, the SeqViewer root) keep their key.

The key rule is copied here, not imported, so later changes to get_filtered_uri do
not change what this migration did. Unapplying leaves the data unchanged: entries
under the new keys expire within 24 hours.
"""
from __future__ import print_function, unicode_literals

import re
from datetime import timedelta

from django.db import migrations
from django.db.models import Q
from django.utils import timezone

# Same as SubscriptionControl.GROUPED_TOOL_VIEWS when POL-327 was deployed
GROUPED_TOOL_VIEWS = re.compile(r'''
    ^(?:https?://)?
     (?:(?P<seqviewer>seqviewer(?:-test)?\.arabidopsis\.org)(?=/(?:servlets/sv)?\?action=)
       |(?P<jbrowse2>jbrowse2(?:-sandbox)?\.arabidopsis\.org)(?=(?:/(?:index\.html)?)?(?:[?\#]|$)))
    ''', re.VERBOSE)


def grouped_key(uri):
    view = GROUPED_TOOL_VIEWS.match(uri)
    if view is None:
        return None
    if view.group('seqviewer'):
        return 'https://' + view.group('seqviewer') + '/?action='
    return 'https://' + view.group('jbrowse2') + '/'


def forwards(apps, schema_editor):
    UserTrackPages = apps.get_model('subscription', 'UserTrackPages')
    recent = UserTrackPages.objects.filter(
        timestamp__gte=timezone.now() - timedelta(hours=24)).filter(
        Q(uri__contains='seqviewer') | Q(uri__contains='jbrowse2'))
    moved = 0
    for row in recent:
        key = grouped_key(row.uri)
        if key is not None and key != row.uri:
            UserTrackPages.objects.filter(pk=row.pk).update(uri=key)
            moved += 1
    print('')
    print('  UserTrackPages: %d recent SeqViewer / JBrowse 2 entr%s moved to the grouped keys'
          % (moved, 'y' if moved == 1 else 'ies'))


def backwards(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('subscription', '0018_subscriptionexpirationnotificationlog'),
        ('authorization', '0004_fix_tair_paid_uri_patterns_POL327'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
