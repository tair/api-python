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
     r'jbrowse2(-sandbox)?\.arabidopsis\.org(/(index\.html)?)?(\?|$)'),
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


def tair_paid_patterns(apps):
    AccessRule = apps.get_model('authorization', 'AccessRule')
    return apps.get_model('authorization', 'UriPattern').objects.filter(
        patternId__in=AccessRule.objects.filter(
            partnerId=PARTNER_ID, accessTypeId__name=PAID).values('patternId'))


def replace_patterns(apps, pairs):
    patterns = tair_paid_patterns(apps)
    for old, new in pairs:
        changed = patterns.filter(pattern=old).update(pattern=new)
        print('  UriPattern %s: %d row(s) -> %s' % (old, changed, new))


def tair_paid_setup(apps):
    """(partner, Paid access type), or None where TAIR is not loaded (e.g. an empty test DB)."""
    partner = apps.get_model('partner', 'Partner').objects.filter(partnerId=PARTNER_ID).first()
    paid = apps.get_model('authorization', 'AccessType').objects.filter(name=PAID).first()
    if partner is None or paid is None:
        return None
    return partner, paid


def germplasm_phenotype_units(apps):
    """Units of the TAIR Paid Locus_Germplasm_Phenotype rule.

    Raises rather than let allele downloads fall back to the default of 1 unit.
    """
    PremiumUsageUnits = apps.get_model('subscription', 'PremiumUsageUnits')
    germplasm = tair_paid_patterns(apps).filter(pattern__contains=GERMPLASM_PHENOTYPE_FILE)
    rows = list(germplasm.values_list('patternId', 'pattern'))
    units = set(PremiumUsageUnits.objects.filter(
        pattern_object__in=[pattern_id for pattern_id, _ in rows]).values_list('units_consumed', flat=True))
    if len(units) != 1:
        raise RuntimeError(
            'POL-327: expected one units value for the TAIR Paid %s rule, found %s '
            '(patterns: %s). Fix its PremiumUsageUnits row, then rerun this migration; '
            'nothing was changed.' % (GERMPLASM_PHENOTYPE_FILE, sorted(units) or 'none', rows or 'none'))
    return units.pop()


def add_allele_phenotype_rule(apps, units):
    UriPattern = apps.get_model('authorization', 'UriPattern')
    AccessRule = apps.get_model('authorization', 'AccessRule')
    PremiumUsageUnits = apps.get_model('subscription', 'PremiumUsageUnits')

    partner, paid = tair_paid_setup(apps)
    pattern = UriPattern.objects.create(pattern=ALLELE_PHENOTYPE_PATTERN)
    AccessRule.objects.create(patternId=pattern, accessTypeId=paid, partnerId=partner)
    PremiumUsageUnits.objects.create(pattern_object=pattern, units_consumed=units)
    print('  Added Locus_Allele_Phenotype rule, patternId %d, units %s' % (pattern.patternId, units))


def remove_allele_phenotype_rule(apps):
    AccessRule = apps.get_model('authorization', 'AccessRule')
    PremiumUsageUnits = apps.get_model('subscription', 'PremiumUsageUnits')
    patterns = tair_paid_patterns(apps).filter(pattern=ALLELE_PHENOTYPE_PATTERN)
    ids = list(patterns.values_list('patternId', flat=True))
    PremiumUsageUnits.objects.filter(pattern_object__in=ids).delete()
    AccessRule.objects.filter(patternId__in=ids).delete()
    apps.get_model('authorization', 'UriPattern').objects.filter(patternId__in=ids).delete()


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
    print('')
    remove_allele_phenotype_rule(apps)
    replace_patterns(apps, [(new, old) for old, new in PATTERN_FIXES])


class Migration(migrations.Migration):

    dependencies = [
        ('authorization', '0003_UriPattern_RedirectUri_add_column_PWL715'),
        ('partner', '0022_buckettype'),
        ('subscription', '0018_subscriptionexpirationnotificationlog'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
