"""Local Windows WinForms smoke test, without opening the assistant."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import clr
clr.AddReference("System.Windows.Forms")
clr.AddReference("System.Drawing")
from System.Windows import Forms
from System.Drawing import Bitmap, Point
from zeno.mini_orb import install
from unittest.mock import patch

with patch("zeno.ears.mic_enabled",return_value=False):
    main = Forms.Form()
    icon = install(main)
    original = Forms.Cursor.Position
    def pump(count):
        import time
        for _ in range(count):
            Forms.Application.DoEvents()
            time.sleep(.025)
    try:
        main.Opacity = 0.
        main.ShowInTaskbar = False
        main.Show()
        main.WindowState = Forms.FormWindowState.Minimized
        pump(5)
        assert icon.Visible
        icon.Opacity = 0.
        Forms.Cursor.Position = Point(icon.Left+icon.Width//2,icon.Top+icon.Height//2)
        pump(24)
        print("Expanded",icon.Width,icon.Height,flush=True)
        assert icon.Width > 2*icon.Height
        bitmap = Bitmap(icon.Width,icon.Height)
        icon.DrawToBitmap(bitmap,icon.ClientRectangle)
        bitmap.Dispose()
        Forms.Cursor.Position = Point(icon.Left-10,icon.Top-10)
        pump(24)
        assert icon.Width == icon.Height
        main.WindowState = Forms.FormWindowState.Normal
        pump(4)
        assert not icon.Visible
        print("PASS native hover, paint, collapse and restore")
    finally:
        Forms.Cursor.Position = original
        main.Close()
