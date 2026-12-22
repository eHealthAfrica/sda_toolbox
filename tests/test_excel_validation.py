"""Validation rules of an uploaded workbook are carried over to the sheets built from it (Disaggregate MLoS)."""
import io
import re
import unittest
import zipfile
from unittest import mock

import openpyxl
import pandas as pd
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

from toolbox.tools import excel_validation
from toolbox.tools.excel_validation import LISTS_SHEET, ValidationWriter, read_validation_rules

HEADERS = ['State', 'LGA', 'Accessibility', 'Status', 'Day', 'Population', 'Team', 'Code', 'Note']


def source_workbook(extra=None) -> bytes:
    book = openpyxl.Workbook()
    data = book.active
    data.title = 'MLoS'
    data.append(HEADERS)
    for row in range(3):
        data.append(['Kano', f'L{row}', 'Yes', 'Inhabited', 1, 100, 'T1', 'AB12', ''])
    data['K1'], data['K2'], data['K3'] = 'helper', 'T1', 'T2'          # a list kept on the data sheet itself

    lists = book.create_sheet('Lists')
    for row, values in enumerate([('Inhabited', 1, 'Kano', 'Dala'), ('Abandoned', 2, 'Kebbi', 'Fagge'),
                                  ('Migrated', 3, None, None)], start=1):
        for column, value in enumerate(values, start=1):
            lists.cell(row, column, value)
    lgas = book.create_sheet('LGAs')
    lgas['A1'], lgas['A2'], lgas['B1'] = 'Dala', 'Fagge', 'Argungu'
    book.defined_names['Days'] = DefinedName('Days', attr_text='Lists!$B$1:$B$3')
    book.defined_names['States'] = DefinedName('States', attr_text='Lists!$C$1:$C$2')
    book.defined_names['Kano'] = DefinedName('Kano', attr_text='LGAs!$A$1:$A$2')
    book.defined_names['Kebbi'] = DefinedName('Kebbi', attr_text='LGAs!$B$1')

    rules = [
        (DataValidation(type='list', formula1='States'), 'A2:A1000'),
        (DataValidation(type='list', formula1='INDIRECT($A2)'), 'B2:B1000'),                  # dependent list
        (DataValidation(type='list', formula1='"Yes,No,Partially"', allowBlank=True, showErrorMessage=True,
                        errorTitle='Invalid', error='Pick one'), 'C2:C1000'),
        (DataValidation(type='list', formula1='Lists!$A$1:$A$3'), 'D2:D1000'),
        (DataValidation(type='list', formula1='Days'), 'E2:E1048576'),
        (DataValidation(type='whole', operator='between', formula1='0', formula2='100000'), 'F2:F1000'),
        (DataValidation(type='list', formula1='$K$2:$K$3'), 'G2:G1000'),
        (DataValidation(type='custom', formula1='LEN(H2)=4'), 'H2:H1000'),
        (DataValidation(type='list', formula1='"x,y"'), 'I1:I1'),          # the header cell only: not carried
    ]
    for validation, cells in rules + (extra or []):
        validation.add(cells)
        data.add_data_validation(validation)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def rewrite_sheet(content: bytes, change) -> bytes:
    source, out = zipfile.ZipFile(io.BytesIO(content)), io.BytesIO()
    with zipfile.ZipFile(out, 'w') as target:
        for item in source.infolist():
            data = source.read(item)
            if item.filename == 'xl/worksheets/sheet1.xml':
                data = change(data.decode()).encode()
            target.writestr(item, data)
    return out.getvalue()


def with_x14_rule(content: bytes) -> bytes:
    """The same workbook with an x14 drop-down on Team (column G), the kind openpyxl cannot read."""
    x14 = ('<extLst><ext uri="{CCE6A557-97BC-4b89-ADB6-D9C93CAAB3DF}" '
           'xmlns:x14="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main">'
           '<x14:dataValidations xmlns:xm="http://schemas.microsoft.com/office/excel/2006/main" count="1">'
           '<x14:dataValidation type="list" allowBlank="1" showErrorMessage="1">'
           '<x14:formula1><xm:f>Lists!$A$2:$A$3</xm:f></x14:formula1><xm:sqref>G2:G1000</xm:sqref>'
           '</x14:dataValidation></x14:dataValidations></ext></extLst>')
    return rewrite_sheet(content, lambda text: re.sub(
        r'<dataValidation [^>]*sqref="G2:G1000"[^>]*>.*?</dataValidation>', '', text
    ).replace('</worksheet>', x14 + '</worksheet>'))


def frames() -> dict:
    frame = pd.DataFrame([['Kano', 'Dala', 'Yes', 'Inhabited', 1, 1, 'T1', 'AB12', '']] * 4, columns=HEADERS)
    frame['Comment'] = None
    return {'Kano Dala': frame.head(2), 'Kano Fagge': frame}


def write(source, sheets: dict) -> openpyxl.Workbook:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        validations = ValidationWriter(writer.book, source)
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
            validations.apply(name, frame)
        validations.finish()
    buffer.seek(0)
    return openpyxl.load_workbook(buffer)


def by_column(sheet) -> dict:
    return {str(dv.sqref).split(':')[0].rstrip('0123456789'): dv for dv in sheet.data_validations.dataValidation}


def cells(book, reference: str) -> list:
    sheet, area = reference.split('!')
    return [cell.value for row in book[sheet.strip("'")][area.replace('$', '')] for cell in row]


class ReadRules(unittest.TestCase):
    def test_every_rule_is_read_by_header(self):
        source = read_validation_rules(source_workbook())
        rules = {rule.header: rule for rule in source.rules}
        self.assertEqual(set(rules), set(HEADERS) - {'Note'})
        self.assertEqual(rules['Accessibility'].formula1, '"Yes,No,Partially"')
        self.assertEqual(rules['Accessibility'].options['error'], 'Pick one')
        self.assertEqual(rules['Status'].formula1, 'Lists!$A$1:$A$3')       # copied as written
        self.assertEqual(rules['Day'].formula1, 'Days')
        self.assertEqual(rules['LGA'].formula1, 'INDIRECT($A2)')
        self.assertEqual(rules['Code'].formula1, 'LEN(H2)=4')
        self.assertEqual((rules['Population'].formula1, rules['Population'].formula2), ('0', '100000'))
        self.assertEqual(rules['Team'].formula1, f"'{LISTS_SHEET}'!$A$1:$A$2")
        self.assertEqual(source.lists, [('T1', 'T2')])

    def test_what_the_rules_rely_on_is_collected(self):
        source = read_validation_rules(source_workbook())
        self.assertEqual(set(source.sheets), {'Lists', 'LGAs'})
        # INDIRECT can reach any name, so every name comes along
        self.assertEqual(source.names, {'Days': 'Lists!$B$1:$B$3', 'States': 'Lists!$C$1:$C$2',
                                        'Kano': 'LGAs!$A$1:$A$2', 'Kebbi': 'LGAs!$B$1'})

    def test_x14_rules_are_read(self):
        rules = {rule.header: rule for rule in read_validation_rules(with_x14_rule(source_workbook())).rules}
        self.assertEqual(rules['Team'].formula1, 'Lists!$A$2:$A$3')
        self.assertTrue(rules['Team'].options['allowBlank'])

    def test_headers_as_pandas_read_them_name_the_rules(self):
        names = [*HEADERS[:-1], 'Note', 'Status.1']
        rules = {rule.header for rule in read_validation_rules(source_workbook(), names).rules}
        self.assertEqual(rules, set(HEADERS) - {'Note'})

    def test_the_rules_are_found_whatever_the_chunk_size(self):
        content = source_workbook()
        expected = [rule.header for rule in read_validation_rules(content).rules]
        for size in (7, 64, 1000):
            with mock.patch.object(excel_validation, '_CHUNK', size):
                self.assertEqual([rule.header for rule in read_validation_rules(content).rules], expected, size)

    def test_a_dynamic_array_list_becomes_the_range_it_filled(self):
        content = rewrite_sheet(source_workbook(), lambda text: text.replace(
            '<formula1>Lists!$A$1:$A$3</formula1>', '<formula1>_xlfn.ANCHORARRAY(Lists!$A$1)</formula1>'))
        rules = {rule.header: rule for rule in read_validation_rules(content).rules}
        self.assertEqual(rules['Status'].formula1, "'Lists'!$A$1:$A$3")

    def test_no_workbook_or_an_unreadable_one_gives_no_rules(self):
        self.assertFalse(read_validation_rules(None))
        self.assertFalse(read_validation_rules(b'State,LGA\nKano,Dala\n'))

    def test_a_workbook_without_rules_gives_none(self):
        book, buffer = openpyxl.Workbook(), io.BytesIO()
        book.active.append(HEADERS)
        book.save(buffer)
        self.assertFalse(read_validation_rules(buffer.getvalue()))


class WriteRules(unittest.TestCase):
    def setUp(self):
        self.book = write(read_validation_rules(source_workbook()), frames())

    def test_the_rules_reach_every_sheet_over_its_own_rows(self):
        for name, rows in (('Kano Dala', 3), ('Kano Fagge', 5)):
            found = by_column(self.book[name])
            self.assertEqual(set(found), set('ABCDEFGH'))
            self.assertEqual(str(found['C'].sqref), f'C2:C{rows}')
            self.assertEqual(found['C'].formula1, '"Yes,No,Partially"')
            self.assertEqual(found['F'].type, 'whole')
            self.assertEqual(found['H'].formula1, 'LEN(H2)=4')

    def test_lookup_sheets_and_names_come_along_hidden(self):
        book = self.book
        self.assertEqual(book.sheetnames[:2], ['Kano Dala', 'Kano Fagge'])
        for title in ('Lists', 'LGAs', LISTS_SHEET):
            self.assertEqual(book[title].sheet_state, 'hidden')
        self.assertEqual(cells(book, by_column(book['Kano Fagge'])['D'].formula1), ['Inhabited', 'Abandoned', 'Migrated'])
        self.assertEqual(cells(book, book.defined_names['Kano'].attr_text), ['Dala', 'Fagge'])   # INDIRECT($A2)
        self.assertEqual(cells(book, book.defined_names['Days'].attr_text), [1, 2, 3])
        self.assertEqual(cells(book, by_column(book['Kano Dala'])['G'].formula1), ['T1', 'T2'])

    def test_columns_moved_or_missing_still_get_their_rule(self):
        moved = frames()['Kano Fagge'][['Status', 'State', 'LGA']]
        found = by_column(write(read_validation_rules(source_workbook()), {'Moved': moved})['Moved'])
        self.assertEqual(set(found), {'A', 'B', 'C'})
        self.assertEqual(found['A'].formula1, 'Lists!$A$1:$A$3')

    def test_a_lookup_sheet_named_like_a_new_sheet_is_renamed_and_followed(self):
        book = write(read_validation_rules(source_workbook()), {'Lists': frames()['Kano Fagge']})
        self.assertEqual(book['Lists'].sheet_state, 'visible')
        status = by_column(book['Lists'])['D'].formula1
        self.assertEqual(status, "'Lists (1)'!$A$1:$A$3")
        self.assertEqual(cells(book, status), ['Inhabited', 'Abandoned', 'Migrated'])
        self.assertEqual(book.defined_names['Days'].attr_text, "'Lists (1)'!$B$1:$B$3")

    def test_without_input_rules_nothing_is_added(self):
        book = write(read_validation_rules(None), frames())
        self.assertEqual(book.sheetnames, ['Kano Dala', 'Kano Fagge'])
        self.assertEqual(by_column(book['Kano Fagge']), {})


if __name__ == '__main__':
    unittest.main()
