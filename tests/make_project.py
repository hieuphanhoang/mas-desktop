"""A made-up C project for the running-app tests, with a file for each encoding and line ending.

    python make_project.py <folder>      prints {"files": {path: [encoding, "crlf" | "lf"]}}
"""
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(sys.argv[1])

MAIN = """\
/* main.c - blink a lamp and report over the serial port */
#include <stdint.h>
#include "uart.h"

#define BLINK_MS 500u

static volatile uint32_t ticks;

void SysTick_Handler(void)
{
    ticks++;
}

int main(void)
{
    uint32_t last = 0;

    uart_init(115200);
    uart_print("ready\\n");
    for (;;) {
        if (ticks - last >= BLINK_MS) {
            last = ticks;
            uart_print("blink\\n");
        }
    }
}
"""
UART_H = """\
#ifndef UART_H
#define UART_H
#include <stdint.h>

void uart_init(uint32_t baud);
void uart_print(const char *text);

#endif
"""
UART_C = """\
#include "uart.h"

/* Température en °C – ligne série, tiếng Việt: đèn báo */
void uart_init(uint32_t baud) { (void)baud; }
void uart_print(const char *text) { while (*text) { text++; } }
"""


def comment(text):
    return f"/* {text} */\nint value_of(int x)\n{{\n    return x + 1; /* {text} */\n}}\n"


# path: (text, codec, line ending, byte order mark)
TEXTS = {
    "src/main.c": (MAIN, "ascii", "crlf", b""),
    "src/uart.c": (UART_C, "utf-8", "lf", b""),
    "include/uart.h": (UART_H, "ascii", "lf", b""),
    "legacy/bom.c": (comment("Größe über alles"), "utf-8", "crlf", b"\xef\xbb\xbf"),
    "legacy/utf16.c": (comment("Größe, 温度, температура"), "utf-16-le", "crlf", b"\xff\xfe"),
    "legacy/chinese.c": (comment("初始化串口，设置波特率并打开接收中断。温度传感器的读数每秒更新一次。"), "gb18030", "crlf", b""),
    "legacy/japanese.c": (comment("温度センサーの表示を初期化します。ソフトウェア割り込みの予約を能力に応じて行う。"), "cp932", "lf", b""),
    "legacy/korean.c": (comment("온도 센서를 초기화하고 직렬 포트로 값을 보냅니다. 속도를 설정합니다."), "cp949", "crlf", b""),
    "legacy/western.c": (comment("Größe des Puffers in µs, Schlüssel für die Übertragung"), "cp1252", "lf", b""),
    "docs/README.md": ("""\
# Lamp board

| Pin | Use |
|---|---|
| PA5 | lamp |

- [x] blink
- [ ] sleep

```c
int main(void);
```

![board](img/board.png)
![far away](https://example.com/tracker.png)

See [main.c](../src/main.c) and [the maker](https://example.com/board).

<script>window.hacked = true</script>
<img src="x" onerror="window.hacked = true">
""", "utf-8", "lf", b""),
    "build/main.map": ("made by the linker\n", "ascii", "lf", b""),
    "node_modules/pkg/index.js": ("module.exports = 1;\n", "ascii", "lf", b""),
    ".git/config": ("[core]\n\tbare = false\n", "ascii", "lf", b""),
}


def png(width, height):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\0" + b"\x20\x60\xc0" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


files = {}
for name, (text, codec, ending, bom) in TEXTS.items():
    data = bom + text.replace("\n", "\r\n" if ending == "crlf" else "\n").encode(codec)
    files[name] = data
files["legacy/mixed.c"] = b"int a;\r\nint b;\nint c;\r\n"
files["docs/img/board.png"] = png(40, 24)
files["firmware.bin"] = bytes(range(256)) * 16
line = b"static const unsigned char table_%06d[] = { 0x00, 0x01, 0x02, 0x03 };\n"
files["src/large.c"] = b"".join(line % n for n in range(4 * 1024 * 1024 // (len(line) + 2)))
files["src/too_large.c"] = b"".join(line % n for n in range(6 * 1024 * 1024 // (len(line) + 2)))
for name, data in files.items():
    target = ROOT / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
print(json.dumps(dict(files={name: [codec, ending] for name, (_, codec, ending, _) in TEXTS.items()})))
