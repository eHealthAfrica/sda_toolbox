"""Hardening H4: the DIP generator and validator (POST /dip/generator, /dip/validator) with a Team Allocation.

Found by reading the code and reproduced with a two-LGA fixture (before the fix each of these failed):
  * a ward that is in the DIP but not in the team allocation file (spelled differently, say) made the team-code
    check fail with "'NAType' object cannot be interpreted as an integer";
  * a team allocation file with only LGA, Ward and "H2H Teams" (no Lowest/Highest Team Code columns) failed with a
    KeyError from the middle of the merge;
  * an LGA or ward name containing "_" (or a character a file name cannot hold) failed while the team PDFs were
    made ("too many values to unpack").
Now the first is reported in the 'Team Code Validation' column, the second numbers the teams from 'H2H Teams', and a
file that cannot be used at all is refused with a message that says what to fix.

pandas and reportlab only: the tool's column lookups (which need fuzzy-matching libraries) are small stand-ins.
Run from the repo root:  python -m unittest tests.test_h4_dip_generator -v
"""
import importlib.util
import re
import sys
import tempfile
import types
import unittest
import warnings

import pandas as pd

from tests import test_reliability as base  # noqa: F401  (puts the package on sys.path)
from tests.test_h7_routes import PACKAGE

from toolbox.errors import DataContractError
from toolbox.exceptions import DataError

PREFIX = 'toolbox.mlos.planfeld.microplan'


def get_admin_col(data, kind, error='raise'):
    for column in data.columns:
        if str(column).strip().lower() == kind:
            return column
    raise DataError('Missing Field', f'{kind} could not be detected')


def find_column(data, name, error='raise'):
    for column in data.columns:
        if name.lower() in str(column).lower():
            return column
    if error == 'ignore':
        return None
    raise DataError('Missing', name)


def load_modules():
    """dip_tools, mp_validator and template_generator, executed from the package's own files with the packages
    around them replaced by stand-ins (sys.modules is put back afterwards)."""
    stubs = {
        'tqdm': types.SimpleNamespace(tqdm=lambda iterable=None, *a, **k: iterable),
        'toolbox.mlos': types.SimpleNamespace(get_admin_col=get_admin_col),
        'toolbox.tools': types.SimpleNamespace(find_column=find_column),
    }
    for name in ('toolbox.mlos.planfeld', PREFIX):
        package = types.ModuleType(name)
        package.__path__ = [str(PACKAGE / name.replace('toolbox.', '').replace('.', '/'))]
        stubs[name] = package

    saved = {name: sys.modules.get(name) for name in list(stubs) + [f'{PREFIX}.{m}' for m in ('dip_tools', 'mp_validator', 'template_generator')]}
    loaded = {}
    try:
        for name, module in stubs.items():
            if not isinstance(module, types.ModuleType):
                holder = types.ModuleType(name)
                holder.__dict__.update(vars(module))
                module = holder
            sys.modules[name] = module
        for name in ('dip_tools', 'mp_validator', 'template_generator'):
            path = PACKAGE / 'mlos/planfeld/microplan' / f'{name}.py'
            spec = importlib.util.spec_from_file_location(f'{PREFIX}.{name}', path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[f'{PREFIX}.{name}'] = module
            spec.loader.exec_module(module)
            loaded[name] = module
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    return loaded


MODULES = load_modules()
dip_tools, mp_validator, template_generator = (MODULES[n] for n in ('dip_tools', 'mp_validator', 'template_generator'))


def dip():
    return pd.DataFrame({
        'State': ['Kebbi'] * 6,
        'LGA': ['Arewa', 'Arewa', 'Arewa', 'Birnin_Kebbi', 'Birnin_Kebbi', 'Gwandu'],
        'Ward': ['Gwandu A', 'Gwandu A', 'Dan Marke', 'Kalgo', 'Kalgo', 'Maiyama'],
        'Settlement': ['s1', 's2', 's3', 's4', 's5', 's6'],
        'Category': ['Urban'] * 6,
        'Households': [10, 20, 30, 40, 50, 60],
        'Take off point': ['t1'] * 6,
        'Team': ['1', '2', '3', '4', '5', '6'],
        'Day of Activity': ['Day 1, 2', 'Day 3, 4', 'Day 1', 'Day 2', 'Day 3', 'Day 4'],
    })


def allocation(ranges=True, without=None):
    data = pd.DataFrame({
        'LGA': ['Arewa', 'Arewa', 'Birnin_Kebbi', 'Gwandu'],
        'Ward': ['Gwandu A', 'Dan Marke', 'Kalgo', 'Maiyama'],
        'H2H Teams': [2, 1, 2, 1],
    })
    if ranges:
        data['Highest Team Code'] = data['H2H Teams'].cumsum()
        data['Lowest Team Code'] = data['Highest Team Code'] - data['H2H Teams'] + 1
        data['Team Allocation Range'] = data['Lowest Team Code'].astype(str) + ' - ' + data['Highest Team Code'].astype(str)
    if without:
        data = data[data['Ward'] != without]
    return data


def validate(dip_data=None, team_allocation=None):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        return mp_validator.validate_daily_implementation_plan(
            dip() if dip_data is None else dip_data,
            allocation() if team_allocation is None else team_allocation, referred=True)


class WithAFullAllocation(unittest.TestCase):
    def test_a_clean_dip_validates_with_no_issues(self):
        results, fields = validate()
        self.assertEqual(sorted(results), ['dip', 'team_review', 'ward_review'])
        self.assertTrue(results['dip']['Team Code Validation'].isna().all())
        self.assertEqual(len(results['ward_review']), 4)

    def test_a_team_outside_the_ward_range_is_flagged(self):
        data = dip()
        data.loc[2, 'Team'] = '9'        # Dan Marke is team 3 only
        results, _ = validate(data)
        flagged = results['dip'].dropna(subset=['Team Code Validation'])
        self.assertEqual(flagged['Team Code Validation'].tolist(), ['Team Code 9 is invalid'])


class AWardMissingFromTheAllocation(unittest.TestCase):
    def test_it_is_reported_per_row_not_a_crash(self):
        results, fields = validate(team_allocation=allocation(without='Kalgo'))
        frame = results['dip']
        kalgo = frame[frame[fields.ward] == 'Kalgo']
        self.assertEqual(kalgo['Team Code Validation'].tolist(), [mp_validator.WARD_NOT_ALLOCATED] * 2)
        others = frame[frame[fields.ward] != 'Kalgo']
        self.assertTrue(others['Team Code Validation'].isna().all())

    def test_the_ward_review_says_no_team_found(self):
        results, _ = validate(team_allocation=allocation(without='Kalgo'))
        review = results['ward_review']
        self.assertIn('No Team Found', review['Missing Teams'].dropna().tolist())

    def test_every_ward_missing_is_still_not_a_crash(self):
        empty_match = allocation().assign(Ward=['x1', 'x2', 'x3', 'x4'])
        results, fields = validate(team_allocation=empty_match)
        self.assertEqual(set(results['dip']['Team Code Validation']), {mp_validator.WARD_NOT_ALLOCATED})


class AnAllocationWithoutRanges(unittest.TestCase):
    def test_the_teams_are_numbered_in_order_of_ward(self):
        results, fields = validate(team_allocation=allocation(ranges=False))
        ranges = results['ward_review'].set_index(fields.ward)['Team Allocation'].to_dict()
        # numbered through the wards in the order of "LGA + ward": Arewa Dan Marke, Arewa Gwandu A, Birnin_Kebbi Kalgo, Gwandu Maiyama
        self.assertEqual(ranges, {'Dan Marke': '1 - 1', 'Gwandu A': '2 - 3', 'Kalgo': '4 - 5', 'Maiyama': '6 - 6'})

    def test_the_callers_table_is_not_changed(self):
        data = allocation(ranges=False)
        before = data.copy()
        validate(team_allocation=data)
        pd.testing.assert_frame_equal(data, before)

    def test_a_file_with_ranges_keeps_its_own_ranges(self):
        data = allocation()
        data['Lowest Team Code'] = data['Lowest Team Code'] + 100
        data['Highest Team Code'] = data['Highest Team Code'] + 100
        results, _ = validate(team_allocation=data)
        self.assertEqual(results['dip']['Team Code Validation'].notna().sum(), 6)     # none of the DIP's teams are 101+


class AnAllocationThatCannotBeUsed(unittest.TestCase):
    def test_no_h2h_teams_column_is_refused_with_what_to_fix(self):
        with self.assertRaises(DataContractError) as caught:
            validate(team_allocation=allocation(ranges=False).drop(columns=['H2H Teams']))
        self.assertEqual(caught.exception.code, 'missing_columns')
        self.assertIn("The team allocation file is missing required column(s): 'H2H Teams'", caught.exception.message)

    def test_an_empty_allocation_is_refused(self):
        with self.assertRaises(DataContractError) as caught:
            validate(team_allocation=allocation().iloc[0:0])
        self.assertEqual(caught.exception.code, 'empty_team_allocation')


class TeamPdfs(unittest.TestCase):
    def make(self, data):
        prepared, fields = dip_tools.prepare_dip_data(data)
        generator = template_generator.DIPTemplateGenerator(prepared, fields)
        names = []
        with tempfile.TemporaryDirectory() as folder, warnings.catch_warnings():
            warnings.simplefilter('ignore')
            for code, team in prepared.groupby('unique_team_code'):
                path = generator.generate_team_pdf(code, team, folder)
                names.append(path.replace('\\', '/').rsplit('/', 1)[-1])
                with open(path, 'rb') as written:
                    self.assertTrue(written.read(4) == b'%PDF')
        return names

    def test_an_lga_name_with_an_underscore_is_fine(self):
        names = self.make(dip())
        self.assertIn('DIP of Team 004 Kalgo ward, Birnin_Kebbi LGA Kebbi State.pdf', names)
        self.assertEqual(len(names), 6)

    def test_a_ward_name_with_an_underscore_is_fine(self):
        data = dip()
        data['Ward'] = data['Ward'].str.replace(' ', '_')
        self.assertIn('DIP of Team 001 Gwandu_A ward, Arewa LGA Kebbi State.pdf', self.make(data))

    def test_characters_a_file_name_cannot_hold_are_replaced(self):
        data = dip()
        data.loc[0, 'Ward'] = 'Gwandu: A/B?'
        names = self.make(data)
        self.assertTrue(all(not re.search(r'[\\/:*?"<>|]', name) for name in names))
        self.assertIn('DIP of Team 001 Gwandu  A B  ward, Arewa LGA Kebbi State.pdf', names)


class WholeGeneratorPath(unittest.TestCase):
    def test_generate_with_validation_and_a_two_lga_dip(self):
        with tempfile.TemporaryDirectory():
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')
                results, pdfs = template_generator.generate_team_dips(dip(), True, allocation(ranges=False))
        self.assertEqual(len(pdfs), 6)
        self.assertIn('dip', results)

    def test_generate_without_validation_is_unchanged(self):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            results, pdfs = template_generator.generate_team_dips(dip())
        self.assertEqual(list(results), ['dip'])
        self.assertEqual(len(pdfs), 6)


if __name__ == '__main__':
    unittest.main()
