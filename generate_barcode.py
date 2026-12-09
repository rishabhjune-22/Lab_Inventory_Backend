#!/usr/bin/env python3
"""Generate a printable Code 39 barcode for one lab inventory bag."""

import argparse
from pathlib import Path
import re


# Code 39 patterns alternate bars and spaces, starting with a bar.
# Each element is either narrow (n) or wide (w).
CHARACTERS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-*"
PATTERNS = (
    "nnnwwnwnn", "wnnwnnnnw", "nnwwnnnnw", "wnwwnnnnn", "nnnwwnnnw",
    "wnnwwnnnn", "nnwwwnnnn", "nnnwnnwnw", "wnnwnnwnn", "nnwwnnwnn",
    "wnnnnwnnw", "nnwnnwnnw", "wnwnnwnnn", "nnnnwwnnw", "wnnnwwnnn",
    "nnwnwwnnn", "nnnnnwwnw", "wnnnnwwnn", "nnwnnwwnn", "nnnnwwwnn",
    "wnnnnnnww", "nnwnnnnww", "wnwnnnnwn", "nnnnwnnww", "wnnnwnnwn",
    "nnwnwnnwn", "nnnnnnwww", "wnnnnnwwn", "nnwnnnwwn", "nnnnwnwwn",
    "wwnnnnnnw", "nwwnnnnnw", "wwwnnnnnn", "nwnnwnnnw", "wwnnwnnnn",
    "nwwnwnnnn", "nwnnnnwnw", "nwnnwnwnn",
)
CODE39 = dict(zip(CHARACTERS, PATTERNS, strict=True))


def barcode_svg(bag_id: str) -> str:
    quiet_zone = 12
    bar_height = 42
    bars = []
    x = quiet_zone

    # The asterisks are framing symbols and are excluded from the scanned ID.
    for character in f"*{bag_id}*":
        for index, element in enumerate(CODE39[character]):
            width = 3 if element == "w" else 1
            if index % 2 == 0:
                bars.append(f'<rect x="{x}" y="4" width="{width}" height="{bar_height}"/>')
            x += width
        x += 1

    width = x - 1 + quiet_zone
    height = 62
    rectangles = "\n    ".join(bars)
    return f'''<svg xmlns="http://www.w3.org/2000/svg"
     width="{width * 0.33:.2f}mm" height="{height * 0.33:.2f}mm"
     viewBox="0 0 {width} {height}">
  <rect width="{width}" height="{height}" fill="white"/>
  <g fill="black" shape-rendering="crispEdges">
    {rectangles}
  </g>
  <text x="{width / 2}" y="57" text-anchor="middle"
        font-family="monospace" font-size="8">{bag_id}</text>
</svg>
'''


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bag_id", nargs="?", help="Unique bag ID, e.g. BAG-0001")
    parser.add_argument("-o", "--output", type=Path, help="Output SVG path")
    args = parser.parse_args()

    bag_id = args.bag_id
    if bag_id is None:
        try:
            bag_id = input("Enter bag ID (e.g. BAG-0001): ")
        except EOFError:
            parser.error("Supply a bag ID, e.g. BAG-0001.")

    bag_id = bag_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{1,24}", bag_id):
        parser.error("Use 1 to 24 letters, digits, or hyphens for the bag ID.")
    bag_id = bag_id.upper()

    output = args.output if args.output is not None else Path(f"{bag_id}.svg")
    if output.suffix.lower() != ".svg":
        parser.error("The output filename must end in .svg.")
    try:
        with output.open("x", encoding="utf-8") as label:
            label.write(barcode_svg(bag_id))
    except FileExistsError:
        parser.exit(1, f"Label already exists: {output}\n")
    except OSError as error:
        parser.exit(1, f"Could not save label: {error}\n")
    print(f"Saved {output.resolve()}")


if __name__ == "__main__":
    main()
