"""Floating Windows status pill hosted by the existing pywebview UI thread."""
from __future__ import annotations


def install(main):
    import ctypes
    from System.Drawing import Color, Pen, Point, Rectangle, Region, Size, SolidBrush, SystemIcons
    from System.Drawing.Drawing2D import GraphicsPath, SmoothingMode
    from System.Windows import Forms

    normal = Forms.FormWindowState.Normal
    minimized = Forms.FormWindowState.Minimized
    previous = main.WindowState
    icon = Forms.Form()
    icon.Text = "Restore Zeno"
    icon.AccessibleName = icon.Text
    icon.FormBorderStyle = getattr(Forms.FormBorderStyle, "None")
    icon.ShowInTaskbar = False
    icon.TopMost = True
    icon.StartPosition = Forms.FormStartPosition.Manual
    icon.Cursor = Forms.Cursors.Hand
    icon.BackColor = Color.FromArgb(4, 12, 27)
    tooltip = Forms.ToolTip()
    tooltip.SetToolTip(icon, "Open Zeno · Drag to move")
    anchor = None
    moved = False
    position = None
    current = None
    states = {
        "idle": ("Ready", (110, 192, 239)), "hearing": ("Listening", (103, 232, 194)),
        "thinking": ("Thinking", (181, 162, 251)), "speaking": ("Speaking", (74, 222, 245)),
        "error": ("Check Zeno", (254, 148, 152)), "muted": ("Mic off", (161, 174, 195)),
    }

    def outline(width, height, margin=0):
        path = GraphicsPath()
        diameter = height - margin * 2
        path.AddArc(margin, margin, diameter, diameter, 90, 180)
        path.AddArc(width - height + margin, margin, diameter, diameter, 270, 180)
        path.CloseFigure()
        return path

    def paint(sender, event):
        graphics = event.Graphics
        graphics.SmoothingMode = SmoothingMode.AntiAlias
        width, height = icon.ClientSize.Width, icon.ClientSize.Height
        label, tint = states[(current or ("idle", False))[0]]
        hot = (current or ("idle", False))[1]
        color = Color.FromArgb(*tint)
        ring = outline(width, height, 2)
        border = Pen(Color.FromArgb(170 if hot else 100, color), 1.5)
        graphics.DrawPath(border, ring)
        center = height // 2
        for radius, alpha in ((height * .28, 49), (height * .21, 94), (height * .10, 242)):
            pen = Pen(Color.FromArgb(alpha, color), 1.4) if radius > height * .12 else None
            left, top, side = float(center - radius), float(center - radius), float(radius * 2)
            if pen:
                graphics.DrawEllipse(pen, left, top, side, side)
                pen.Dispose()
            else:
                brush = SolidBrush(color)
                graphics.FillEllipse(brush, left, top, side, side)
                brush.Dispose()
        flags = Forms.TextFormatFlags.VerticalCenter | Forms.TextFormatFlags.EndEllipsis
        Forms.TextRenderer.DrawText(graphics, label, icon.Font,
                                    Rectangle(height - 2, 0, width - height - 4, height), color, flags)
        border.Dispose()
        ring.Dispose()

    icon.Paint += paint

    def move(x, y, area):
        icon.Location = Point(max(area.Left, min(x, area.Right - icon.Width)),
                              max(area.Top, min(y, area.Bottom - icon.Height)))

    def down(sender, event):
        nonlocal anchor, moved
        if event.Button == Forms.MouseButtons.Left:
            anchor = (icon.PointToScreen(event.Location), icon.Location)
            moved = False
            icon.Capture = True

    def drag(sender, event):
        nonlocal moved, position
        if not anchor or not icon.Capture:
            return
        mouse = icon.PointToScreen(event.Location)
        origin, corner = anchor
        dx, dy = mouse.X - origin.X, mouse.Y - origin.Y
        if moved or max(abs(dx), abs(dy)) >= 4:
            moved = True
            move(corner.X + dx, corner.Y + dy, Forms.Screen.FromPoint(mouse).WorkingArea)
            position = icon.Location

    def up(sender, event):
        nonlocal anchor
        if anchor and event.Button == Forms.MouseButtons.Left:
            anchor = None
            icon.Capture = False
            if not moved:
                main.WindowState = previous if previous != minimized else normal
                main.Activate()

    timer = Forms.Timer()
    timer.Interval = 180

    def animate(sender, event):
        from .ears import _manual_mic, _speech_state, _stream_state, is_thinking, mic_enabled
        from .turn_lifecycle import desktop_phase
        import time

        nonlocal current
        phase = _speech_state["phase"]
        if phase != "speaking":
            turn = desktop_phase()
            if turn == "failed" or _speech_state.get("error") or _stream_state.get("error"):
                phase = "error"
            elif turn in ("queued", "thinking", "tool_running") or is_thinking():
                phase = "thinking"
            elif not mic_enabled():
                phase = "muted"
            elif _manual_mic.locked() or time.time() < float(_stream_state.get("awake_until") or 0):
                phase = "hearing"
            else:
                phase = "idle"
        hover = icon.ClientRectangle.Contains(icon.PointToClient(Forms.Cursor.Position))
        if current != (phase, hover):
            current = (phase, hover)
            label = states[phase][0]
            icon.AccessibleName = "Zeno · " + label
            tooltip.SetToolTip(icon, label + " · Click to open Zeno · Drag to move")
            icon.Invalidate()

    timer.Tick += animate

    def resize(sender, event):
        nonlocal previous, anchor
        if main.WindowState != minimized:
            previous = main.WindowState
            anchor = None
            timer.Stop()
            icon.Hide()
            return
        if icon.Visible:
            return
        area = Forms.Screen.FromControl(main).WorkingArea
        scale = getattr(main, "DeviceDpi", 96) / 96
        width, height = round(142 * scale), round(44 * scale)
        if icon.ClientSize != Size(width, height):
            icon.ClientSize = Size(width, height)
            ring = outline(width, height)
            old = icon.Region
            icon.Region = Region(ring)
            if old is not None:
                old.Dispose()
            ring.Dispose()
        if position is None:
            move(area.Right-width-18, area.Bottom-height-18, area)
        else:
            move(position.X, position.Y, Forms.Screen.FromPoint(position).WorkingArea)
        animate(None, None)
        # Keep focus on the user's next application when minimizing.
        user = ctypes.windll.user32
        handle = ctypes.c_void_p(icon.Handle.ToInt64())
        user.SetWindowLongW(handle, -20, user.GetWindowLongW(handle, -20) | 0x08000000)
        icon.Show()
        timer.Start()

    def close(sender, event):
        timer.Dispose()
        tooltip.Dispose()
        tray.Visible = False
        tray.Dispose()
        menu.Dispose()
        icon.Dispose()

    from .voice import change_voice_settings, private_voice_enabled

    menu = Forms.ContextMenuStrip()
    tray = Forms.NotifyIcon()
    tray.Icon = main.Icon or SystemIcons.Application
    tray.Text = "Zeno"
    tray.ContextMenuStrip = menu
    tray.Visible = True
    open_item = Forms.ToolStripMenuItem("Open Zeno")
    private_item = Forms.ToolStripMenuItem("Private voice")
    menu.Items.Add(open_item)
    menu.Items.Add(private_item)

    def restore(sender, event):
        if main.WindowState == minimized:
            main.WindowState = previous if previous != minimized else normal
        main.Activate()

    open_item.Click += restore
    tray.DoubleClick += restore

    def show_voice_setting(sender, event):
        private_item.Checked = private_voice_enabled()

    def toggle_private_voice(sender, event):
        try:
            change_voice_settings(private=not private_voice_enabled())
        except OSError:
            tray.ShowBalloonTip(2000, "Zeno", "Could not save Private voice.", Forms.ToolTipIcon.Warning)

    menu.Opening += show_voice_setting
    private_item.Click += toggle_private_voice
    icon.ContextMenuStrip = menu

    icon.MouseDown += down
    icon.MouseMove += drag
    icon.MouseUp += up
    main.Resize += resize
    main.FormClosed += close
    return icon
