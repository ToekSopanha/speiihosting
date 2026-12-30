"""Draw the SpeiiHosting logo, a pixel-art mustard green, and write every icon file.

Edit the drawings below, then run `python desktop/icons.py`. Only the left half is
drawn; the right half is its mirror image, one shade darker. It needs no packages.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ICONS = HERE / "src-tauri" / "icons"
PUBLIC = HERE / "ui" / "public"

# k outline; d, m, l, h leaf from dark to bright; s, p, w stem from dark to bright.
COLORS = {
    "k": "17361f",
    "d": "2a6b2e",
    "m": "43953a",
    "l": "76c043",
    "h": "b4e05a",
    "s": "8fb65a",
    "p": "cfe59a",
    "w": "f3fad2",
}
DARKER = {"h": "l", "l": "m", "m": "d", "w": "p"}

LARGE = """
................
.............kkk
...........kkhhl
..........khhlmp
.........khllmmp
..........klmhmp
.........khllmmp
..kk....khllmmhp
.khhkkk..klmhmmp
.klllhhkkhllmmmp
khlpllhhkllmmkkk
klllpmllkklkkhhl
.klmmpmllkkhhllp
khlmmpmmkkhlllmp
kllhmmpmlkklmhmp
.klmmmpmkkhllmmp
khllhmmpkhllmmhp
kllmmmmppklmhmmp
.klmhmmpkhllmmmp
.khllmmmkkllmhwp
..klmmhmpklmmmwp
..khllmmkhllmwwp
...klkllpkklmwwp
....k.kkwpkkkwwp
........kwpkwwwp
........kwpkwwwp
.........kwkwwwp
.........kkwwwpp
..........kwwwpp
..........kwwppp
...........kppss
............kkkk
"""

# The Windows taskbar shows 24 pixels.
MEDIUM = """
.........kkk
.......kkhhl
......khhlmp
.......klmmp
......khllmp
.kk...khlhmp
khhkkkkklmmp
klllhhkhllmp
kllpllhklkkk
.klmplmkkkhl
khlmpmmkkhlp
kllmmpmkhllp
.klhmpmkklmp
khlmmppkhlmp
klllmmpkhlhp
.klmmmpkklmw
..klmlpkhlww
..kkkkppklww
.....kwpkkww
......kwkwww
......kkwwwp
.......kwwwp
.......kwpps
........kkkk
"""

# Fewer leaves and a plainer stem, for browser tabs and title bars.
SMALL = """
......kk
.....khl
....khlp
kkk.klmp
khhkhlmp
klphklmp
khlpklmp
kllmpkmp
.khlpkwp
.klmmpkw
..kkkpkw
....kwkw
....kwww
.....kww
.....kwp
......kk
"""


def drawing(half: str) -> list[str]:
    rows = []
    for left in half.split():
        right = left[::-1]
        shaded = "".join(
            "s" if color == "w" and right[i + 1 : i + 2] == "k" else DARKER.get(color, color)
            for i, color in enumerate(right)
        )
        rows.append(left + shaded)
    if any(len(row) != len(rows) for row in rows):
        raise SystemExit("Every row must be half as wide as the drawing is tall.")
    return rows


def pixels(rows: list[str], size: int) -> list[bytes]:
    """RGBA rows at an exact multiple of the drawing, centered when it does not divide."""
    scale = size // len(rows)
    margin = (size - scale * len(rows)) // 2
    empty = bytes(4 * size)
    side = bytes(4 * margin)
    lines = [empty] * margin
    for row in rows:
        line = side
        for color in row:
            rgba = bytes.fromhex(COLORS[color] + "ff") if color in COLORS else bytes(4)
            line += rgba * scale
        lines += [line.ljust(4 * size, b"\0")] * scale
    return lines + [empty] * (size - len(lines))


def png(rows: list[str], size: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    body = zlib.compress(b"".join(b"\0" + line for line in pixels(rows, size)), 9)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", body) + chunk(b"IEND", b"")
    )


def bitmap(rows: list[str], size: int) -> bytes:
    """An icon bitmap: BGRA from the bottom up, then the 1-bit mask old programs read."""
    lines = pixels(rows, size)[::-1]
    color = b"".join(
        bytes((line[i + 2], line[i + 1], line[i], line[i + 3]))
        for line in lines
        for i in range(0, 4 * size, 4)
    )
    mask = b""
    for line in lines:
        bits = "".join("0" if line[4 * x + 3] else "1" for x in range(size))
        bits = bits.ljust((size + 31) // 32 * 32, "0")
        mask += int(bits, 2).to_bytes(len(bits) // 8, "big")
    header = struct.pack(
        "<IiiHHIIiiII", 40, size, 2 * size, 1, 32, 0, len(color + mask), 0, 0, 0, 0
    )
    return header + color + mask


def ico(images: list[tuple[int, bytes]]) -> bytes:
    offset = 6 + 16 * len(images)
    table = struct.pack("<HHH", 0, 1, len(images))
    for size, data in images:
        side = size % 256  # 256 is written as 0
        table += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return table + b"".join(data for _, data in images)


def icns(images: list[tuple[bytes, bytes]]) -> bytes:
    body = b"".join(kind + struct.pack(">I", len(data) + 8) + data for kind, data in images)
    return b"icns" + struct.pack(">I", len(body) + 8) + body


def svg(rows: list[str]) -> str:
    size = len(rows)
    shapes = []
    for color, value in COLORS.items():
        path = ""
        for y, row in enumerate(rows):
            x = 0
            while x < size:
                end = x
                while end < size and row[end] == color:
                    end += 1
                if end > x:
                    path += f"M{x} {y}h{end - x}v1h-{end - x}z"
                x = max(end, x + 1)
        shapes.append(f'<path fill="#{value}" d="{path}"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        f'shape-rendering="crispEdges">\n' + "\n".join(shapes) + "\n</svg>\n"
    )


def main() -> None:
    large, medium, small = drawing(LARGE), drawing(MEDIUM), drawing(SMALL)
    for name, size in {
        "32x32.png": 32,
        "64x64.png": 64,
        "128x128.png": 128,
        "128x128@2x.png": 256,
        "icon.png": 512,
    }.items():
        (ICONS / name).write_bytes(png(large, size))
    # The window's own icon. Windows halves it for a 24 pixel taskbar.
    (ICONS / "48x48.png").write_bytes(png(medium, 48))
    # Each size uses the drawing that fits it, so no pixel is ever blurred.
    windows = [(16, small), (20, small), (24, medium), (32, large), (40, large), (48, medium)]
    windows += [(64, large), (96, medium), (128, large)]
    images = [(size, bitmap(rows, size)) for size, rows in windows]
    (ICONS / "icon.ico").write_bytes(ico([*images, (256, png(large, 256))]))
    mac = [(b"icp4", small, 16), (b"icp5", large, 32), (b"icp6", large, 64), (b"ic07", large, 128)]
    mac += [(b"ic08", large, 256), (b"ic09", large, 512), (b"ic10", large, 1024)]
    (ICONS / "icon.icns").write_bytes(icns([(kind, png(rows, size)) for kind, rows, size in mac]))
    for path in (
        ICONS / "icon.svg",
        PUBLIC / "icon.svg",
        HERE / "src-tauri" / "splash" / "icon.svg",
    ):
        path.write_text(svg(large), encoding="utf-8")
    (PUBLIC / "favicon.svg").write_text(svg(small), encoding="utf-8")


if __name__ == "__main__":
    main()
