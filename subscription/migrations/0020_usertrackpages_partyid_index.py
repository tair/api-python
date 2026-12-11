# -*- coding: utf-8 -*-
"""Index UserTrackPages.partyId.

checkTrackingPage / cacheNewTrackingPage run on every metered request and filter
by partyId and uri; without an index each lookup scanned the whole table. uri is
varchar(2000), too long to index usefully, and a party has few rows, so partyId
alone is enough. MySQL 8 builds a secondary index in place without blocking
reads or writes.
"""
from __future__ import unicode_literals

from django.db import models, migrations


class Migration(migrations.Migration):

    dependencies = [
        ('subscription', '0019_rekey_tool_track_pages_POL327'),
    ]

    operations = [
        migrations.AlterField(
            model_name='usertrackpages',
            name='partyId',
            field=models.IntegerField(db_index=True),
        ),
    ]
