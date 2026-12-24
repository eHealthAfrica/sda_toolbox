"""Carry the data-validation rules (drop-downs, number limits, input messages) of an uploaded workbook over to
the sheets a tool builds from it, so the new sheets validate exactly as the input did.

* The rules are read from the XML that follows the cell data of the sheet, never by parsing the cells: a master
  list's sheet is hundreds of MB of XML and its rules are a few KB at the end. Both the standard rules and the
  x14 rules (which openpyxl drops, and which Excel writes for lists kept on another sheet) are read.
* A rule is kept per column header, so it follows its column into every new sheet whatever the position.
* Formulas are copied as written. What they rely on comes along: the sheets they point at (a "Lists" sheet) are
  copied as hidden sheets of the same name, and the named ranges they use (including every name, when a rule uses
  INDIRECT, as dependent State > LGA > Ward drop-downs do) are recreated. Dynamic-array lists (ANCHORARRAY, F1#)
  become plain ranges, since the copied cells hold values, not the formula that spilled them.
* A list kept on the data sheet itself cannot be pointed at any more (its rows are split across the new sheets):
  its values are read once and written to one hidden sheet that the drop-downs point at.
"""
import io
import logging
import re
import zipfile
import posixpath
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional, Sequence
from xml.etree import ElementTree as ET

import openpyxl
import pandas as pd
from openpyxl.formula.tokenizer import Token, Tokenizer
from openpyxl.utils import column_index_from_string, get_column_letter, quote_sheetname, range_boundaries
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

_MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
_X14 = '{http://schemas.microsoft.com/office/spreadsheetml/2009/9/main}'
_XM = '{http://schemas.microsoft.com/office/excel/2006/main}'
_REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'

# A name that sheet_name() in dataops.disaggregate can never produce (it turns '_' into ' '), so it cannot clash.
LISTS_SHEET = '_validation_lists'
SHEET_NAME_MAX = 31

_TEXT_OPTIONS = ('type', 'operator', 'errorTitle', 'error', 'promptTitle', 'prompt', 'errorStyle', 'imeMode')
_FLAG_OPTIONS = ('allowBlank', 'showDropDown', 'showInputMessage', 'showErrorMessage')

_ROOT_TAG = re.compile(rb'<(?:\w+:)?worksheet\b[^>]*>')
_CELLS_END = re.compile(rb'</(?:\w+:)?sheetData\s*>|<(?:\w+:)?sheetData\s*/>')
_CHUNK = 1 << 22

_REF = r"(?:'(?:[^']|'')+'|[A-Za-z_][\w.]*)!\$?[A-Za-z]{1,3}\$?\d+|\$?[A-Za-z]{1,3}\$?\d+"
_SPILL_HASH = re.compile(rf"({_REF})#")
_ANCHORARRAY = re.compile(rf"_xlfn\.ANCHORARRAY\(\s*({_REF})\s*\)", re.IGNORECASE)


@dataclass
class ColumnRule:
    """One validation rule for the column with this header. Formulas are as Excel stores them (no '=')."""
    header: str
    options: dict
    formula1: Optional[str] = None
    formula2: Optional[str] = None


@dataclass
class SourceValidation:
    """The rules of the input and what they rely on."""
    rules: list[ColumnRule] = field(default_factory=list)
    sheets: dict[str, list[tuple]] = field(default_factory=dict)    # lookup sheet title -> its rows of values
    names: dict[str, str] = field(default_factory=dict)             # named range -> what it refers to
    lists: list[tuple] = field(default_factory=list)                # columns of LISTS_SHEET (data-sheet lists)

    def __bool__(self) -> bool:
        return bool(self.rules)

    @property
    def headers(self) -> set[str]:
        return {rule.header for rule in self.rules}


def read_validation_rules(content: Optional[bytes], headers: Optional[Sequence[Any]] = None) -> SourceValidation:
    """The validation rules of the first sheet of an .xlsx workbook (the sheet the tools read).

    headers: the sheet's column names in order, as pandas read them. Rules are then keyed by those names, which are
    the names the new sheets have, and the workbook itself is only opened if a rule needs values from it.

    Never raises: a workbook whose rules cannot be read gives no rules, and the caller falls back to its own."""
    if not content:
        return SourceValidation()
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            layout = _Layout.read(archive)
            with archive.open(layout.data_part) as stream:
                raw = _raw_rules(_after_cells(stream))
    except Exception as e:     # not an .xlsx (an .xls renamed, a corrupt file): pandas already read it or refused it
        logging.warning(f'Could not read the validation rules of the workbook: {e}')
        return SourceValidation()
    if not raw:
        return SourceValidation()

    source = _Source(content, layout, headers)
    try:
        result = source.build(raw)
        logging.info(f'Input workbook validation: {len(result.rules)} column rule(s), lookup sheets '
                     f'{sorted(result.sheets) or "none"}, named ranges {sorted(result.names) or "none"}')
        return result
    except Exception as e:
        logging.warning(f'Could not read the validation rules of the workbook: {e}')
        return SourceValidation()
    finally:
        source.close()


class ValidationWriter:
    """Adds the input's rules to sheets of a workbook being written. Call finish() once every sheet is written:
    it adds the lookup sheets and named ranges the rules rely on."""

    def __init__(self, book: Any, source: Optional[SourceValidation]):
        self.book = book
        self.source = source or SourceValidation()
        self._written: list[DataValidation] = []

    def __bool__(self) -> bool:
        return bool(self.source)

    def apply(self, sheet_name: str, data: pd.DataFrame) -> None:
        if not self.source or data.empty:
            return
        sheet = self.book[sheet_name]
        positions = {str(column).strip(): index for index, column in enumerate(data.columns, start=1)}
        last_row = len(data) + 1
        for rule in self.source.rules:
            index = positions.get(rule.header)
            if index is None:
                continue
            letter = get_column_letter(index)
            validation = DataValidation(formula1=rule.formula1, formula2=rule.formula2, **rule.options)
            validation.add(f'{letter}2:{letter}{last_row}')
            sheet.add_data_validation(validation)
            self._written.append(validation)

    def finish(self) -> None:
        if not self._written:
            return
        taken = {name.lower() for name in self.book.sheetnames}
        renamed = {}
        for title in self.source.sheets:            # a lookup sheet named like one of the new sheets is renamed
            if title.lower() in taken:
                renamed[title] = _free_name(title, taken)
            taken.add(renamed.get(title, title).lower())

        for title, rows in self.source.sheets.items():
            _write_rows(self.book, renamed.get(title, title), rows)
        if self.source.lists:
            _write_rows(self.book, LISTS_SHEET, _as_rows(self.source.lists))

        rename = (lambda formula: _rename_sheets(formula, renamed)) if renamed else (lambda formula: formula)
        for validation in self._written:
            validation.formula1 = rename(validation.formula1)
            validation.formula2 = rename(validation.formula2)
        for name, refers_to in self.source.names.items():
            if name not in self.book.defined_names:
                self.book.defined_names[name] = DefinedName(name, attr_text=rename(refers_to))


# ------------------------------------------------------------------------------------------- reading the XML

@dataclass
class _Layout:
    """What workbook.xml says: the sheet the tools read, every sheet's title, and the named ranges."""
    data_title: str
    data_part: str
    titles: list[str]
    names: dict[str, str]

    @classmethod
    def read(cls, archive: zipfile.ZipFile) -> '_Layout':
        book_part = 'xl/workbook.xml'
        for rel in ET.fromstring(archive.read('_rels/.rels')):
            if rel.get('Type', '').endswith('/officeDocument'):
                book_part = rel.get('Target', book_part).lstrip('/')
        folder = posixpath.dirname(book_part)
        book = ET.fromstring(archive.read(book_part))
        rels = {rel.get('Id'): rel for rel in ET.fromstring(
            archive.read(posixpath.join(folder, '_rels', posixpath.basename(book_part) + '.rels')))}

        sheets = list(book.iter(f'{_MAIN}sheet'))
        titles = [sheet.get('name') for sheet in sheets]
        # The first worksheet (not chart sheet): the one pandas reads with sheet_name=0.
        first = next(sheet for sheet in sheets if rels[sheet.get(f'{_REL}id')].get('Type', '').endswith('/worksheet'))
        target = rels[first.get(f'{_REL}id')].get('Target')
        part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join(folder, target))

        position, names = titles.index(first.get('name')), {}
        for item in book.iter(f'{_MAIN}definedName'):
            name, text, local = item.get('name', ''), (item.text or '').strip(), item.get('localSheetId')
            if name.startswith('_xlnm.') or not text:
                continue
            if local is not None:              # a name of one sheet: only the data sheet's, and it wins
                if int(local) == position:
                    names[name] = text
            elif name not in names:
                names[name] = text
        return cls(first.get('name'), part, titles, names)


def _after_cells(stream: Any) -> bytes:
    """The worksheet's XML without its cells: the root tag and everything after </sheetData>, where the rules are.
    The cells are skipped by a byte search, not parsed, so a 400 MB sheet takes seconds, not minutes."""
    root, buffer = None, b''
    while chunk := stream.read(_CHUNK):
        buffer += chunk
        if root is None:
            found = _ROOT_TAG.search(buffer)
            if not found:
                continue
            root = found.group(0)
        end = _cells_end(buffer)
        if end is not None:
            return root + buffer[end:] + stream.read()
        buffer = buffer[-64:]          # a tag split across two chunks is still found
    return b''


def _cells_end(buffer: bytes) -> Optional[int]:
    """Where </sheetData> (or an empty <sheetData/>) ends. bytes.find runs at memory speed; a regex over the
    whole sheet took seconds per 100 MB."""
    start = 0
    while (at := buffer.find(b'sheetData', start)) != -1:
        start = at + 9
        found = _CELLS_END.search(buffer, max(0, at - 12), at + 24)
        if found and found.start() <= at:
            return found.end()
    return None


def _raw_rules(xml: bytes) -> list[tuple[dict, str, Optional[str], Optional[str]]]:
    """(attributes, sqref, formula1, formula2) of every rule, standard and x14 alike."""
    if not xml:
        return []
    rules = []
    for element in ET.fromstring(xml).iter():
        if element.tag == f'{_MAIN}dataValidation':
            rules.append((dict(element.attrib), element.get('sqref', ''),
                          element.findtext(f'{_MAIN}formula1'), element.findtext(f'{_MAIN}formula2')))
        elif element.tag == f'{_X14}dataValidation':
            rules.append((dict(element.attrib), element.findtext(f'{_XM}sqref', ''),
                          element.findtext(f'{_X14}formula1/{_XM}f'), element.findtext(f'{_X14}formula2/{_XM}f')))
    return rules


# ------------------------------------------------------------------------------------- what the rules rely on

class _Unresolvable(Exception):
    pass


class _Source:
    """Rewrites the rules' formulas for the new workbook and collects the sheets and names they rely on."""

    def __init__(self, content: bytes, layout: _Layout, headers: Optional[Sequence[Any]]):
        self._content = content
        self._book = None
        self.layout = layout
        self.title = layout.data_title
        self._headers = headers
        self.result = SourceValidation()
        self._list_refs: dict[tuple, str] = {}
        self._names = layout.names
        self._lookup = {name.lower(): name for name in self._names}

    @property
    def book(self) -> Any:
        """The workbook, opened only when a rule needs values from it (opening a large one takes seconds)."""
        if self._book is None:
            self._book = openpyxl.load_workbook(io.BytesIO(self._content), read_only=True, data_only=True)
        return self._book

    def close(self) -> None:
        if self._book is not None:
            self._book.close()

    def build(self, raw: list) -> SourceValidation:
        header_row = self._headers
        if header_row is None:
            header_row = next(self.book[self.title].iter_rows(min_row=1, max_row=1, values_only=True), ())
        headers = {index: str(value).strip() for index, value in enumerate(header_row, start=1)
                   if value is not None and str(value).strip()}
        taken = set()
        for attributes, sqref, formula1, formula2 in raw:
            columns = [column for column in _columns(sqref) if headers.get(column) not in (None, *taken)]
            if not columns:
                continue
            options = _options(attributes)
            as_list = options.get('type') == 'list'
            try:
                formula1 = self._formula(formula1, as_list)
                formula2 = self._formula(formula2, False)
            except _Unresolvable as e:
                logging.info(f'Validation rule on {[headers[c] for c in columns]} is not carried over: {e}')
                continue
            for column in columns:         # Excel applies the first rule on a cell; so do we
                taken.add(headers[column])
                self.result.rules.append(ColumnRule(headers[column], options, formula1, formula2))
        return self.result

    def _formula(self, formula: Optional[str], as_list: bool) -> Optional[str]:
        if not formula or formula.lstrip().startswith('"'):
            return formula
        formula = self._spills(formula.strip().lstrip('='))
        tokens = _tokens(formula)
        ranges = [token for token in tokens if token.type == Token.OPERAND and token.subtype == Token.RANGE]
        if any(token.value.upper().startswith('INDIRECT(') for token in tokens):
            for name in list(self._names):       # INDIRECT can reach any name: bring them all
                self._use_name(name)
        if as_list and len(tokens) == 1 and ranges and not self._is_name(ranges[0].value):
            sheet, cells = _split(ranges[0].value)     # a drop-down straight from a range
            if sheet is None or sheet == self.title:
                return self._list_of(self.title, cells)
        for token in ranges:
            token.value = self._reference(token.value, keep_local=True)
        return _render(tokens)

    def _reference(self, value: str, keep_local: bool) -> str:
        if self._is_name(value):
            self._use_name(self._lookup[value.lower()])
            return value
        sheet, cells = _split(value)
        if sheet is None:
            # A local reference: in a rule, relative to the cell being checked, whose columns the new sheets keep.
            if keep_local:
                return value
            raise _Unresolvable(f'{value} has no sheet')
        if sheet == self.title:
            # The data sheet: in a rule, the same cells of the new sheet; in a named list, its values.
            return cells if keep_local else self._list_of(sheet, cells)
        if sheet.startswith('[') or sheet not in self.layout.titles:
            raise _Unresolvable(f'{value} is in another workbook or a missing sheet')
        if sheet not in self.result.sheets:
            self.result.sheets[sheet] = _rows(self.book[sheet])
        return value

    def _use_name(self, name: str) -> None:
        if name in self.result.names:
            return
        self.result.names[name] = ''          # marked first, so names that refer to each other end
        try:
            tokens = _tokens(self._spills(self._names[name].lstrip('=')))
            for token in tokens:
                if token.type == Token.OPERAND and token.subtype == Token.RANGE:
                    token.value = self._reference(token.value, keep_local=False)
            self.result.names[name] = _render(tokens)
        except _Unresolvable as e:
            logging.info(f'Named range {name} is not carried over: {e}')
            del self.result.names[name]

    def _is_name(self, value: str) -> bool:
        return value.lower() in self._lookup

    def _list_of(self, sheet: str, cells: str) -> str:
        values = _distinct(self._values(sheet, cells))
        if not values:
            raise _Unresolvable(f'{sheet}!{cells} has no values')
        if values not in self._list_refs:
            self.result.lists.append(values)
            letter = get_column_letter(len(self.result.lists))
            self._list_refs[values] = f'{quote_sheetname(LISTS_SHEET)}!${letter}$1:${letter}${len(values)}'
        return self._list_refs[values]

    def _values(self, sheet: str, cells: str) -> Iterator[Any]:
        min_col, min_row, max_col, max_row = range_boundaries(cells.replace('$', ''))
        for row in self.book[sheet].iter_rows(min_row=min_row or 1, max_row=max_row, min_col=min_col or 1,
                                              max_col=max_col, values_only=True):
            yield from row

    def _spills(self, formula: str) -> str:
        """F1# and ANCHORARRAY(F1) -> the range the array filled, read from the values (copied without formulas).
        Only downwards: a list for a drop-down is one column, and the cells beside it may be other data."""
        def concrete(match: re.Match) -> str:
            sheet, cell = _split(match.group(1))
            title = sheet or self.title
            if title not in self.layout.titles:
                raise _Unresolvable(f'{match.group(0)} is in a missing sheet')
            col, row = _cell(cell)
            source = self.book[title]
            height = _run_length(v for (v,) in source.iter_rows(min_row=row, min_col=col, max_col=col, values_only=True))
            letter = get_column_letter(col)
            prefix = f'{quote_sheetname(sheet)}!' if sheet else ''
            return f'{prefix}${letter}${row}:${letter}${row + max(height, 1) - 1}'
        return _ANCHORARRAY.sub(concrete, _SPILL_HASH.sub(concrete, formula))


# ------------------------------------------------------------------------------------------------- helpers

def _tokens(formula: str) -> list:
    try:
        return Tokenizer('=' + formula).items
    except Exception as e:
        raise _Unresolvable(f'formula {formula!r} could not be read: {e}')


def _render(tokens: list) -> str:
    return ''.join(token.value for token in tokens)


def _split(reference: str) -> tuple[Optional[str], str]:
    """'My Sheet'!$A$1:$A$5 -> ('My Sheet', '$A$1:$A$5'); $A$1 -> (None, '$A$1')."""
    if '!' not in reference:
        return None, reference
    sheet, cells = reference.rsplit('!', 1)
    if sheet.startswith("'") and sheet.endswith("'"):
        sheet = sheet[1:-1].replace("''", "'")
    return sheet, cells


def _cell(reference: str) -> tuple[int, int]:
    match = re.fullmatch(r'\$?([A-Za-z]{1,3})\$?(\d+)', reference)
    return column_index_from_string(match.group(1).upper()), int(match.group(2))


def _run_length(values: Any) -> int:
    count = 0
    for value in values:
        if value is None or (isinstance(value, str) and not value.strip()):
            break
        count += 1
    return count


def _rename_sheets(formula: Optional[str], renamed: dict[str, str]) -> Optional[str]:
    if not formula or formula.startswith('"'):
        return formula
    tokens = _tokens(formula)
    for token in tokens:
        if token.type == Token.OPERAND and token.subtype == Token.RANGE:
            sheet, cells = _split(token.value)
            if sheet in renamed:
                token.value = f'{quote_sheetname(renamed[sheet])}!{cells}'
    return _render(tokens)


def _free_name(title: str, taken: set[str]) -> str:
    for number in range(1, 1000):
        suffix = f' ({number})'
        candidate = title[:SHEET_NAME_MAX - len(suffix)] + suffix
        if candidate.lower() not in taken:
            return candidate
    raise ValueError(f'No free sheet name for {title}')


def _rows(sheet: Any) -> list[tuple]:
    return [tuple(row) for row in sheet.iter_rows(min_row=1, min_col=1, values_only=True)]


def _as_rows(columns: list[tuple]) -> list[tuple]:
    height = max(len(column) for column in columns)
    return [tuple(column[i] if i < len(column) else None for column in columns) for i in range(height)]


def _write_rows(book: Any, title: str, rows: list[tuple]) -> None:
    sheet = book.create_sheet(title)
    sheet.sheet_state = 'hidden'
    for row_number, row in enumerate(rows, start=1):
        for column_number, value in enumerate(row, start=1):
            if value is not None:
                sheet.cell(row=row_number, column=column_number, value=value)


def _distinct(values: Iterator[Any]) -> tuple:
    seen = {}
    for value in values:
        text = _as_text(value)
        if text:
            seen.setdefault(text, None)
    return tuple(seen)


def _as_text(value: Any) -> str:
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _options(attributes: dict) -> dict:
    options = {key: attributes[key] for key in _TEXT_OPTIONS if attributes.get(key)}
    options.update({key: attributes[key].lower() in ('1', 'true') for key in _FLAG_OPTIONS if key in attributes})
    return options


def _columns(sqref: str) -> list[int]:
    """The columns a rule covers below the header row."""
    columns = []
    for part in sqref.split():
        try:
            min_col, _, max_col, max_row = range_boundaries(part)
        except ValueError:
            continue
        if min_col is None or (max_row is not None and max_row < 2):
            continue
        columns.extend(column for column in range(min_col, max_col + 1) if column not in columns)
    return columns
