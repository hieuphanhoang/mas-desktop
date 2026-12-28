"""File bytes to text and back. Only an edit of the Owner may change a byte."""
import codecs
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise, product
import locale
import re
import unicodedata

from charset_normalizer import from_bytes

from .common import Problem

# Contract name -> Python codec. Windows (and browsers) read the four Asian
# names a little wider than their standards, so files hold those characters too.
LEGACY = {**{f"windows-{page}": f"cp{page}" for page in (*range(1250, 1259), 874)},
          "shift_jis": "cp932", "euc-jp": "euc_jp", "gb18030": "gb18030",
          "big5": "cp950", "euc-kr": "cp949"}
CODECS = {"utf-8": "utf_8", "utf-16-le": "utf_16_le", "utf-16-be": "utf_16_be", **LEGACY}
NAMES = {codec: name for name, codec in LEGACY.items()}
BOMS = {"utf-8": codecs.BOM_UTF8, "utf-16-le": codecs.BOM_UTF16_LE, "utf-16-be": codecs.BOM_UTF16_BE}
# First bytes of everyday letters: Hangul, kana and the first level of each character set.
EVERYDAY = {"euc-kr": range(0xB0, 0xC9), "gb18030": range(0xB0, 0xD8), "euc-jp": {0xA4, 0xA5, *range(0xB0, 0xD0)},
            "big5": range(0xA4, 0xC7), "shift_jis": {0x82, 0x83, *range(0x88, 0x98)}}
SAMPLE = 64 * 1024
MAX_PLACES = 100


@dataclass
class Text:
    content: str
    encoding: str
    source: str
    bom: bool = False
    lossless: bool = True


def attempt(data, encoding):
    """The text, or None if these bytes are not text in this encoding."""
    try:
        content = data.decode(CODECS[encoding])
    except UnicodeDecodeError:
        return None
    return None if "\0" in content else content


def decode(data, chosen=None):
    """Text, or None for a binary file. An encoding the Owner chose must fit."""
    if chosen:
        bom = BOMS.get(chosen, b"")
        marked = bool(bom) and data.startswith(bom)
        content = attempt(data[len(bom):] if marked else data, chosen)
        if content is None:
            raise Problem(422, "encoding_mismatch", f"This file cannot be read as {chosen}.")
        text = Text(content, chosen, "chosen", marked)
    else:
        text = detect(data)
    if text:
        text.lossless = same_bytes(text, data)
    return text


def detect(data):
    if data.startswith(codecs.BOM_UTF32_LE):  # begins like the UTF-16 one
        return None
    for encoding, bom in BOMS.items():
        if data.startswith(bom) and (content := attempt(data[len(bom):], encoding)) is not None:
            return Text(content, encoding, "bom", True)
    if (content := attempt(data, "utf-8")) is not None:
        return Text(content, "utf-8", "detected")
    return detect_utf16(data) if b"\0" in data else guess(data)


def detect_utf16(data):
    """Latin letters, spaces and line ends put a NUL on one side of most pairs."""
    even, odd = data[::2].count(0), data[1::2].count(0)
    for encoding, high, low in (("utf-16-le", odd, even), ("utf-16-be", even, odd)):
        if high * 4 > len(data) and low * 10 <= high:
            content = attempt(data, encoding)
            if content is not None and readable(content):
                return Text(content, encoding, "detected")
    return None


def readable(content):
    return all(char in "\t\n\f\r" or unicodedata.category(char) not in ("Cc", "Cn", "Co")
               for char in set(content))


def everyday(sample):
    """The Asian code page in which the text reads like everyday language, or None. A short
    comment fits several of these pages, but in a wrong one many characters are rare."""
    found, best = None, 0.7
    for name, rows in EVERYDAY.items():  # a tie goes to the first
        content = attempt(sample, name)
        if content is None:
            continue
        common, rare = set(), 0
        for char in {char for char in content if char > "\x7f"}:
            code = char.encode(CODECS[name])
            if len(code) == 2 and code[0] in rows and (code[1] > 0xA0 or name in ("big5", "shift_jis")):
                common.add(char)
            elif len(code) > 2 or len(code) == 2 and code[0] not in (0x81, 0x8E, 0xA1, 0xA2, 0xA3):
                rare += 1  # the others are punctuation
        # Accented letters can look like single Asian characters, but not like words.
        word = any(a != b and a in common and b in common for a, b in pairwise(content))
        if word and len(common) / (len(common) + rare) > best:
            found, best = name, len(common) / (len(common) + rare)
    return found


def guess(data):
    # Code pages differ only in lines that are not plain ASCII.
    lines, size = [], 0
    for line in data.splitlines():
        if not line.isascii():
            lines.append(line)
            size += len(line)
            if size >= SAMPLE:
                break
    sample = b"\n".join(lines)
    matches = [match for match in from_bytes(sample, cp_isolation=list(NAMES)) if match.encoding in NAMES]
    # Related pages often fit equally well. Then take the one that is usual on this computer.
    equal = [str(match) for match in matches
             if (match.chaos, match.coherence) == (matches[0].chaos, matches[0].coherence)]
    usual = [name for name in (machine_page(), "windows-1252") if name]
    likely = [everyday(sample), *(name for name in usual if attempt(sample, name) in equal),
              *(NAMES[match.encoding] for match in matches)]
    for encoding in dict.fromkeys([*filter(None, likely), *usual, *LEGACY]):
        content = attempt(data, encoding)
        if content is not None:
            # When a usual page gives the same text, name that one.
            encoding = next((name for name in usual if attempt(data, name) == content), encoding)
            return Text(content, encoding, "guessed")
    return None


def machine_page():
    page = locale.getencoding().lower()
    return "gb18030" if page == "cp936" else NAMES.get(page)


@lru_cache
def second_places(codec):
    """Characters that stand twice in the table: Windows and browsers write the
    second place, Python the first. Names in Japanese comments need this."""
    if codec == "cp950":
        return {"\u2550": b"\xf9\xf9", "\u255e": b"\xf9\xe9", "\u2561": b"\xf9\xeb", "\u256a": b"\xf9\xea"}
    found = {}
    if codec == "cp932":
        for pair in map(bytes, product(b"\xfa\xfb\xfc", range(0x40, 0xFD))):
            char = pair.decode(codec, "ignore")
            if char and char.encode(codec)[0] in b"\xed\xee":
                found[char] = pair
    return found


def to_bytes(content, codec):
    second = second_places(codec)
    if not second:
        return content.encode(codec)
    return b"".join(second.get(part) or part.encode(codec)
                    for part in re.split(f"([{''.join(second)}])", content))


def same_bytes(text, data):
    try:
        return (BOMS[text.encoding] if text.bom else b"") + to_bytes(text.content, CODECS[text.encoding]) == data
    except UnicodeEncodeError:
        return False


def encode(content, encoding, current):
    """Bytes for the new text. The byte order mark of the current file stays."""
    codec = CODECS[encoding]
    try:
        data = to_bytes(content, codec)
        # euc-jp writes some characters as others without an error.
        fits = "\0" not in content and data.decode(codec) == content
    except UnicodeError:
        fits = False
    if not fits:
        raise Problem(422, "unencodable_text", f"{encoding} cannot hold every character of this text. Nothing was saved.",
                      places(content, encoding))
    bom = BOMS.get(encoding, b"")
    return bom + data if bom and current.startswith(bom) else data


def holds(codec, char):
    try:
        return char != "\0" and char.encode(codec).decode(codec) == char
    except UnicodeError:
        return False


def places(content, encoding):
    """Where the characters are, as an editor counts: UTF-16 columns from 1."""
    codec = CODECS[encoding]
    bad = "".join(re.escape(char) for char in set(content) if not holds(codec, char))
    found, line, column, seen = [], 1, 1, 0
    for match in re.finditer(f"\r\n|[\r\n{bad}]", content):
        char = match[0]
        if char in ("\r\n", "\r", "\n"):
            line, column, seen = line + 1, 1, match.end()
            continue
        column += len(content[seen:match.start()].encode("utf-16-le", "surrogatepass")) // 2
        seen = match.start()
        shown = f"{char} (U+{ord(char):04X})" if char.isprintable() else f"U+{ord(char):04X}"
        reason = f"does not exist in {encoding}." if char != "\0" else "cannot be part of a text file."
        found.append(dict(location=f"{line}:{column}", code="unencodable_text", message=f"{shown} {reason}"))
        if len(found) == MAX_PLACES:
            break
    return found


def line_endings(content):
    crlf = content.count("\r\n")
    counts = dict(crlf=crlf, lf=content.count("\n") - crlf, cr=content.count("\r") - crlf)
    used = [name for name, count in counts.items() if count]
    return "none" if not used else used[0] if len(used) == 1 else "mixed"
