"""Regression test for hardening item H3: vaccine-buddy devices were never matched.

tracks_cleanup() upper-cases every IMEI, but match_vb_team_code() looked for IMEIs starting
with lowercase 'vbu', so no device matched; and the function then returned its unmerged
rows, so the mapping was never applied even when something did match.

Run from the repo root:  python -m unittest tests.test_vb_matching -v
The module is loaded straight from its file with stand-ins for geopandas, shapely, geopy and
the toolbox helpers, because importing toolbox.campaign pulls in the whole application
(database, spatial libraries). The functions under test use pandas only.
"""
import importlib
import importlib.util
import sys
import types
import unittest
from pathlib import Path

import pandas as pd

MODULE = Path(__file__).resolve().parents[1] / 'src' / 'toolbox' / 'campaign' / 'team_reviewer' / 'team_reviewer_utils.py'


def _stand_in(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    return module


def load_module():
    """team_reviewer_utils with any dependency that is not installed replaced by a stand-in."""
    stand_ins = {
        'geopandas': _stand_in('geopandas', GeoDataFrame=pd.DataFrame),
        'shapely': _stand_in('shapely'),
        'pyproj': _stand_in('pyproj', Geod=lambda **k: None),
        'shapely.geometry': _stand_in('shapely.geometry', Point=object),
        'geopy': _stand_in('geopy'),
        'geopy.distance': _stand_in('geopy.distance', geodesic=lambda *a, **k: None),
        'toolbox': _stand_in('toolbox'),
        'toolbox.tools': _stand_in('toolbox.tools', is_empty=lambda v: pd.isna(v) or v == 0 or v == ''),
        'toolbox.access': _stand_in('toolbox.access'),
        'toolbox.access.read': _stand_in('toolbox.access.read', ReadDBData=object),
    }
    added = []
    for name, module in stand_ins.items():
        try:
            importlib.import_module(name)
        except Exception:
            sys.modules[name] = module
            added.append(name)
    try:
        spec = importlib.util.spec_from_file_location('team_reviewer_utils_under_test', MODULE)
        loaded = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(loaded)
        return loaded
    finally:
        for name in added:
            sys.modules.pop(name, None)


utils = load_module()


def tracks(imeis, codes=None):
    codes = codes or ['KN-ABC-DEF1-CMP-001'] * len(imeis)
    return pd.DataFrame({'IMEI': imeis, 'Team Code': codes, 'Lat': range(len(imeis))})


def mapping(rows):
    return pd.DataFrame(rows, columns=['DEVICE ID', 'TEAM'])


class VaccineBuddyMatching(unittest.TestCase):
    def test_upper_case_imei_is_matched(self):
        result = utils.match_vb_team_code(mapping([('123', 'KN-XYZ-ABC1-CMP-007')]), tracks(['VBU-123', '860001']))
        self.assertEqual(list(result['Team Code']), ['KN-XYZ-ABC1-CMP-007', 'KN-ABC-DEF1-CMP-001'])

    def test_lower_case_imei_is_matched_too(self):
        result = utils.match_vb_team_code(mapping([('123', 'KN-XYZ-ABC1-CMP-007')]), tracks(['vbu-123']))
        self.assertEqual(result.loc[0, 'Team Code'], 'KN-XYZ-ABC1-CMP-007')

    def test_device_ids_match_whatever_their_case_or_padding(self):
        result = utils.match_vb_team_code(mapping([(' ab12 ', 'KN-XYZ-ABC1-CMP-007')]), tracks(['VBU-AB12', 'vbu-Ab12']))
        self.assertEqual(set(result['Team Code']), {'KN-XYZ-ABC1-CMP-007'})

    def test_the_mapped_code_gets_the_same_clean_up_as_other_team_codes(self):
        result = utils.match_vb_team_code(mapping([('1', 'kn/xyz_abc1 -cmp-007')]), tracks(['VBU-1']))
        self.assertEqual(result.loc[0, 'Team Code'], 'KN-XYZ-ABC1-CMP-007')

    def test_imei_and_row_order_are_left_alone(self):
        data = tracks(['860001', 'VBU-123', '860002'])
        result = utils.match_vb_team_code(mapping([('123', 'KN-XYZ-ABC1-CMP-007')]), data)
        self.assertEqual(list(result['IMEI']), ['860001', 'VBU-123', '860002'])
        self.assertEqual(list(result['Lat']), [0, 1, 2])
        self.assertEqual(list(result.index), [0, 1, 2])

    def test_the_input_is_not_modified(self):
        data = tracks(['VBU-123'])
        utils.match_vb_team_code(mapping([('123', 'KN-XYZ-ABC1-CMP-007')]), data)
        self.assertEqual(data.loc[0, 'Team Code'], 'KN-ABC-DEF1-CMP-001')

    def test_unlisted_devices_keep_their_own_team_code(self):
        result = utils.match_vb_team_code(mapping([('123', 'KN-XYZ-ABC1-CMP-007')]),
                                          tracks(['VBU-999'], ['KN-OWN-CODE-CMP-002']))
        self.assertEqual(result.loc[0, 'Team Code'], 'KN-OWN-CODE-CMP-002')

    def test_a_blank_team_in_the_mapping_changes_nothing(self):
        result = utils.match_vb_team_code(mapping([('123', None), ('124', '  ')]),
                                          tracks(['VBU-123', 'VBU-124'], ['A', 'B']))
        self.assertEqual(list(result['Team Code']), ['A', 'B'])

    def test_a_repeated_device_in_the_mapping_does_not_duplicate_rows(self):
        result = utils.match_vb_team_code(
            mapping([('123', 'KN-FIRST-AAA1-CMP-001'), ('123', 'KN-SECOND-BBB1-CMP-002')]), tracks(['VBU-123']))
        self.assertEqual(len(result), 1)
        self.assertEqual(result.loc[0, 'Team Code'], 'KN-FIRST-AAA1-CMP-001')

    def test_no_vaccine_buddy_devices_returns_the_tracks_unchanged(self):
        data = tracks(['860001', '860002'])
        result = utils.match_vb_team_code(mapping([('123', 'X')]), data)
        self.assertTrue(result.equals(data))

    def test_works_after_tracks_cleanup_has_upper_cased_the_imei(self):
        cleaned = tracks(['vbu-123 ', 'x'])
        cleaned['IMEI'] = cleaned['IMEI'].str.upper().str.replace(r'\s+', '', regex=True)
        result = utils.match_vb_team_code(mapping([('123', 'KN-XYZ-ABC1-CMP-007')]), cleaned)
        self.assertEqual(result.loc[0, 'Team Code'], 'KN-XYZ-ABC1-CMP-007')


class TeamCodeReview(unittest.TestCase):
    def test_valid_team_code_passes(self):
        row = pd.Series({'team_code': 'KN-ABC-DEF1-CMP-001', 'imei': '860001'})
        self.assertIsNone(utils.team_code_review(row, 'CMP'))

    def test_vbu_device_with_unmapped_code_is_exempt_case_insensitively(self):
        for imei in ('VBU-123', 'vbu-123'):
            row = pd.Series({'team_code': 'UNMAPPED', 'imei': imei})
            self.assertIsNone(utils.team_code_review(row, 'CMP'))

    def test_non_vbu_or_empty_imei_with_invalid_code_is_flagged(self):
        for imei in ('860001', '', None):
            row = pd.Series({'team_code': 'BAD-CODE', 'imei': imei})
            self.assertEqual(utils.team_code_review(row, 'CMP'), 'Invalid Team Code')


MAP = pd.DataFrame(
    [('BO', 'MAF', 'MAF'), ('BO', 'MAF', 'AJI'), ('BO', 'KON', 'GAW'), ('AN', 'NSH', 'Mar-33'),
     ('SO', 'RBA', 'GND-I'), ('KN', 'ABC', 'DEF1'), ('NA', 'LAF', 'ABCDEF')],
    columns=['statecode', 'lgacode', 'wardcode'])


class TeamCodeIssue(unittest.TestCase):
    """A team code is read state -> LGA -> ward against the team code map, not against where the device was seen."""
    book = utils.TeamCodeBook.build(MAP)

    def issue(self, code, campaign='CMP'):
        return utils.team_code_issue(code, campaign, self.book)

    def test_a_code_the_map_knows_is_valid(self):
        self.assertIsNone(self.issue('BO-MAF-MAF-CMP-001'))

    def test_the_first_part_the_map_does_not_know_is_the_reason(self):
        self.assertEqual(self.issue('XX-MAF-MAF-CMP-001'), "Invalid state code 'XX'")
        self.assertEqual(self.issue('BO-XYZ-MAF-CMP-001'), "Invalid LGA code 'XYZ' for state BO")
        self.assertEqual(self.issue('BO-MAF-TGAMA-CMP-001'), "Invalid ward code 'TGAMA' for LGA BO-MAF")

    def test_a_ward_of_another_lga_is_invalid(self):
        # GAW is a ward of BO-KON, not of BO-MAF
        self.assertEqual(self.issue('BO-MAF-GAW-CMP-001'), "Invalid ward code 'GAW' for LGA BO-MAF")

    def test_an_earlier_part_is_reported_before_a_later_one(self):
        self.assertEqual(self.issue('XX-XYZ-NOPE-CMP-001'), "Invalid state code 'XX'")
        self.assertEqual(self.issue('BO-XYZ-NOPE-CMP-001'), "Invalid LGA code 'XYZ' for state BO")

    def test_ward_codes_may_be_up_to_six_characters_and_contain_a_hyphen(self):
        self.assertIsNone(self.issue('NA-LAF-ABCDEF-CMP-001'))      # six characters; NA is Nasarawa, not "missing"
        self.assertIsNone(self.issue('AN-NSH-MAR-33-CMP-004'))      # Mar-33
        self.assertIsNone(self.issue('SO-RBA-GND-I-CMP-002'))       # GND-I

    def test_matching_ignores_case_and_spaces(self):
        self.assertIsNone(self.issue(' an-nsh-mar-33-cmp-004 '))
        self.assertIsNone(utils.team_code_issue('BO-MAF-MAF-CMP-001', 'cmp', self.book))

    def test_the_end_of_the_code_is_checked_too(self):
        self.assertEqual(self.issue('BO-MAF-MAF-ABC-001'), 'Campaign code is not CMP')
        self.assertEqual(self.issue('BO-MAF-MAF-CMP-01'), 'Team number is not 3 digits')
        self.assertEqual(self.issue('BO-MAF-CMP-001'), 'Ward code missing')

    def test_a_missing_code_is_reported(self):
        for code in ('', 'nan', None):
            self.assertEqual(self.issue(code), 'Team code missing')

    def test_without_a_map_only_the_shape_is_checked(self):
        self.assertIsNone(utils.team_code_issue('KN-ABC-DEF1-CMP-001', 'CMP'))
        self.assertIsNone(utils.team_code_issue('KN-ABC-DEFGHI-CMP-001', 'CMP'))
        self.assertEqual(utils.team_code_issue('KN-ABC-DEFGHIJ-CMP-001', 'CMP'), "Invalid ward code 'DEFGHIJ'")

    def test_a_map_without_the_code_columns_gives_no_book(self):
        self.assertIsNone(utils.TeamCodeBook.build(pd.DataFrame({'statename': ['Borno']})))

    def test_review_team_codes_flags_and_explains_every_row(self):
        summary = pd.DataFrame({
            'team_code': ['BO-MAF-MAF-CMP-001', 'BO-MAF-TGAMA-CMP-001', 'BO-MAF-TGAMA-CMP-001', None, 'XX-AAA-BBB-CMP-001'],
            'imei': ['860001', '860002', 'VBU-12', '860003', None]})
        reviewed = utils.review_team_codes(summary, 'CMP', self.book)
        self.assertEqual(list(reviewed['team_code_flag']), [None, 'Invalid Team Code', None, None, 'Invalid Team Code'])
        self.assertEqual(list(reviewed['team_code_issue']),
                         [None, "Invalid ward code 'TGAMA' for LGA BO-MAF", None, None, "Invalid state code 'XX'"])

    def test_team_code_review_uses_the_map_when_given_one(self):
        row = pd.Series({'team_code': 'BO-MAF-TGAMA-CMP-001', 'imei': '860001'})
        self.assertIsNone(utils.team_code_review(row, 'CMP'))                  # right shape, no map
        self.assertEqual(utils.team_code_review(row, 'CMP', self.book), 'Invalid Team Code')


class TeamCodePlacement(unittest.TestCase):
    """Admin names are read from the team code first (state -> LGA -> ward), and from location only for what it cannot give."""
    admin_map = pd.DataFrame(
        [('BO', 'Borno', 'MAF', 'Mafa', 'MAF', 'Mafa'), ('BO', 'Borno', 'MAF', 'Mafa', 'AJI', 'Aji'),
         ('BO', 'Borno', 'JER', 'Jere', 'MMS', 'Maimusari'), ('SO', 'Sokoto', 'RBA', 'Rabah', 'GND-I', 'Gandi I'),
         ('NA', 'Nasarawa', 'LAF', 'Lafia', 'ABCDEF', 'Long Ward')],
        columns=['statecode', 'statename', 'lgacode', 'lganame', 'wardcode', 'wardname'])
    book = utils.TeamCodeBook.build(admin_map)

    def test_a_code_known_to_the_ward_gives_all_three_codes(self):
        self.assertEqual(self.book.locate('BO-MAF-MAF-SNIPDS-002'), ('BO', 'MAF', 'MAF'))
        self.assertEqual(self.book.locate('so-rba-gnd-i-snipds-001'), ('SO', 'RBA', 'GND-I'))
        self.assertEqual(self.book.locate('NA-LAF-ABCDEF-SNIPDS-001'), ('NA', 'LAF', 'ABCDEF'))

    def test_the_codes_stop_at_the_first_part_the_map_does_not_know(self):
        self.assertEqual(self.book.locate('BO-MAF-TGAMA-SNIPDS-002'), ('BO', 'MAF', None))
        self.assertEqual(self.book.locate('BO-XYZ-MAF-SNIPDS-002'), ('BO', None, None))
        self.assertEqual(self.book.locate('XX-MAF-MAF-SNIPDS-002'), (None, None, None))

    def test_a_bare_team_number_or_a_missing_code_names_nothing(self):
        for code in ('025', 'nan', '', None, float('nan')):
            self.assertEqual(self.book.locate(code), (None, None, None))

    def test_names_come_from_the_map(self):
        self.assertEqual(self.book.names('BO', 'MAF', 'MAF'), ('Borno', 'Mafa', 'Mafa'))
        self.assertEqual(self.book.names('BO', 'MAF', None), ('Borno', 'Mafa', None))
        self.assertEqual(self.book.names(None, None, None), (None, None, None))

    def test_codes_known_to_the_ward_are_placed_by_the_code_and_need_no_boundaries(self):
        found = pd.DataFrame({'Team Code': ['BO-MAF-AJI-SNIPDS-001', 'SO-RBA-GND-I-SNIPDS-002', 'BO-MAF-AJI-SNIPDS-001'],
                              'IMEI': ['1', '2', '3']})
        placed = utils.get_admin_names(found, self.admin_map, boundary=object())   # a boundary use would fail
        self.assertEqual(list(placed['wardname']), ['Aji', 'Gandi I', 'Aji'])
        self.assertEqual(list(placed['lganame']), ['Mafa', 'Rabah', 'Mafa'])
        self.assertEqual(set(placed['placement']), {'By team code'})
        self.assertEqual(list(placed['IMEI']), ['1', '2', '3'])

    def test_a_known_state_with_an_unknown_lga_or_ward_still_constrains_the_location(self):
        # name columns stay empty (placed by location) but the state, and the LGA when known, are wanted: hybrid
        self.assertEqual(utils._read_team_code(self.book, 'BO-XYZ-MAF-SNIPDS-002'), (None, None, None, 'BORNO', None, False))
        self.assertEqual(utils._read_team_code(self.book, 'BO-MAF-TGAMA-SNIPDS-002'), (None, None, None, 'BORNO', 'MAFA', False))
        self.assertEqual(utils._read_team_code(self.book, '025'), (None, None, None, None, None, False))

    def test_a_track_inside_the_state_and_lga_the_code_names_is_not_misplaced(self):
        located = pd.DataFrame({'statename': ['Borno', 'borno ', 'Borno', None],
                                'lganame': ['Mafa', 'Mafa', 'Jere', None],
                                '_want_state': ['BORNO', 'BORNO', 'BORNO', 'BORNO'],
                                '_want_lga': ['MAFA', 'MAFA', 'MAFA', None]})
        self.assertEqual(list(utils._misplaced_rows(located)), [False, False, True, True])   # the last was found in no boundary

    def test_a_code_that_names_nothing_is_never_misplaced(self):
        located = pd.DataFrame({'statename': ['Borno', None], 'lganame': ['Jere', None],
                                '_want_state': [None, None], '_want_lga': [None, None]})
        self.assertFalse(utils._misplaced_rows(located).any())

    def test_placement_of_a_unique_code_is_hybrid_when_its_tracks_were_placed_differently(self):
        tracks = pd.DataFrame({'unique_code': ['a', 'a', 'b', 'b', 'c'],
                               'placement': ['By team code', 'By team code', 'By location', 'Hybrid', 'By location']})
        self.assertEqual(utils.placement_by_unique_code(tracks).to_dict(),
                         {'a': 'By team code', 'b': 'Hybrid', 'c': 'By location'})


class NameMatching(unittest.TestCase):
    """An unknown ward or LGA code is matched by name to the closest real one, only when one is clearly closest."""
    admin_map = pd.DataFrame(
        [('BO', 'Borno', 'MGM', 'Magumeri', 'KAR', 'Kareram'), ('BO', 'Borno', 'MGM', 'Magumeri', 'KAL', 'Kalizoram'),
         ('BO', 'Borno', 'MGM', 'Magumeri', 'FUR', 'Furram'), ('BO', 'Borno', 'MGM', 'Magumeri', 'ARD', 'Ardoram'),
         ('BO', 'Borno', 'MGM', 'Magumeri', 'NGA', 'Ngamma'), ('BO', 'Borno', 'MGM', 'Magumeri', 'NGU', 'Ngulabamma'),
         ('BO', 'Borno', 'MGM', 'Magumeri', 'HOC', 'Hoyo Chingua'),
         ('BO', 'Borno', 'MAF', 'Mafa', 'MAF', 'Mafa'), ('BO', 'Borno', 'MAF', 'Mafa', 'GAW', 'Gawa'),
         ('BO', 'Borno', 'MAF', 'Mafa', 'TAG', 'Tamsum Gamdua'), ('BO', 'Borno', 'MAF', 'Mafa', 'MAS', 'Masu')],
        columns=['statecode', 'statename', 'lgacode', 'lganame', 'wardcode', 'wardname'])
    book = utils.TeamCodeBook.build(admin_map)

    def test_an_abbreviation_of_a_ward_name_is_matched(self):
        self.assertEqual(utils._read_team_code(self.book, 'BO-MGM-KRM-SNIPDS-028'),
                         ('Borno', 'Magumeri', 'Kareram', 'BORNO', 'MAGUMERI', True))

    def test_near_equal_candidates_are_separated_by_how_much_of_the_name_the_code_spells(self):
        # NGM could abbreviate Ngamma (NGA) or Ngulabamma (NGU); it spells more of Ngamma
        self.assertEqual(utils._read_team_code(self.book, 'BO-MGM-NGM-SNIPDS-043')[2], 'Ngamma')
        self.assertEqual(utils._read_team_code(self.book, 'BO-MGM-FRM-SNIPDS-003')[2], 'Furram')
        self.assertEqual(utils._read_team_code(self.book, 'BO-MGM-HYO-SNIPDS-020')[2], 'Hoyo Chingua')

    def test_candidates_that_cannot_be_separated_leave_the_code_unmatched(self):
        self.assertIsNone(utils.best_name_match('ABC', [('ABD', 'Abcd One'), ('ABE', 'Abcd One')]))

    def test_a_ward_nothing_matches_clearly_is_left_unmatched(self):
        self.assertEqual(utils._read_team_code(self.book, 'BO-MAF-TGAMA-SNIPDS-002'),
                         (None, None, None, 'BORNO', 'MAFA', False))

    def test_a_ward_is_matched_only_within_the_lga_the_code_names(self):
        self.assertEqual(utils._read_team_code(self.book, 'BO-MAF-KRM-SNIPDS-028')[2], None)

    def test_a_mistyped_lga_code_is_matched_and_then_its_ward(self):
        self.assertEqual(utils._read_team_code(self.book, 'BO-MAFF-GAW-SNIPDS-001'),
                         ('Borno', 'Mafa', 'Gawa', 'BORNO', 'MAFA', True))

    def test_a_code_the_map_knows_is_not_matched_by_name(self):
        self.assertEqual(utils._read_team_code(self.book, 'BO-MGM-KAR-SNIPDS-028')[5], False)

    def test_full_names_work_and_a_bare_number_matches_nothing(self):
        self.assertEqual(utils._read_team_code(self.book, 'BO-MAGUMERI-KARERAM-SNIPDS-001')[2], 'Kareram')
        self.assertEqual(utils.best_name_match('028', [('KAR', 'Kareram')]), None)
        self.assertEqual(utils.best_name_match('K', [('KAR', 'Kareram')]), None)

    def test_names_matched_by_name_are_placed_by_the_code_without_boundaries(self):
        found = pd.DataFrame({'Team Code': ['BO-MGM-KRM-SNIPDS-028'], 'IMEI': ['1']})
        placed = utils.get_admin_names(found, self.admin_map, boundary=object())
        self.assertEqual(list(placed['wardname']), ['Kareram'])
        self.assertEqual(list(placed['placement']), ['Hybrid (name match)'])


if __name__ == '__main__':
    unittest.main()
