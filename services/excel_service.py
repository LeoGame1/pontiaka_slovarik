import io
from dataclasses import dataclass, field

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from utils.helpers import (
    check_pontic_text,
    clean_text,
    normalize_russian,
    pontic_key,
    pontic_loose_key,
)

HEADERS = ["Русское слово", "Понтийское слово", "Транскрипция", "Значение / примечание"]
MAX_ROWS = 50000

# Допустимые варианты заголовков колонок (в нижнем регистре, ё -> е)
_ALIASES = {
    "русское слово": "russian", "русский": "russian",
    "понтийское слово": "pontic", "понтийский": "pontic",
    "транскрипция": "transcription", "произношение": "transcription",
    "значение / примечание": "note", "значение/примечание": "note",
    "примечание": "note", "значение": "note",
}
_REQUIRED = {
    "russian": "Русское слово",
    "pontic": "Понтийское слово",
    "transcription": "Транскрипция",
}


class ExcelError(Exception):
    """Файл нельзя прочитать или у него неверная структура."""


@dataclass
class RowData:
    row_number: int
    russian: str
    pontic: str
    transcription: str
    note: str


@dataclass
class ParseResult:
    rows: list = field(default_factory=list)
    errors: list = field(default_factory=list)    # блокируют загрузку
    warnings: list = field(default_factory=list)  # админ может подтвердить
    removed: list = field(default_factory=list)   # полные повторы, удалённые автоматически
    notes: list = field(default_factory=list)     # справочная информация

    @property
    def ok(self) -> bool:
        return not self.errors


def build_workbook(entries) -> bytes:
    """Собирает xlsx со всеми записями. Греческие буквы сохраняются как есть."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Словарь"

    for col, title in enumerate(HEADERS, 1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.font = Font(bold=True)
    for letter, width in zip("ABCD", (28, 30, 30, 50)):
        ws.column_dimensions[letter].width = width
    ws.freeze_panes = "A2"

    for row, e in enumerate(entries, 2):
        values = [e.russian, e.pontic, e.transcription, e.note or ""]
        for col, value in enumerate(values, 1):
            cell = ws.cell(row=row, column=col, value=value)
            # ячейка, начинающаяся с «=», остаётся текстом, а не формулой
            if isinstance(value, str) and value[:1] in "=+-@":
                cell.data_type = "s"

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def build_template() -> bytes:
    """Пустой шаблон: только заголовки, без примеров слов."""
    return build_workbook([])


def _cell(row, columns: dict, key: str) -> str:
    index = columns.get(key)
    if index is None or index >= len(row) or row[index] is None:
        return ""
    return clean_text(row[index])


def _rows_text(rows) -> str:
    return ", ".join(str(r.row_number) for r in rows)


def parse_file(path) -> ParseResult:
    """Читает .xlsx и проверяет данные. Сама ничего в базу не пишет."""
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise ExcelError("Не удалось открыть файл. Нужен корректный Excel-файл .xlsx.") from exc

    try:
        ws = wb["Словарь"] if "Словарь" in wb.sheetnames else wb.worksheets[0]
        rows_iter = ws.iter_rows(values_only=True)
        header = next(rows_iter, None)
        if header is None:
            raise ExcelError("Файл пустой.")

        # Находим номера колонок по заголовкам
        columns: dict[str, int] = {}
        for index, title in enumerate(header):
            name = " ".join(str(title or "").lower().replace("ё", "е").split())
            key = _ALIASES.get(name)
            if key and key not in columns:
                columns[key] = index

        missing = [title for key, title in _REQUIRED.items() if key not in columns]
        if missing:
            raise ExcelError(
                "В файле нет обязательных колонок: " + ", ".join(f"«{m}»" for m in missing)
                + ".\nОжидаемые заголовки: " + " | ".join(HEADERS)
            )

        result = ParseResult()
        seen: dict[tuple, RowData] = {}

        for row_number, row in enumerate(rows_iter, start=2):  # строка 1 — заголовок
            if row_number - 1 > MAX_ROWS:
                raise ExcelError(f"Слишком много строк (максимум {MAX_ROWS}).")

            ru = _cell(row, columns, "russian")
            pontic = _cell(row, columns, "pontic")
            trans = _cell(row, columns, "transcription")
            note = _cell(row, columns, "note")
            if not (ru or pontic or trans or note):
                continue  # полностью пустая строка

            row_ok = True
            for title, value in (("Русское слово", ru), ("Понтийское слово", pontic), ("Транскрипция", trans)):
                if not value:
                    result.errors.append(f"Строка {row_number}: пустое поле «{title}»")
                    row_ok = False
                elif len(value) > 255:
                    result.errors.append(f"Строка {row_number}: поле «{title}» длиннее 255 символов")
                    row_ok = False
            if not row_ok:
                continue

            # Повтор: то же русское слово и то же понтийское (регистр не важен)
            key = (normalize_russian(ru), pontic_key(pontic))
            first = seen.get(key)
            if first is not None:
                same = (
                    first.transcription.casefold() == trans.casefold()
                    and first.note.casefold() == note.casefold()
                )
                if same:
                    result.removed.append(
                        f"строка {row_number} повторяет строку {first.row_number}: «{ru}» — «{pontic}»"
                    )
                else:
                    result.errors.append(
                        f"Строка {row_number}: пара «{ru}» — «{pontic}» уже есть в строке {first.row_number}, "
                        "но транскрипция или примечание отличаются. Оставь одну строку"
                    )
                continue

            data = RowData(row_number, ru, pontic, trans, note)
            seen[key] = data
            result.rows.append(data)

            bad = check_pontic_text(pontic)
            if bad:
                chars = ", ".join(f"«{c}»" for c in bad[:5])
                result.warnings.append(
                    f"Строка {row_number}: в понтийском слове «{pontic}» не греческие символы: {chars}"
                )

        # Похожие записи и справочная информация
        by_russian: dict[str, list[RowData]] = {}
        for data in result.rows:
            by_russian.setdefault(normalize_russian(data.russian), []).append(data)

        for rows in by_russian.values():
            loose: dict[str, RowData] = {}
            for data in rows:
                k = pontic_loose_key(data.pontic)
                if k in loose:
                    other = loose[k]
                    result.warnings.append(
                        f"Строки {other.row_number} и {data.row_number}: «{data.russian}» — «{other.pontic}» "
                        f"и «{data.pontic}» отличаются только ударением, возможно, это повтор"
                    )
                else:
                    loose[k] = data

        multi = [rows for rows in by_russian.values() if len(rows) > 1]
        if multi:
            examples = "; ".join(f"«{r[0].russian}» (строки {_rows_text(r)})" for r in multi[:3])
            result.notes.append(f"Слов с несколькими переводами: {len(multi)}. Например: {examples}")

        by_pontic: dict[str, list[RowData]] = {}
        for data in result.rows:
            by_pontic.setdefault(pontic_key(data.pontic), []).append(data)
        shared = [
            rows for rows in by_pontic.values()
            if len({normalize_russian(r.russian) for r in rows}) > 1
        ]
        if shared:
            examples = "; ".join(f"«{r[0].pontic}» (строки {_rows_text(r)})" for r in shared[:3])
            result.notes.append(
                f"Понтийских слов, которые повторяются у разных русских слов: {len(shared)}. Например: {examples}"
            )

        if not result.rows and not result.errors:
            raise ExcelError("В файле нет данных: после строки заголовков не найдено ни одного слова.")
        return result
    finally:
        wb.close()