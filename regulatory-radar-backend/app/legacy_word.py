"""Read the main text story from a Word 97–2003 binary document."""

import re
from pathlib import Path
from struct import Struct, error as StructError

from olefile import OleFileIO

_U16 = Struct("<H")
_U32 = Struct("<I")
_FC_CLX_INDEX = 33
_COMPRESSED = 0x40000000
_MAX_TEXT_CHARACTERS = 250_000
_FIELD_START, _FIELD_SEPARATOR, _FIELD_END = "\x13\x14\x15"


def _read_main_story(document: bytes, table: bytes, start: int, length: int, char_count: int) -> str:
    # MS-DOC Clx contains optional Prc records followed by a Pcdt.
    clx = table[start:start + length]
    if len(clx) != length:
        raise ValueError("Таблица текста DOC повреждена.")
    cursor = 0
    while cursor < len(clx) and clx[cursor] == 1:
        cursor += 3 + _U16.unpack_from(clx, cursor + 1)[0]
    if cursor >= len(clx) or clx[cursor] != 2:
        raise ValueError("Таблица текста DOC не найдена.")
    length = _U32.unpack_from(clx, cursor + 1)[0]
    plc = clx[cursor + 5:cursor + 5 + length]
    if len(plc) != length or length < 16 or (length - 4) % 12:
        raise ValueError("Таблица текста DOC повреждена.")

    count = (length - 4) // 12
    descriptors = 4 * (count + 1)
    if _U32.unpack_from(plc, 0)[0] != 0:
        raise ValueError("Начало текста DOC повреждено.")
    text = bytearray()
    end_cp = 0
    for index in range(count):
        cp = end_cp
        end_cp = _U32.unpack_from(plc, (index + 1) * 4)[0]
        if end_cp <= cp:
            raise ValueError("Границы фрагмента DOC повреждены.")
        if cp >= char_count:
            break
        size = min(end_cp, char_count) - cp
        storage = _U32.unpack_from(plc, descriptors + index * 8 + 2)[0]
        compressed = bool(storage & _COMPRESSED)
        offset = storage & 0x3FFFFFFF
        if compressed:
            offset //= 2
        byte_count = size if compressed else size * 2
        segment = document[offset:offset + byte_count]
        if len(segment) != byte_count:
            raise ValueError("Фрагмент DOC выходит за границы файла.")
        if compressed:
            segment = segment.decode("cp1252", errors="replace").encode("utf-16-le")
        text.extend(segment)
    if end_cp < char_count:
        raise ValueError("Текст DOC неполный.")
    return text.decode("utf-16-le", errors="replace")


def _visible_text(text: str) -> str:
    # Word fields store an instruction and a display value. Keep the display value.
    parts = []
    fields = []
    for char in text:
        if char == _FIELD_START:
            fields.append(False)
        elif char == _FIELD_SEPARATOR and fields:
            fields[-1] = True
        elif char == _FIELD_END and fields:
            fields.pop()
        elif not fields or all(fields):
            parts.append(char)
    return re.sub(r"[\x00-\x08\x0e-\x1f]", " ", "".join(parts))


def read_legacy_word(path: Path) -> list[str]:
    """Extract display text without launching Word or processing embedded objects."""
    try:
        with OleFileIO(str(path)) as ole:
            if not ole.exists("WordDocument"):
                raise ValueError("Файл не содержит документа Word.")
            with ole.openstream("WordDocument") as stream:
                document = stream.read()
            signature, version = _U16.unpack_from(document)[0], _U16.unpack_from(document, 2)[0]
            if signature != 0xA5EC or version < 0x00C1:
                raise ValueError("Поддерживаются файлы DOC формата Word 97–2003.")
            flags = _U16.unpack_from(document, 10)[0]
            if flags & 0x8100:
                raise ValueError("Файл DOC защищён паролем.")
            table_name = "1Table" if flags & 0x0200 else "0Table"
            if not ole.exists(table_name):
                raise ValueError("Таблица текста DOC не найдена.")
            with ole.openstream(table_name) as stream:
                table = stream.read()

        # FibBase is followed by length-prefixed groups of 16- and 32-bit fields.
        lw_count_pos = 34 + 2 * _U16.unpack_from(document, 32)[0]
        lw_pos = lw_count_pos + 2
        lw_count = _U16.unpack_from(document, lw_count_pos)[0]
        if lw_count < 4:
            raise ValueError("Заголовок DOC повреждён.")
        char_count = _U32.unpack_from(document, lw_pos + 12)[0]
        if char_count > _MAX_TEXT_CHARACTERS:
            raise ValueError("В DOC слишком много текста для одной проверки. Разделите файл.")
        if char_count == 0:
            return []
        offsets_count_pos = lw_pos + 4 * lw_count
        if _U16.unpack_from(document, offsets_count_pos)[0] <= _FC_CLX_INDEX:
            raise ValueError("Таблица текста DOC не найдена.")
        clx_pos = offsets_count_pos + 2 + 8 * _FC_CLX_INDEX
        start = _U32.unpack_from(document, clx_pos)[0]
        length = _U32.unpack_from(document, clx_pos + 4)[0]
        text = _read_main_story(document, table, start, length, char_count)
    except (OSError, StructError):
        raise ValueError("Не удалось прочитать файл DOC.") from None
    return _visible_text(text).splitlines()
