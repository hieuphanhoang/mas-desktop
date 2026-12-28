"""Every encoding of the contract, from bytes to text and back."""
import codecs
import ctypes
import locale
import os

import pytest

from mas_backend import textcodec
from mas_backend.common import Problem
from mas_backend.generated import TextEncoding
from mas_backend.textcodec import decode, encode, line_endings

TEXTS = {
    "utf-8": "Größe, 设置, 😀", "utf-16-le": "Größe, 设置, 😀", "utf-16-be": "Größe, 设置, 😀",
    "windows-1250": "Příliš žluťoučký kůň úpěl", "windows-1251": "Инициализация контроллера",
    "windows-1252": "Größe außerhalb der Schleife, déjà vu, 5 €", "windows-1253": "Αρχικοποίηση του ελεγκτή",
    "windows-1254": "Değişkenin değerini güncelle, işlem", "windows-1255": "אתחול הבקר והגדרת הטיימר",
    "windows-1256": "تهيئة وحدة التحكم وضبط المؤقت", "windows-1257": "Kintamojo reikšmė nurodo ilgį, žemėlapis",
    "windows-1258": "Hàm tra\u0309 vê\u0300 đô\u0323 dài",    # this page writes tone marks as separate characters
    "windows-874": "เริ่มต้นตัวควบคุมและตั้งเวลา",
    "shift_jis": "コントローラの初期化とタイマの設定", "euc-jp": "コントローラの初期化とタイマの設定",
    "gb18030": "初始化控制器并设置定时器", "big5": "初始化控制器並設定計時器", "euc-kr": "컨트롤러 초기화 및 타이머 설정",
}


def refused(code, action, *args):
    with pytest.raises(Problem) as error:
        action(*args)
    assert (error.value.status, error.value.code) == (422, code)
    return error.value.details


def test_every_contract_encoding_comes_back_byte_for_byte():
    assert set(TEXTS) == {e.value for e in TextEncoding} == set(textcodec.CODECS)
    for encoding, words in TEXTS.items():
        text = f"/* {words} */\r\nint a;\n// {words}\r\tend"
        data = text.encode(textcodec.CODECS[encoding])
        found = decode(data, encoding)
        assert (found.content, found.encoding, found.source, found.bom, found.lossless) == (text, encoding, "chosen", False, True)
        assert encode(found.content, encoding, data) == data
        assert encode(text + words, encoding, data) == data + words.encode(textcodec.CODECS[encoding])


@pytest.mark.parametrize("encoding, bom", textcodec.BOMS.items())
def test_byte_order_mark_is_certain_and_stays(encoding, bom):
    data = bom + "Größe\r\n".encode(encoding)
    for found, source in ((decode(data), "bom"), (decode(data, encoding), "chosen")):
        assert (found.content, found.encoding, found.source, found.bom, found.lossless) == ("Größe\r\n", encoding, source, True, True)
    assert encode("neu\n", encoding, data) == bom + "neu\n".encode(encoding)
    assert encode("neu\n", encoding, b"none") == "neu\n".encode(encoding)
    empty = decode(bom)
    assert (empty.content, empty.encoding, empty.bom) == ("", encoding, True)


def test_another_choice_shows_the_mark_as_text_and_keeps_its_bytes():
    data = codecs.BOM_UTF8 + "é\n".encode()
    found = decode(data, "windows-1252")
    assert found.content == "ï»¿Ã©\n" and not found.bom
    assert encode(found.content, "windows-1252", data) == data


def test_plain_text_needs_no_choice():
    for data in (b"", b"int main(void);\n", "Größe 😀\r\n".encode()):
        found = decode(data)
        assert (found.content, found.encoding, found.source, found.bom, found.lossless) == (data.decode(), "utf-8", "detected", False, True)


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be"])
def test_utf16_without_mark_needs_convincing_evidence(encoding):
    for text in ("int main(void)\r\n{\r\n\treturn 0;\r\n}\r\n", "// 设置定时器 a b c\r\nint x;\r\n", "ab"):
        found = decode(text.encode(encoding))
        assert (found.content, found.encoding, found.source, found.lossless) == (text, encoding, "detected", True)
    order = "little" if encoding == "utf-16-le" else "big"
    samples = b"".join(value.to_bytes(2, order) for value in range(1, 200))
    assert decode(samples) is None                                  # numbers, not letters
    assert decode("abcdef".encode(encoding) + b"\n") is None        # half a pair
    assert decode(("ab" * 9 + "\ud800").encode(encoding, "surrogatepass")) is None
    assert decode(("ab" * 9 + "\uffff").encode(encoding)) is None


@pytest.mark.parametrize("data", [
    b"\x7fELF\x02\x01\x01\0\0\0\0\0\0\0\0\0\x03\0>\0", b"text\0text\n", b"abc\0def\0", b"\0", codecs.BOM_UTF8 + b"a\0b",
    "wide".encode("utf-32"), "wide".encode("utf-32-be"), codecs.BOM_UTF32_BE + "wide".encode("utf-32-be"),
    "wide".encode("utf-32-le"), b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"])
def test_binary_and_utf32_are_not_text(data):
    assert decode(data) is None
    if data != b"\0":
        refused("encoding_mismatch", decode, data, "windows-1252")


@pytest.mark.parametrize("encoding", sorted(textcodec.LEGACY))
def test_a_code_page_is_only_ever_guessed(encoding):
    data = f"// {TEXTS[encoding]}\nint a;\n".encode(textcodec.LEGACY[encoding])
    found = decode(data)
    assert found.source == "guessed" and found.encoding in textcodec.LEGACY and not found.bom
    assert found.content.encode(textcodec.LEGACY[found.encoding]) == data


@pytest.mark.parametrize("encoding", ["windows-1251", "windows-1253", "shift_jis", "gb18030", "euc-kr"])
def test_the_guess_reads_a_normal_comment(encoding):
    text = "int first;\n" * 50 + f"/* {TEXTS[encoding]} */\n"
    found = decode(text.encode(textcodec.LEGACY[encoding]))
    assert (found.content, found.encoding) == (text, encoding)


@pytest.mark.parametrize("page", ["cp1252", "cp932", "cp949"])
@pytest.mark.parametrize("encoding, comments", [
    ("euc-kr", ["온도 센서를 초기화한다", "직렬 포트 속도 설정", "플래시 메모리 지우기", "주기 10ms 태스크"]),
    ("gb18030", ["初始化串口", "温度传感器读数", "跳转到应用程序", "注意：不要修改此处"]),
    ("shift_jis", ["割り込み処理関数", "フラッシュメモリの消去", "周期10msタスク", "設定値"]),
    ("euc-jp", ["割り込み処理関数", "フラッシュメモリの消去", "電源電圧の監視"]),
    ("big5", ["初始化序列埠", "溫度感測器讀數", "傳回錯誤代碼"]),
    ("windows-1251", ["Обработчик прерывания", "Переполнение буфера"]),
    ("windows-1252", ["Größe des Puffers", "Température en °C", "Señal de interrupción"])])
def test_one_short_comment_is_enough_on_any_computer(monkeypatch, page, encoding, comments):
    monkeypatch.setattr(locale, "getencoding", lambda: page)
    for comment in comments:
        text = f"/* {comment} */\n#include <stdint.h>\n\nint init(void);\n"
        assert decode(text.encode(textcodec.LEGACY[encoding])).content == text


def test_the_machine_page_wins_among_pages_that_give_the_same_text(monkeypatch):
    data = "// Größe\n".encode("cp1252")
    for page, expected in (("cp1252", "windows-1252"), ("cp1250", "windows-1250"), ("UTF-8", "windows-1252")):
        monkeypatch.setattr(locale, "getencoding", lambda: page)
        found = decode(data)
        assert (found.content, found.encoding) == ("// Größe\n", expected)
    monkeypatch.setattr(textcodec, "from_bytes", lambda *_, **__: [])   # no opinion
    for page, expected in (("cp1251", "windows-1251"), ("cp936", "gb18030"), ("ascii", "windows-1252")):
        monkeypatch.setattr(locale, "getencoding", lambda: page)
        assert decode("// Größe Größe\n".encode("cp1252")).encoding == expected


def test_a_guess_must_fit_the_whole_file(monkeypatch):
    # The sample is Japanese, a later line is not. 0x81 is no character in 1252.
    monkeypatch.setattr(textcodec, "SAMPLE", 1)
    monkeypatch.setattr(locale, "getencoding", lambda: "cp1252")
    data = f"// {TEXTS['shift_jis']}\n".encode("cp932") + b"\x81\n"
    found = decode(data)
    assert found.source == "guessed" and found.content.encode(textcodec.LEGACY[found.encoding]) == data


def test_a_choice_that_cannot_read_the_file_is_refused():
    for data, encoding in ((b"\xff\xfe\xfd", "utf-8"), (b"abc", "utf-16-le"), (b"\x81", "windows-1252"), (b"\x81", "shift_jis")):
        refused("encoding_mismatch", decode, data, encoding)


def test_characters_with_two_places_are_written_as_windows_does():
    for encoding, usual, other in (("shift_jis", b"// \xfb\xfc\x8b\xb4 \x81\xe0\n", b"// \xee\xe0\x8b\xb4 \x87\x90\n"),
                                   ("big5", b"/* \xf9\xf9 \xa4\x51 */", b"/* \xa2\xa4 \xa2\xcc */")):
        found, twin = decode(usual, encoding), decode(other, encoding)
        assert found.content == twin.content and found.lossless and not twin.lossless
        assert encode(twin.content, encoding, other) == usual
    assert decode(usual, "big5").content == "/* ═ 十 */"


@pytest.mark.skipif(os.name != "nt", reason="compares with the converter of Windows")
@pytest.mark.parametrize("encoding, page", [("shift_jis", 932), ("big5", 950), ("euc-kr", 949)])
def test_every_character_is_written_as_windows_does(encoding, page):
    def windows(char):
        data = ctypes.create_string_buffer(8)
        size = ctypes.windll.kernel32.WideCharToMultiByte(page, 0x400, char, 1, data, 8, None, None)
        return data.raw[:size]
    codec = textcodec.CODECS[encoding]
    chars = [chr(code) for code in range(1, 0xD800) if textcodec.holds(codec, chr(code))]
    assert len(chars) > 7000
    assert [c for c in chars if textcodec.to_bytes(c, codec) != windows(c) != b"?"] == []


def test_characters_that_do_not_fit_are_named_with_their_place():
    text = "ok é\r\n😀 → x’\rand ’\nlast \u200b\t\x07"
    assert refused("unencodable_text", encode, text, "windows-1251", b"") == [
        dict(location="1:4", code="unencodable_text", message="é (U+00E9) does not exist in windows-1251."),
        dict(location="2:1", code="unencodable_text", message="😀 (U+1F600) does not exist in windows-1251."),
        dict(location="2:4", code="unencodable_text", message="→ (U+2192) does not exist in windows-1251."),
        dict(location="4:6", code="unencodable_text", message="U+200B does not exist in windows-1251.")]
    assert encode("’ \x07", "windows-1251", b"") == b"\x92 \x07"


def test_silent_replacements_surrogates_and_nul_are_refused():
    assert "¥".encode("euc_jp") == b"\\"    # Python does not complain
    assert refused("unencodable_text", encode, "a¥", "euc-jp", b"")[0]["location"] == "1:2"
    for encoding in ("utf-8", "utf-16-le", "gb18030"):
        item, = refused("unencodable_text", encode, "a\ud800b", encoding, b"")
        assert (item["location"], item["message"]) == ("1:2", f"U+D800 does not exist in {encoding}.")
        item, = refused("unencodable_text", encode, "\n\0", encoding, b"")
        assert (item["location"], item["message"]) == ("2:1", "U+0000 cannot be part of a text file.")


def test_the_list_of_places_is_bounded():
    assert len(refused("unencodable_text", encode, "→^]-\\[&&~~||" * 300, "windows-1252", b"")) == 100


def test_line_endings():
    for text, expected in (("", "none"), ("a", "none"), ("a\n", "lf"), ("a\r\nb\r\n", "crlf"), ("a\rb\r", "cr"),
                           ("a\r\nb\n", "mixed"), ("a\r\r\n", "mixed"), ("a\n\r", "mixed")):
        assert line_endings(text) == expected
