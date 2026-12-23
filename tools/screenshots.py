"""Run lockwho against real locked databases and draw its real output as PNG files.

pip install pillow==12.0.0
python tools/screenshots.py            # macOS: uses the Menlo font that comes with the system

Every line in a picture is what the program printed in that run. Process IDs and times differ each run.
"""

import os
import pty
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
IMAGES = ROOT / "docs" / "images"
FONT = "/System/Library/Fonts/Menlo.ttc"
THEMES = {
    "dark": {
        "back": "#0d1117",
        "text": "#e6edf3",
        "31;1": "#ff7b72",
        "33;1": "#e3b341",
        "32": "#7ee787",
        "2": "#9198a1",
    },
    "light": {
        "back": "#ffffff",
        "text": "#1f2328",
        "31;1": "#cf222e",
        "33;1": "#7d4e00",
        "32": "#116329",
        "2": "#59636e",
    },
}


def capture(command):
    """Run one shell command in a pseudo-terminal, so it prints in color, and return its output."""
    chunks = []

    def read(fd):
        chunks.append(os.read(fd, 65536))
        return chunks[-1]

    pty.spawn(["sh", "-c", command], read)
    output = b"".join(chunks).decode().replace("\r\n", "\n").replace("^D\b\b", "").rstrip("\n")
    return [f"$ {command}", *output.split("\n")]


@contextmanager
def running(*commands):
    """Start each example and wait until it says that it has its lock."""
    started = []
    try:
        for command in commands:
            started.append(subprocess.Popen(command.split(), stdout=subprocess.PIPE, text=True))
            started[-1].stdout.readline()
        yield
    finally:
        for process in started:
            process.kill()
            process.wait()


def draw(lines, target, theme, scale=2, size=None):
    """Draw at double size. With `size`, center the text on a canvas of exactly that size."""
    colors = THEMES[theme]
    regular, bold = (ImageFont.truetype(FONT, 14 * scale, index=i) for i in (0, 1))
    advance, line_height, margin = regular.getlength("M"), 21 * scale, 20 * scale
    plain = [re.sub(r"\x1b\[[\d;]*m", "", line) for line in lines]
    width = int(max(map(len, plain)) * advance) + 2 * margin
    height = len(lines) * line_height + 2 * margin
    image = Image.new("RGB", size or (width, height), colors["back"])
    pen = ImageDraw.Draw(image)
    left, y = margin, margin
    if size:
        pen.text((60, 60), "lockwho", font=ImageFont.truetype(FONT, 84, index=1), fill=colors["text"])
        pen.text((62, 172), "Who holds my SQLite lock?", font=ImageFont.truetype(FONT, 36), fill=colors["2"])
        left, y = 62, 280
    for line in lines:
        x, color = left, colors["text"]
        for part in re.split(r"(\x1b\[[\d;]*m)", line):
            if part.startswith("\x1b"):
                color = colors.get(part[2:-1], colors["text"])
            elif part:
                pen.text((x, y), part, font=bold if line.startswith("$ ") else regular, fill=color)
                x += len(part) * advance
        assert not size or x <= size[0] - 40, line
        y += line_height
    image.save(target, optimize=True)


def main():
    for example in ("worker.py", "report.py"):
        shutil.copy(ROOT / "examples" / example, example)
    shots = {}
    insert = "sqlite3 shop.db \"INSERT INTO orders VALUES ('milk')\""

    with running("python worker.py shop.db"):
        shots["writer"] = [*capture(insert), "", *capture("lockwho shop.db")]

    for name in Path().glob("shop.db*"):
        name.unlink()  # start again without the killed worker's WAL
    subprocess.run(["python", "worker.py", "shop.db", "0", "delete"], check=True)
    with running("python report.py shop.db", "python report.py shop.db"):
        shots["readers"] = [*capture(insert), "", *capture("lockwho shop.db")]

    with running("python worker.py shop.db 3 wal"):
        shots["watch"] = capture("lockwho --watch --for 4 shop.db")

    for name, lines in shots.items():
        text = "\n".join(lines)
        assert "pid " in text and str(Path.home()) not in text and tempfile.gettempdir() not in text, text
        for theme in THEMES:
            draw(lines, IMAGES / f"{name}-{theme}.png", theme)
    draw(shots["writer"], IMAGES / "social-preview.png", "dark", scale=1.55, size=(1280, 640))


if __name__ == "__main__":
    IMAGES.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        os.chdir(directory)
        main()
