# -*- coding: utf-8 -*-
"""POL-327 follow-up: apply the decisions on the TAIR paid rules.

- Rule 263 (`phylogenes(-sandbox).arabidopsis.org`) is removed. It never matched:
  `(-sandbox)` was required.
- Rule 268 (PhyloGenes search) is removed: search is free (PWL-926). Tree pages are
  still metered by the go_annotations, publications, pruning and orthomapping rules.
- Microarray experiment detail pages become paid, like the other TAIR detail pages.
  The key is the experiment name, not a number. Units are copied from the Locus
  detail rule when it has a PremiumUsageUnits row; otherwise none is added and the
  default of 1 applies, as for the other detail pages.
- Subscriber data files: each release folder also has an original_files/ subfolder
  with the same files, and the rules (which require the file directly under
  TAIR_Data_<date>/) left those copies free. Each TAIR Paid subscriber file rule
  now also accepts an original_files/ folder before the file name.

Rows are found by their pattern text, not by id. Only the TAIR Paid AccessRules are
deleted; the UriPattern rows stay (other rules may use them), like pattern 225
(genesymbol) after TAIR3-970.

Unapplying this migration leaves the data unchanged. To undo by hand, use the ids
the forward step printed:
- "Removed AccessRule N (patternId P)": insert a TAIR Paid AccessRule for patternId P.
- "Added microarrayexperiment rule, patternId N": delete row N with its AccessRule
  and any PremiumUsageUnits row.
- "patternId N: updated": take ORIGINAL_FILES out of row N's pattern.
- "patternId N: ... moved to new patternId M": point the TAIR Paid AccessRules on
  row M back to row N, then delete row M and its PremiumUsageUnits.
"""
from __future__ import print_function, unicode_literals

from django.db import migrations

PARTNER_ID = 'tair'
PAID = 'Paid'

# Patterns whose TAIR Paid rules are removed
REMOVED_PATTERNS = [
    r'phylogenes(-sandbox).arabidopsis.org',
    r'phylogenes(-api)?(-sandbox)?\.arabidopsis\.org/api/panther/search',
]

MICROARRAY_EXPERIMENT_PATTERN = r'api/detail/microarrayexperiment\?key='
# Units follow the Locus detail page rule
LOCUS_DETAIL_PATTERN = r'api/detail/locus\?key=\d+'

# Subscriber data file rules start with this text; the file name follows
SUBSCRIBER_FOLDER = r'api/download-files/download\?filePath=Subscriber_Data_Releases(?:%2F|/)TAIR_Data_\d+(?:%2F|/)'
ORIGINAL_FILES = r'(?:original_files(?:%2F|/))?'


def tair_paid_setup(apps):
    """(partner, Paid access type), or None where TAIR is not loaded (e.g. an empty test DB)."""
    partner = apps.get_model('partner', 'Partner').objects.filter(partnerId=PARTNER_ID).first()
    paid = apps.get_model('authorization', 'AccessType').objects.filter(name=PAID).first()
    if partner is None or paid is None:
        return None
    return partner, paid


def tair_paid_rules(apps):
    return apps.get_model('authorization', 'AccessRule').objects.filter(
        partnerId=PARTNER_ID, accessTypeId__name=PAID)


def remove_rules(apps):
    for pattern in REMOVED_PATTERNS:
        rules = list(tair_paid_rules(apps).filter(patternId__pattern=pattern)
                     .values_list('accessRuleId', 'patternId'))
        print('  UriPattern %s: %d TAIR Paid rule(s) to remove' % (pattern, len(rules)))
        for rule_id, pattern_id in rules:
            print('    Removed AccessRule %d (patternId %d)' % (rule_id, pattern_id))
        tair_paid_rules(apps).filter(accessRuleId__in=[rule_id for rule_id, _ in rules]).delete()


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


def accept_original_files(apps):
    UriPattern = apps.get_model('authorization', 'UriPattern')
    rows = [row for row in UriPattern.objects.filter(
                patternId__in=tair_paid_rules(apps).values('patternId'),
                pattern__startswith=SUBSCRIBER_FOLDER)
            if not row.pattern.startswith(SUBSCRIBER_FOLDER + ORIGINAL_FILES)]
    print('  Subscriber file rules to accept original_files/: %d' % len(rows))
    for row in rows:
        new = SUBSCRIBER_FOLDER + ORIGINAL_FILES + row.pattern[len(SUBSCRIBER_FOLDER):]
        print('    patternId %d: %s -> %s' % (row.patternId, fix_pattern(apps, row, new), new))


def locus_detail_units(apps):
    PremiumUsageUnits = apps.get_model('subscription', 'PremiumUsageUnits')
    pattern_ids = tair_paid_rules(apps).filter(
        patternId__pattern=LOCUS_DETAIL_PATTERN).values('patternId')
    values = set(PremiumUsageUnits.objects.filter(
        pattern_object__in=pattern_ids).values_list('units_consumed', flat=True))
    if len(values) > 1:
        raise RuntimeError(
            'POL-327: the TAIR Paid Locus detail rule has different PremiumUsageUnits values %s; '
            'fix them, then rerun this migration; nothing was changed.' % sorted(values))
    return values.pop() if values else None


def add_microarray_experiment_rule(apps, units):
    UriPattern = apps.get_model('authorization', 'UriPattern')
    AccessRule = apps.get_model('authorization', 'AccessRule')
    PremiumUsageUnits = apps.get_model('subscription', 'PremiumUsageUnits')
    partner, paid = tair_paid_setup(apps)
    pattern = UriPattern.objects.create(pattern=MICROARRAY_EXPERIMENT_PATTERN)
    AccessRule.objects.create(patternId=pattern, accessTypeId=paid, partnerId=partner)
    if units is not None:
        PremiumUsageUnits.objects.create(pattern_object=pattern, units_consumed=units)
    print('  Added microarrayexperiment rule, patternId %d, units %s'
          % (pattern.patternId, units if units is not None else 'default (no PremiumUsageUnits row)'))


def forwards(apps, schema_editor):
    print('')
    if tair_paid_setup(apps) is None:
        print('  No tair partner or Paid access type; nothing to change')
        return
    add_microarray = not tair_paid_rules(apps).filter(
        patternId__pattern=MICROARRAY_EXPERIMENT_PATTERN).exists()
    # Checked before any change, so a units conflict leaves the database as it was
    units = locus_detail_units(apps) if add_microarray else None
    remove_rules(apps)
    accept_original_files(apps)
    if add_microarray:
        add_microarray_experiment_rule(apps, units)
    else:
        print('  microarrayexperiment rule already exists')


def backwards(apps, schema_editor):
    # Left unchanged, as in 0004: see the module docstring to undo by hand.
    print('')
    print('  POL-327 follow-up data left unchanged; see the 0005 migration docstring to undo by hand')


class Migration(migrations.Migration):

    dependencies = [
        ('authorization', '0004_fix_tair_paid_uri_patterns_POL327'),
        ('partner', '0022_buckettype'),
        ('subscription', '0018_subscriptionexpirationnotificationlog'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
