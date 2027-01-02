"""Bounded, read-only storage map. Opaque category selection, never follow links."""
import os
from pathlib import Path
import stat
import time

ROOTS = ("Downloads", "Desktop", "Documents", "Pictures", "Videos", "Music")


def scan(area="Downloads", *, limit=24000, seconds=4):
    if area not in ROOTS:
        raise ValueError("Choose a personal folder from the list.")
    root = Path.home() / area
    if not root.is_dir() or root.is_symlink() or getattr(root, "is_junction", lambda: False)():
        raise ValueError("That folder is unavailable or redirected. Try another.")
    deadline = time.monotonic() + seconds
    dirs = [(root, None)]
    totals = {}
    count = checked = skipped = 0
    partial = False
    while dirs and not partial:
        directory, category = dirs.pop()
        try:
            with os.scandir(directory) as entries:
                for item in entries:
                    checked += 1
                    if checked > limit or time.monotonic() > deadline:
                        partial = True
                        break
                    try:
                        info = item.stat(follow_symlinks=False)
                        if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0)
                                & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                            skipped += 1
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            dirs.append((item.path, category or item.name))
                        elif stat.S_ISREG(info.st_mode):
                            label = category or "Files in this folder"
                            totals[label] = totals.get(label, 0) + info.st_size
                            count += 1
                    except OSError:
                        skipped += 1
        except OSError:
            skipped += 1
    rows = sorted(totals.items(), key=lambda p: -p[1])
    visible = rows[:20]
    if len(rows) > 20:
        visible.append(("Other folders", sum(size for _, size in rows[20:])))
    return dict(area=area, count=count, skipped=skipped, partial=partial or bool(skipped),
                total=sum(totals.values()), rows=[dict(name=name, size=size) for name,size in visible])
