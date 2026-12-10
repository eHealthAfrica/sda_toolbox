"""Tests for the DIP map book merger data checks (toolbox/dataops/dip_mapbook.py).

Run from the repo root:  python -m unittest tests.test_dataops_dip_mapbook -v
"""
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests import test_dataops  # noqa: F401
from toolbox.errors import DataContractError
from toolbox.dataops import dip_mapbook as mb


def key(page):
    return Path(page).stem.replace('DIP of ', '')


def pdfs(*names):
    return [Path(f'{n}.pdf') for n in names]


def check(dips, maps, **kw):
    return mb.validate_input(dips, maps, key=key, **kw)


def codes(report):
    return [f.code for f in report.findings]


class TheArchives(unittest.TestCase):
    def test_a_zip_passes_and_other_files_do_not(self):
        with tempfile.TemporaryDirectory() as folder:
            good, bad = os.path.join(folder, 'a.zip'), os.path.join(folder, 'b.zip')
            with zipfile.ZipFile(good, 'w') as z:
                z.writestr('x.pdf', b'x')
            open(bad, 'wb').write(b'not a zip')
            self.assertIsNone(mb.validate_archive(good, 'The DIP upload'))
            finding = mb.validate_archive(bad, 'The DIP upload')
            self.assertTrue(finding.fatal)
            self.assertIn('The DIP upload', finding.message)


class ThePairing(unittest.TestCase):
    def test_matching_files_pass(self):
        self.assertEqual(check(pdfs('DIP of Team 1 Dala LGA'), pdfs('Team 1 Dala LGA')).findings, [])

    def test_either_zip_without_pdfs_is_refused(self):
        with self.assertRaises(DataContractError) as raised:
            check([], pdfs('a'))
        self.assertEqual(raised.exception.code, 'no_dip_pdfs')
        with self.assertRaises(DataContractError) as raised:
            check(pdfs('a'), [])
        self.assertEqual(raised.exception.code, 'no_map_pdfs')

    def test_a_dip_without_a_map_and_a_map_without_a_dip_warn(self):
        report = check(pdfs('DIP of Team 1 Dala LGA', 'DIP of Team 2 Dala LGA'), pdfs('Team 1 Dala LGA', 'Team 9 Dala LGA'))
        self.assertEqual(sorted(codes(report)), ['dips_without_map', 'maps_without_dip'])
        self.assertIn('Team 2 Dala LGA', report.findings[0].message)

    def test_two_maps_for_one_dip_warn(self):
        report = check(pdfs('DIP of Team 1 Dala LGA'), [Path('a/Team 1 Dala LGA.pdf'), Path('b/Team 1 Dala LGA.pdf')])
        self.assertEqual(codes(report), ['ambiguous_pairs'])

    def test_an_lga_asked_for_with_no_dips_is_named(self):
        report = check(pdfs('DIP of Team 1 Dala LGA'), pdfs('Team 1 Dala LGA'), lgas=['Dala', 'Gwale'])
        self.assertEqual(codes(report), ['lga_without_dips'])
        self.assertIn('Gwale', report.findings[0].message)


if __name__ == '__main__':
    unittest.main()
