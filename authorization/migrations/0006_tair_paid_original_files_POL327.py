# -*- coding: utf-8 -*-
"""POL-327: meter the original_files/ copies of subscriber data files.

Each subscriber release folder can also hold an original_files/ subfolder with the
same files. The TAIR Paid subscriber file rules require the file directly under
TAIR_Data_<date>/, so those copies downloaded free. Each TAIR Paid subscriber file
rule now also accepts an original_files/ folder before the file name.

This is its own migration, not part of 0005, so databases that already applied 0005
also get it. Rows are found by their pattern text, not by id; running it again
changes nothing.

Unapplying this migration leaves the data unchanged. To undo by hand, use what the
forward step printed:
- "patternId N: updated": take ORIGINAL_FILES out of row N's pattern.
- "patternId N: ... moved to new patternId M": point the TAIR Paid AccessRules on
  row M back to row N, then delete row M and its PremiumUsageUnits.
"""
from __future__ import print_function, unicode_literals

from django.db import migrations

PARTNER_ID = 'tair'
PAID = 'Paid'

# Subscriber data file rules start with this text; the file name follows
SUBSCRIBER_FOLDER = r'api/download-files/download\?filePath=Subscriber_Data_Releases(?:%2F|/)TAIR_Data_\d+(?:%2F|/)'
ORIGINAL_FILES = r'(?:original_files(?:%2F|/))?'


def tair_paid_rules(apps):
    return apps.get_model('authorization', 'AccessRule').objects.filter(
        partnerId=PARTNER_ID, accessTypeId__name=PAID)


def fix_pattern(apps, row, new):
    """Point the TAIR Paid rules of UriPattern `row` at the text `new`, as in 0004.

    A row that only TAIR Paid rules use is updated in place. A row that other rules
    also use is left as it is for them: the TAIR Paid rules move to a copy with the
    new text and a copy of the row's PremiumUsageUnits.
    """
    UriPattern = apps.get_model('authorization', 'UriPattern')
    AccessRule = apps.get_model('authorization', 'AccessRule')
    PremiumUsageUnits = apps.get_model('subscription', 'PremiumUsageUnits')
    paid_rule_ids = list(tair_paid_rules(apps).filter(patternId=row).values_list('accessRuleId', flat=True))
    if not AccessRule.objects.filter(patternId=row).exclude(accessRuleId__in=paid_rule_ids).exists():
        UriPattern.objects.filter(patternId=row.patternId).update(pattern=new)
        return 'updated'
    copy = UriPattern.objects.create(pattern=new, redirectUri=row.redirectUri)
    AccessRule.objects.filter(accessRuleId__in=paid_rule_ids).update(patternId=copy)
    for units in PremiumUsageUnits.objects.filter(pattern_object=row):
        PremiumUsageUnits.objects.create(pattern_object=copy, units_consumed=units.units_consumed)
    return 'shared with other rules, TAIR Paid rules moved to new patternId %d' % copy.patternId


def forwards(apps, schema_editor):
    UriPattern = apps.get_model('authorization', 'UriPattern')
    rows = [row for row in UriPattern.objects.filter(
                patternId__in=tair_paid_rules(apps).values('patternId'),
                pattern__startswith=SUBSCRIBER_FOLDER)
            if not row.pattern.startswith(SUBSCRIBER_FOLDER + ORIGINAL_FILES)]
    print('')
    print('  Subscriber file rules to accept original_files/: %d' % len(rows))
    for row in rows:
        new = SUBSCRIBER_FOLDER + ORIGINAL_FILES + row.pattern[len(SUBSCRIBER_FOLDER):]
        print('    patternId %d: %s -> %s' % (row.patternId, fix_pattern(apps, row, new), new))


def backwards(apps, schema_editor):
    # Left unchanged, as in 0004 and 0005: see the module docstring to undo by hand.
    print('')
    print('  original_files/ subscriber rules left unchanged; see the 0006 migration docstring to undo by hand')


class Migration(migrations.Migration):

    dependencies = [
        ('authorization', '0005_tair_paid_rule_decisions_POL327'),
        ('subscription', '0018_subscriptionexpirationnotificationlog'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
