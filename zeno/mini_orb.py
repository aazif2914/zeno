"""Floating Windows status pill hosted by the existing pywebview UI thread."""
from __future__ import annotations


def install(main):
    import ctypes
    import math
    import time
    from System.Drawing import Color, Pen, Point, Rectangle, Region, Size, SolidBrush, SystemIcons
    from System.Drawing.Drawing2D import GraphicsPath, SmoothingMode
    from System.Windows import Forms

    normal = Forms.FormWindowState.Normal
    minimized = Forms.FormWindowState.Minimized
    previous = main.WindowState
    icon = Forms.Form()
    # Keep animation smooth without a second GUI thread.
    from System.Reflection import BindingFlags
    icon.GetType().GetProperty("DoubleBuffered", BindingFlags.Instance | BindingFlags.NonPublic).SetValue(icon, True, None)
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
    progress = 0.0
    direction = 1
    scale = 1.0
    anchor = None
    moved = False
    position = None
    current = None
    spin, speed = 0., .78
    last_tick = time.monotonic()
    states = {
        "idle": ("Ready", (110, 192, 239)), "hearing": ("Listening", (103, 232, 194)),
        "thinking": ("Thinking", (181, 162, 251)), "speaking": ("Speaking", (74, 222, 245)),
        "error": ("Check Zeno", (254, 148, 152)), "muted": ("Mic off", (161, 174, 195)),
    }

    shade = list(states["idle"][1])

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
        label, _ = states[(current or ("idle", False))[0]]
        hot = (current or ("idle", False))[1]
        color = Color.FromArgb(*(min(255, round(channel * 1.045)) for channel in shade))
        ring = outline(width, height, 2)
        border = Pen(Color.FromArgb(170 if hot else 100, color), 1.5)
        graphics.DrawPath(border, ring)
        cx = height // 2 if direction == 1 else width - height // 2
        cy = height // 2
        radius = height * (.319 + (.011 + speed * .005) * math.sin(spin * 2))
        for layer in range(9, 0, -1):
            r = radius * (layer / 8)
            brush = SolidBrush(Color.FromArgb(12 + (9-layer)*2, color))
            graphics.FillEllipse(brush, cx-r, cy-r, 2*r, 2*r)
            brush.Dispose()
        for n in range(4):
            line = Pen(Color.FromArgb(105 + n*38, color), float(scale))
            angle = spin + n*math.pi/4
            graphics.TranslateTransform(float(cx), float(cy))
            graphics.RotateTransform(float(math.degrees(angle)))
            minor = radius*(.52+.34*math.sin(angle*1.4))
            graphics.DrawEllipse(line, -radius, -minor, radius*2, minor*2)
            graphics.ResetTransform()
            line.Dispose()
        if width > height + 25*scale:
            x = height if direction == 1 else round(12*scale)
            flags = Forms.TextFormatFlags.VerticalCenter | Forms.TextFormatFlags.EndEllipsis
            Forms.TextRenderer.DrawText(graphics, label, icon.Font,
                Rectangle(x, 0, width-height-round(10*scale), height), color, flags)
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
            position = Point(icon.Left + (icon.Width-icon.Height if direction < 0 else 0), icon.Top)

    def up(sender, event):
        nonlocal anchor
        if anchor and event.Button == Forms.MouseButtons.Left:
            anchor = None
            icon.Capture = False
            if not moved:
                main.WindowState = previous if previous != minimized else normal
                main.Activate()

    timer = Forms.Timer()
    timer.Interval = 65
    next_check = 0.0

    def layout():
        height = round(48 * scale)
        width = height + round(112 * scale * progress * progress * (3 - 2 * progress))
        if icon.ClientSize != Size(width, height):
            icon.ClientSize = Size(width, height)
            ring = outline(width, height)
            old = icon.Region
            icon.Region = Region(ring)
            if old is not None:
                old.Dispose()
            ring.Dispose()
        area = Forms.Screen.FromPoint(position).WorkingArea
        move(position.X - (width-height if direction < 0 else 0), position.Y, area)


    def animate(sender, event):
        from .ears import _manual_mic, _speech_state, _stream_state, is_thinking, mic_enabled
        from .turn_lifecycle import desktop_phase
        import time

        nonlocal current, progress, next_check, direction, last_tick, speed, spin
        now = time.monotonic()
        dt = min(.075, max(0., now - last_tick))
        last_tick = now
        mode = current[0] if current else "idle"
        target = {"thinking": 1.45, "speaking": 1.72, "hearing": 1.12}.get(mode, .78)
        speed += (target - speed) * (1 - math.exp(-dt / .25))
        spin += dt * speed
        for i, channel in enumerate(states[mode][1]):
            shade[i] += (channel - shade[i]) * (1 - math.exp(-dt / .18))
        hover = icon.ClientRectangle.Contains(icon.PointToClient(Forms.Cursor.Position))
        if not anchor:
            if progress == 0:
                area = Forms.Screen.FromPoint(position).WorkingArea
                direction = -1 if position.X + 160*scale > area.Right else 1
            progress = min(1., progress + dt / .21) if hover else max(0., progress - dt / .23)
            layout()
        timer.Interval = 24 if 0 < progress < 1 else 45
        icon.Invalidate()
        if current and current[1] == hover and time.monotonic() < next_check:
            return
        next_check = time.monotonic() + .32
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
        nonlocal previous, anchor, position, progress, scale
        if main.WindowState != minimized:
            previous = main.WindowState
        if main.WindowState != minimized and sender != background:
            progress = 0.
            anchor = None
            timer.Stop()
            icon.Hide()
            return
        if icon.Visible:
            return
        area = Forms.Screen.FromControl(main).WorkingArea
        scale = getattr(main, "DeviceDpi", 96) / 96
        height = round(48*scale)
        if position is None:
            position = Point(area.Right-height-18, area.Bottom-height-18)
        else:
            area = Forms.Screen.FromPoint(position).WorkingArea
            position = Point(max(area.Left,min(position.X,area.Right-height)),
                             max(area.Top,min(position.Y,area.Bottom-height)))
        layout()
        animate(None, None)
        # Keep focus on the user's next application when minimizing.
        user = ctypes.windll.user32
        handle = ctypes.c_void_p(icon.Handle.ToInt64())
        user.SetWindowLongW(handle, -20, user.GetWindowLongW(handle, -20) | 0x08000000)
        icon.Show()
        timer.Start()

    def close(sender, event):
        background.Dispose()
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
    screen_item = Forms.ToolStripMenuItem("See screen now")
    stop_item = Forms.ToolStripMenuItem("Stop speaking")
    private_item = Forms.ToolStripMenuItem("Private voice")
    menu.Items.Add(open_item)
    menu.Items.Add(screen_item)
    menu.Items.Add(stop_item)
    menu.Items.Add(private_item)

    def restore(sender, event):
        if main.WindowState == minimized:
            main.WindowState = previous if previous != minimized else normal
        main.Activate()

    def see_screen(sender, event):
        import threading

        def _work():
            try:
                from .screen import describe_screen
                got = describe_screen("Summarize what is currently visible on this screen briefly.")
                summary = (got.get("text") or "Nothing readable found on screen.")[:240]
                tray.ShowBalloonTip(5000, f"Zeno · Screen ({got.get('via') or 'read'})", summary, Forms.ToolTipIcon.Info)
            except Exception as err:  # noqa: BLE001
                tray.ShowBalloonTip(3000, "Zeno", f"Could not inspect screen: {str(err)[:120]}", Forms.ToolTipIcon.Warning)

        threading.Thread(target=_work, name="zeno-mini-screen", daemon=True).start()

    def stop_voice(sender, event):
        try:
            from .voice import stop_playback
            stop_playback()
        except Exception:
            pass

    open_item.Click += restore
    screen_item.Click += see_screen
    stop_item.Click += stop_voice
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
    # Delay focus transitions so menus and quick Alt-Tab switches do not flash.
    background = Forms.Timer()
    background.Interval = 350

    def on_background(sender, event):
        background.Stop()
        if main.Visible and not main.ContainsFocus and not main.IsDisposed:
            resize(background, event)

    def focused(sender, event):
        background.Stop()
        resize(main, event)

    def blurred(sender, event):
        background.Start()

    background.Tick += on_background
    main.Activated += focused
    main.Deactivate += blurred
    main.Resize += resize
    main.FormClosed += close
    return icon
