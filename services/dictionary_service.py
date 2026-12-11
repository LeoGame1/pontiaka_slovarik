import asyncio
import difflib
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from database.database import session_factory
from database.models import DictionaryEntry, ImportHistory
from services import excel_service
from utils.helpers import (
    clean_text,
    normalize_russian,
    pontic_key,
    pontic_loose_key,
    pontic_search_key,
    russian_stem,
)

BACKUP_DIR = Path(__file__).resolve().parent.parent / "backups"
EDITABLE_FIELDS = {"russian", "pontic", "transcription", "note"}


class DuplicateEntry(Exception):
    """Такая пара «русское слово — понтийское слово» уже есть в словаре."""


class BusyError(Exception):
    """Сейчас уже идёт замена словаря."""


# ---------------------------------------------------------------- поиск по русскому слову
async def search(query: str) -> list[DictionaryEntry]:
    """Точное совпадение (без учёта регистра, ё/е и знаков препинания)."""
    norm = normalize_russian(query)
    if not norm:
        return []
    async with session_factory() as session:
        result = await session.scalars(
            select(DictionaryEntry)
            .where(DictionaryEntry.russian_norm == norm)
            .order_by(DictionaryEntry.id)
        )
        return list(result)


async def search_similar(query: str, limit: int = 10) -> list[DictionaryEntry]:
    """Близкие формы слова («домам» -> «дом»). Только для однословных запросов."""
    norm = normalize_russian(query)
    if not norm or " " in norm:
        return []
    stem = russian_stem(norm)
    if len(stem) < 3:
        return []

    async with session_factory() as session:
        result = await session.scalars(
            select(DictionaryEntry)
            .where(DictionaryEntry.russian_norm.startswith(stem, autoescape=True))
            .order_by(DictionaryEntry.russian_norm, DictionaryEntry.id)
            .limit(300)
        )
        candidates = list(result)

    similar = [
        e for e in candidates
        if " " not in e.russian_norm
        and len(e.russian_norm) - len(stem) <= 4
        and russian_stem(e.russian_norm) == stem
    ]
    return similar[:limit]


async def search_in_phrases(query: str, limit: int = 10) -> list[DictionaryEntry]:
    """Ищет слово внутри многословных записей («дела» -> «как дела»)."""
    norm = normalize_russian(query)
    if not norm or " " in norm or len(norm) < 3:
        return []
    stem = russian_stem(norm)
    needle = stem if len(stem) >= 3 else norm

    async with session_factory() as session:
        result = await session.scalars(
            select(DictionaryEntry)
            .where(DictionaryEntry.russian_norm.contains(needle, autoescape=True))
            .order_by(DictionaryEntry.russian_norm, DictionaryEntry.id)
            .limit(200)
        )
        candidates = list(result)

    found = []
    for entry in candidates:
        words = entry.russian_norm.split()
        if len(words) > 1 and any(w == norm or russian_stem(w) == stem for w in words):
            found.append(entry)
    return found[:limit]


# ---------------------------------------------------------------- обратный поиск
async def search_by_pontic(query: str, limit: int = 10) -> list[DictionaryEntry]:
    """Поиск по понтийскому слову (греческими буквами): без регистра и ударений.

    Сначала точное совпадение, затем (от 3 букв) вхождение в более длинные записи."""
    key = pontic_search_key(query)
    if not key:
        return []
    entries = await all_rows()
    exact = [e for e in entries if pontic_search_key(e.pontic) == key]
    if exact:
        return exact[:limit]
    if len(key) >= 3:
        return [e for e in entries if key in pontic_search_key(e.pontic)][:limit]
    return []


async def search_by_transcription(query: str, limit: int = 10) -> list[DictionaryEntry]:
    """Поиск по транскрипции (русскими буквами): без регистра, ё/е, ударений и знаков препинания."""
    key = normalize_russian(query)
    if not key:
        return []
    entries = await all_rows()
    return [e for e in entries if normalize_russian(e.transcription) == key][:limit]


def _close_entries(key: str, mapping: dict, limit: int) -> list[DictionaryEntry]:
    """Записи, чьи ключи похожи на запрос по написанию (на случай опечатки)."""
    close = difflib.get_close_matches(key, list(mapping), n=limit * 2, cutoff=0.75)
    result, seen = [], set()
    for k in close:
        entry = mapping[k]
        if entry.id not in seen:
            seen.add(entry.id)
            result.append(entry)
        if len(result) == limit:
            break
    return result


async def suggest_spelling(query: str, limit: int = 3) -> list[DictionaryEntry]:
    """Подсказки на случай опечатки: похожие русские слова и транскрипции из словаря."""
    norm = normalize_russian(query)
    if len(norm) < 3:
        return []
    entries = await all_rows()
    mapping: dict[str, DictionaryEntry] = {}
    for entry in entries:
        mapping.setdefault(entry.russian_norm, entry)
    for entry in entries:
        mapping.setdefault(normalize_russian(entry.transcription), entry)
    return _close_entries(norm, mapping, limit)


async def rebuild_norms() -> int:
    """Пересчитывает ключи поиска у всех слов (нужно после смены правил нормализации).

    Возвращает, сколько записей изменено, или -1 при ошибке."""
    changed = 0
    try:
        async with session_factory() as session:
            async with session.begin():
                result = await session.scalars(select(DictionaryEntry))
                for entry in result:
                    norm = normalize_russian(entry.russian)
                    if entry.russian_norm != norm:
                        entry.russian_norm = norm
                        changed += 1
    except IntegrityError:
        logging.exception("Не удалось пересчитать ключи поиска: некоторые записи стали дубликатами")
        return -1
    return changed


# ---------------------------------------------------------------- чтение и правка записей
async def get_entry(entry_id: int) -> DictionaryEntry | None:
    async with session_factory() as session:
        return await session.get(DictionaryEntry, entry_id)


async def find_pair(russian: str, pontic: str) -> DictionaryEntry | None:
    """Ищет запись с тем же русским и понтийским словом (регистр понтийского не важен)."""
    key = pontic_key(pontic)
    async with session_factory() as session:
        result = await session.scalars(
            select(DictionaryEntry)
            .where(DictionaryEntry.russian_norm == normalize_russian(russian))
            .order_by(DictionaryEntry.id)
        )
        for entry in result:
            if pontic_key(entry.pontic) == key:
                return entry
    return None


async def add_entry(russian: str, pontic: str, transcription: str, note: str) -> DictionaryEntry:
    russian, pontic = clean_text(russian), clean_text(pontic)
    try:
        async with session_factory() as session:
            async with session.begin():
                same_word = await session.scalars(
                    select(DictionaryEntry).where(DictionaryEntry.russian_norm == normalize_russian(russian))
                )
                if any(pontic_key(e.pontic) == pontic_key(pontic) for e in same_word):
                    raise DuplicateEntry

                entry = DictionaryEntry(
                    russian=russian,
                    russian_norm=normalize_russian(russian),
                    pontic=pontic,
                    transcription=clean_text(transcription),
                    note=clean_text(note) or None,
                )
                session.add(entry)
    except IntegrityError as exc:
        raise DuplicateEntry from exc
    return entry


async def update_entry(entry_id: int, field: str, value: str) -> DictionaryEntry | None:
    """Меняет одно поле записи. None, если записи нет; DuplicateEntry, если получится дубликат."""
    if field not in EDITABLE_FIELDS:
        raise ValueError(f"Нельзя изменять поле {field}")
    value = clean_text(value)

    async with session_factory() as session:
        async with session.begin():
            entry = await session.get(DictionaryEntry, entry_id)
            if entry is None:
                return None

            # Дубликат проверяем ДО изменения записи
            if field in {"russian", "pontic"}:
                new_russian = value if field == "russian" else entry.russian
                new_pontic = value if field == "pontic" else entry.pontic
                others = list(await session.scalars(
                    select(DictionaryEntry).where(
                        DictionaryEntry.russian_norm == normalize_russian(new_russian),
                        DictionaryEntry.id != entry.id,
                    )
                ))
                if any(pontic_key(o.pontic) == pontic_key(new_pontic) for o in others):
                    raise DuplicateEntry

            if field == "russian":
                entry.russian = value
                entry.russian_norm = normalize_russian(value)
            elif field == "note":
                entry.note = value or None
            else:
                setattr(entry, field, value)
            return entry


async def delete_entry(entry_id: int) -> DictionaryEntry | None:
    async with session_factory() as session:
        async with session.begin():
            entry = await session.get(DictionaryEntry, entry_id)
            if entry is None:
                return None
            await session.delete(entry)
            return entry


async def page(query: str | None, page_number: int, size: int):
    """Одна страница словаря. Возвращает (записи, всего найдено)."""
    stmt = select(DictionaryEntry)
    count_stmt = select(func.count()).select_from(DictionaryEntry)
    norm = normalize_russian(query) if query else ""
    if norm:
        condition = DictionaryEntry.russian_norm.contains(norm, autoescape=True)
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)

    async with session_factory() as session:
        total = int(await session.scalar(count_stmt) or 0)
        result = await session.scalars(
            stmt.order_by(DictionaryEntry.russian_norm, DictionaryEntry.id)
            .offset(max(0, page_number) * size)
            .limit(size)
        )
        return list(result), total


async def all_rows() -> list[DictionaryEntry]:
    async with session_factory() as session:
        result = await session.scalars(
            select(DictionaryEntry).order_by(DictionaryEntry.russian_norm, DictionaryEntry.id)
        )
        return list(result)


async def find_duplicates() -> dict:
    """Ищет повторы в текущем словаре.

    exact: то же русское и то же понтийское слово (отличаются регистром);
    loose: понтийские слова одного русского слова, отличающиеся только ударением."""
    by_russian: dict[str, list[DictionaryEntry]] = {}
    for entry in await all_rows():
        by_russian.setdefault(entry.russian_norm, []).append(entry)

    exact, loose = [], []
    for rows in by_russian.values():
        if len(rows) < 2:
            continue
        seen_exact: dict[str, DictionaryEntry] = {}
        seen_loose: dict[str, DictionaryEntry] = {}
        for entry in rows:
            k = pontic_key(entry.pontic)
            lk = pontic_loose_key(entry.pontic)
            if k in seen_exact:
                exact.append((seen_exact[k], entry))
                continue
            seen_exact[k] = entry
            if lk in seen_loose:
                loose.append((seen_loose[lk], entry))
            else:
                seen_loose[lk] = entry
    return {"exact": exact, "loose": loose}


# ---------------------------------------------------------------- загрузка из Excel
# Замок: пока идёт замена словаря, вторая замена не начнётся
_replace_lock = asyncio.Lock()


@dataclass
class ImportDiff:
    total: int      # слов в новом файле
    added: int      # новых
    updated: int    # изменённых (та же пара, другая транскрипция или примечание)
    deleted: int    # старых, которых нет в файле
    old_total: int  # было в словаре


def is_busy() -> bool:
    return _replace_lock.locked()


async def analyze_import(rows) -> ImportDiff:
    """Сравнивает файл с текущим словарём. В базе ничего не меняет."""
    old = await all_rows()
    old_map = {(e.russian_norm, pontic_key(e.pontic)): (e.transcription, e.note or "") for e in old}
    new_map = {(normalize_russian(r.russian), pontic_key(r.pontic)): (r.transcription, r.note) for r in rows}

    added = sum(1 for k in new_map if k not in old_map)
    updated = sum(1 for k, v in new_map.items() if k in old_map and old_map[k] != v)
    deleted = sum(1 for k in old_map if k not in new_map)
    return ImportDiff(len(new_map), added, updated, deleted, len(old_map))


async def create_backup() -> Path | None:
    """Сохраняет текущий словарь в xlsx (в таком же формате, как для загрузки)."""
    entries = await all_rows()
    if not entries:
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    path = BACKUP_DIR / f"dictionary_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    data = await asyncio.to_thread(excel_service.build_workbook, entries)
    await asyncio.to_thread(path.write_bytes, data)
    return path


async def replace_dictionary(rows, filename: str, admin_id: int) -> ImportDiff:
    """Полная замена словаря: резервная копия, затем одна транзакция."""
    if _replace_lock.locked():
        raise BusyError

    async with _replace_lock:
        diff = await analyze_import(rows)
        await create_backup()

        entries = [
            DictionaryEntry(
                russian=r.russian,
                russian_norm=normalize_russian(r.russian),
                pontic=r.pontic,
                transcription=r.transcription,
                note=r.note or None,
            )
            for r in rows
        ]
        try:
            async with session_factory() as session:
                async with session.begin():
                    # Всё внутри одной транзакции: удалили старое, добавили новое.
                    # Если на любом шаге ошибка, откатывается ВСЁ и старый словарь цел.
                    await session.execute(delete(DictionaryEntry))
                    session.add_all(entries)
                    session.add(ImportHistory(
                        admin_id=admin_id, filename=filename[:255], rows_total=diff.total,
                        added=diff.added, updated=diff.updated, deleted=diff.deleted,
                        status="success",
                    ))
        except Exception as exc:
            logging.exception("Ошибка замены словаря, изменения откатились")
            try:
                async with session_factory() as session:
                    async with session.begin():
                        session.add(ImportHistory(
                            admin_id=admin_id, filename=filename[:255], rows_total=diff.total,
                            status="failed", error=str(exc)[:500],
                        ))
            except Exception:
                logging.exception("Не удалось записать неудачную загрузку в историю")
            raise
        return diff