#Copyright 2015 Phoenix Bioinformatics Corporation. All rights reserved.





from django.test import TestCase

# Create your tests here.


from django.test import SimpleTestCase

from subscription.controls import SubscriptionControl


class GetFilteredUriTest(SimpleTestCase):
    """Cache key for the 24-hour "already paid" check (POL-327)."""

    def key(self, uri):
        return SubscriptionControl.get_filtered_uri(uri)

    def test_jbrowse2_views_share_one_key(self):
        slim = 'https://jbrowse2.arabidopsis.org/?assembly=Col-CC&loc=Chr1:1..2000&tracks=a,b'
        full = 'https://jbrowse2.arabidopsis.org/?assembly=Col-CC&loc=Chr5:9..99&tracks=a&tracklist=true'
        for uri in (slim, full, 'https://jbrowse2.arabidopsis.org/index.html',
                    'https://jbrowse2.arabidopsis.org/', 'https://jbrowse2.arabidopsis.org'):
            self.assertEqual(self.key(uri), 'https://jbrowse2.arabidopsis.org/')

    def test_jbrowse2_sandbox_has_its_own_key(self):
        self.assertEqual(self.key('https://jbrowse2-sandbox.arabidopsis.org/?loc=Chr1:1..2'),
                         'https://jbrowse2-sandbox.arabidopsis.org/')

    def test_seqviewer_https_and_http(self):
        for uri, expected in (
                ('https://seqviewer.arabidopsis.org/?action=accession&type=gene&id=1',
                 'https://seqviewer.arabidopsis.org/?action='),
                ('https://seqviewer.arabidopsis.org/servlets/sv?action=accession&type=locus&id=2',
                 'https://seqviewer.arabidopsis.org/?action='),
                ('http://seqviewer.arabidopsis.org/servlets/sv?action=accession',
                 'https://seqviewer.arabidopsis.org/?action='),
                ('https://seqviewer-test.arabidopsis.org/?action=accession',
                 'https://seqviewer-test.arabidopsis.org/?action=')):
            self.assertEqual(self.key(uri), expected)

    def test_scheme_does_not_split_the_key(self):
        for host in ('jbrowse2.arabidopsis.org', 'seqviewer.arabidopsis.org'):
            query = '/?loc=Chr1:1..2' if host.startswith('jbrowse2') else '/?action=accession'
            keys = set(self.key(scheme + host + query) for scheme in ('https://', 'http://', ''))
            expected = 'https://' + host + ('/' if host.startswith('jbrowse2') else '/?action=')
            self.assertEqual(keys, set([expected]))

    def test_keys_cannot_collide_with_ungrouped_uris(self):
        # Each grouped key is itself a paid-view URL that maps to itself, so a POST
        # for an ungrouped URI (e.g. the SeqViewer root) can never write it
        for uri in ('https://seqviewer.arabidopsis.org/?action=accession',
                    'https://seqviewer-test.arabidopsis.org/?action=accession',
                    'https://jbrowse2.arabidopsis.org/?loc=Chr1',
                    'https://jbrowse2-sandbox.arabidopsis.org/?loc=Chr1'):
            key = self.key(uri)
            self.assertEqual(self.key(key), key)
        for root in ('https://seqviewer.arabidopsis.org/', 'https://seqviewer.arabidopsis.org',
                     'http://seqviewer.arabidopsis.org/'):
            self.assertEqual(self.key(root), root)
            self.assertNotEqual(self.key(root), self.key(root.rstrip('/') + '/?action=accession'))

    def test_jbrowse2_fragment_urls_grouped(self):
        for uri in ('https://jbrowse2.arabidopsis.org/index.html#loc=Chr1:1..2000',
                    'https://jbrowse2.arabidopsis.org/#loc=Chr1'):
            self.assertEqual(self.key(uri), 'https://jbrowse2.arabidopsis.org/')

    def test_static_assets_not_grouped(self):
        # Assets and config files must not fill the key a paid view checks
        for uri in ('https://jbrowse2.arabidopsis.org/main.js',
                    'https://jbrowse2.arabidopsis.org/config.json',
                    'https://jbrowse2.arabidopsis.org/static/js/1.chunk.js?v=2',
                    'https://jbrowse2-sandbox.arabidopsis.org/config.json',
                    'https://seqviewer.arabidopsis.org/css/sv.css',
                    'http://seqviewer.arabidopsis.org/js/sv.js',
                    'https://seqviewer.arabidopsis.org/servlets/sv',
                    'https://seqviewer-test.arabidopsis.org/'):
            self.assertEqual(self.key(uri), uri)

    def test_other_hosts_not_grouped(self):
        # JBrowse 1 index pages and look-alike hosts keep their full URI
        for uri in ('https://jbrowse.arabidopsis.org/index.html?data=Araport11&loc=Chr1',
                    'https://jbrowse2.arabidopsis.org.example.com/?loc=Chr1',
                    'https://www.arabidopsis.org/locus?name=AT1G01010&ref=https://jbrowse2.arabidopsis.org/'):
            self.assertEqual(self.key(uri), uri)

    def test_existing_sub_checks_unchanged(self):
        self.assertEqual(
            self.key('https://jbrowse.arabidopsis.org/Araport11/tracks.conf?x=1'),
            'https://jbrowse.arabidopsis.org/Araport11/tracks.conf')
        self.assertEqual(
            self.key('https://www.arabidopsis.org/api/search/annotation?q=abc'),
            'https://www.arabidopsis.org/api/search/annotation')
        self.assertEqual(self.key('https://www.arabidopsis.org/api/detail/locus?key=1'),
                         'https://www.arabidopsis.org/api/detail/locus?key=1')


class RekeyTrackPagesMigrationTest(SimpleTestCase):
    """The key rule copied into migration 0019 matches get_filtered_uri (POL-327)."""

    def test_grouped_key_matches_get_filtered_uri(self):
        import importlib
        migration = importlib.import_module('subscription.migrations.0019_rekey_tool_track_pages_POL327')
        for uri in ('https://seqviewer.arabidopsis.org/?action=accession&id=1',
                    'http://seqviewer-test.arabidopsis.org/servlets/sv?action=accession',
                    'https://jbrowse2.arabidopsis.org/index.html?loc=Chr1',
                    'jbrowse2-sandbox.arabidopsis.org/#loc=Chr1'):
            self.assertEqual(migration.grouped_key(uri), SubscriptionControl.get_filtered_uri(uri))
        for uri in ('https://jbrowse2.arabidopsis.org/main.js', 'https://seqviewer.arabidopsis.org/'):
            self.assertIsNone(migration.grouped_key(uri))
