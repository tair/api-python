# -*- coding: utf-8 -*-
"""POL-327: fix TAIR paid UriPatterns that match no production URLs.

- SeqViewer and JBrowse 2: the rules loaded on 10 Mar 2025 (TAIR3-545/562) only
  matched test-host or entry-page URLs.
- PhyloGenes: PHG-380 (2 Apr 2026) moved the site's API and data calls to
  phylogenes.arabidopsis.org, but the rules still named phylogenes-api / -data.
- Locus_Allele_Phenotype subscriber files had no paid rule, although the
  download page shows them as premium.

Rows are found by their current pattern text, not by patternId, because ids
differ between databases reloaded from uri_patterns.csv. A database whose rows
were already changed by hand is left alone. Test hosts (-test, -sandbox) still
match, so the rules can be checked on UAT.

A pattern row that other rules (another partner or access type) also use is not
changed for them: the TAIR Paid rules move to a copy of the row with the fixed text.

Unapplying this migration leaves the data unchanged (see backwards). To undo by
hand, use only the patternIds this migration's output names, and only while each
row still has the text the migration gave it (never other rows, which may have
been fixed or loaded by hand):
- "patternId N: updated": set row N back to its PATTERN_FIXES original.
- "patternId N: ... moved to new patternId M": point the TAIR Paid AccessRules on
  row M back to row N, then delete row M and its PremiumUsageUnits.
- "Added Locus_Allele_Phenotype rule, patternId N": delete row N with its
  AccessRule and PremiumUsageUnits rows. Nothing to do if the output said the
  rule already existed.

Deploy together with the get_filtered_uri change in subscription/controls.py,
which keeps SeqViewer and JBrowse 2 at one unit per 24 hours for individual
subscribers.
"""
from __future__ import print_function, unicode_literals

from django.db import migrations

# (current pattern, fixed pattern). Python regex, used with re.search.
PATTERN_FIXES = [
    # SeqViewer: (-test) was required and real URLs have / or /servlets/sv before ?action
    (r'seqviewer(-test).arabidopsis\.org\?action=.*',
     r'seqviewer(-test)?\.arabidopsis\.org/(servlets/sv)?\?action='),
    # JBrowse 2: the slim view on Locus/Gene pages, the full-screen view and the entry pages;
    # static assets and config files stay free
    (r'jbrowse2(-sandbox)?\.arabidopsis\.org/index.html',
     r'jbrowse2(-sandbox)?\.arabidopsis\.org(/(index\.html)?)?(\?|#|$)'),
    # PhyloGenes: accept the old hosts and the same-origin paths from PHG-380
    (r'phylogenes-api.arabidopsis.org/api/panther/search',
     r'phylogenes(-api)?(-sandbox)?\.arabidopsis\.org/api/panther/search'),
    (r'phylogenes-api.arabidopsis.org/api/panther/go_annotations',
     r'phylogenes(-api)?(-sandbox)?\.arabidopsis\.org/api/panther/go_annotations'),
    (r'phylogenes-api.arabidopsis.org/api/panther/publications',
     r'phylogenes(-api)?(-sandbox)?\.arabidopsis\.org/api/panther/publications'),
    (r'phylogenes-data.arabidopsis.org/panther/pruning',
     r'phylogenes(-data)?(-sandbox)?\.arabidopsis\.org/panther/pruning'),
    (r'phylogenes-data.arabidopsis.org/panther/orthomapping',
     r'phylogenes(-data)?(-sandbox)?\.arabidopsis\.org/panther/orthomapping'),
]

SUBSCRIBER_FILE = r'api/download-files/download\?filePath=Subscriber_Data_Releases(?:%2F|/)TAIR_Data_\d+(?:%2F|/)'
ALLELE_PHENOTYPE_PATTERN = SUBSCRIBER_FILE + r'Locus_Allele_Phenotype_'
# Charge the same units as the sibling Locus_Germplasm_Phenotype file's TAIR Paid rule,
# found by this text in its pattern (whatever the rest of the stored pattern says)
GERMPLASM_PHENOTYPE_FILE = 'Locus_Germplasm_Phenotype_'

PARTNER_ID = 'tair'
PAID = 'Paid'


def tair_paid_rules(apps):
    return apps.get_model('authorization', 'AccessRule').objects.filter(
        partnerId=PARTNER_ID, accessTypeId__name=PAID)


def tair_paid_patterns(apps):
    return apps.get_model('authorization', 'UriPattern').objects.filter(
        patternId__in=tair_paid_rules(apps).values('patternId'))


def fix_pattern(apps, row, new):
    """Point the TAIR Paid rules of UriPattern `row` at the text `new`.

    A row that only TAIR Paid rules use is updated in place. A row that other rules
    (another partner or access type) also use is left as it is for them: the TAIR Paid
    rules move to a copy with the new text and a copy of the row's PremiumUsageUnits.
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


def replace_patterns(apps, pairs):
    for old, new in pairs:
        rows = list(tair_paid_patterns(apps).filter(pattern=old))
        print('  UriPattern %s: %d row(s) -> %s' % (old, len(rows), new))
        for row in rows:
            print('    patternId %d: %s' % (row.patternId, fix_pattern(apps, row, new)))


def tair_paid_setup(apps):
    """(partner, Paid access type), or None where TAIR is not loaded (e.g. an empty test DB)."""
    partner = apps.get_model('partner', 'Partner').objects.filter(partnerId=PARTNER_ID).first()
    paid = apps.get_model('authorization', 'AccessType').objects.filter(name=PAID).first()
    if partner is None or paid is None:
        return None
    return partner, paid


def germplasm_phenotype_units(apps):
    """Units of the TAIR Paid Locus_Germplasm_Phenotype rule.

    Every matching pattern must have exactly one PremiumUsageUnits row, all with the
    same value; otherwise this raises rather than let allele downloads be charged
    differently from germplasm downloads.
    """
    PremiumUsageUnits = apps.get_model('subscription', 'PremiumUsageUnits')
    rows = list(tair_paid_patterns(apps).filter(pattern__contains=GERMPLASM_PHENOTYPE_FILE)
                .values_list('patternId', 'pattern'))
    units_by_pattern = dict((pattern_id, sorted(PremiumUsageUnits.objects.filter(
        pattern_object=pattern_id).values_list('units_consumed', flat=True))) for pattern_id, _ in rows)
    values = set(units for found in units_by_pattern.values() for units in found)
    if not rows or any(len(found) != 1 for found in units_by_pattern.values()) or len(values) != 1:
        raise RuntimeError(
            'POL-327: each TAIR Paid %s pattern needs one PremiumUsageUnits row, all with the same '
            'units; found %s (patterns: %s). Fix the PremiumUsageUnits rows, then rerun this '
            'migration; nothing was changed.'
            % (GERMPLASM_PHENOTYPE_FILE, units_by_pattern or 'no pattern', rows or 'none'))
    return values.pop()


def add_allele_phenotype_rule(apps, units):
    UriPattern = apps.get_model('authorization', 'UriPattern')
    AccessRule = apps.get_model('authorization', 'AccessRule')
    PremiumUsageUnits = apps.get_model('subscription', 'PremiumUsageUnits')

    partner, paid = tair_paid_setup(apps)
    pattern = UriPattern.objects.create(pattern=ALLELE_PHENOTYPE_PATTERN)
    AccessRule.objects.create(patternId=pattern, accessTypeId=paid, partnerId=partner)
    PremiumUsageUnits.objects.create(pattern_object=pattern, units_consumed=units)
    print('  Added Locus_Allele_Phenotype rule, patternId %d, units %s' % (pattern.patternId, units))


def forwards(apps, schema_editor):
    print('')
    if tair_paid_setup(apps) is None:
        print('  No tair partner or Paid access type; nothing to fix')
        return
    if tair_paid_patterns(apps).filter(pattern=ALLELE_PHENOTYPE_PATTERN).exists():
        print('  Locus_Allele_Phenotype rule already exists')
        units = None
    else:
        # Checked before any change, so a missing germplasm rule leaves the database as it was
        units = germplasm_phenotype_units(apps)
    replace_patterns(apps, PATTERN_FIXES)
    if units is not None:
        add_allele_phenotype_rule(apps, units)


def backwards(apps, schema_editor):
    # The data is left as it is. The forward step skips rows that were already fixed
    # or loaded by hand, and nothing records which rows it changed, so a data rollback
    # could not tell its own changes from those and would put the broken patterns
    # back or delete hand-loaded rules. Undo by hand if ever needed (see the module
    # docstring); unapplying only marks the migration as not applied.
    print('')
    print('  POL-327 data left unchanged; see the 0004 migration docstring to undo by hand')


class Migration(migrations.Migration):

    dependencies = [
        ('authorization', '0003_UriPattern_RedirectUri_add_column_PWL715'),
        ('partner', '0022_buckettype'),
        ('subscription', '0018_subscriptionexpirationnotificationlog'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
