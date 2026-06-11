"""
Turbo Vision colour palette and the global TCSS for the TUI.

Borland Turbo Vision had a blue desktop, a light-grey menu bar across the top
and a status bar across the bottom, grey dialog boxes with double-line borders
and a dark drop shadow, and a single highlighted (red) hot-key letter per menu
entry. The constants below are the classic CGA/EGA colours; TV_CSS wires them
into Textual widgets.
"""

# Classic Turbo Vision / CGA palette.
TV_BLUE = "#0000aa"  # desktop background
TV_GRAY = "#aaaaaa"  # menu bar, status bar, dialog body
TV_DKGRAY = "#545454"  # drop shadow
TV_WHITE = "#ffffff"
TV_BLACK = "#000000"
TV_CYAN = "#00aaaa"
TV_YELLOW = "#ffff55"  # highlighted / selected text
TV_RED = "#aa0000"  # hot-key letter
TV_GREEN = "#00aa00"

TV_CSS = """
Screen {
    background: %(blue)s;
    color: %(white)s;
}

/* ---- top menu bar ---- */
MenuBar {
    dock: top;
    height: 1;
    background: %(gray)s;
    color: %(black)s;
}
MenuItem {
    width: auto;
    padding: 0 2;
    background: %(gray)s;
    color: %(black)s;
}
MenuItem:hover {
    background: %(green)s;
    color: %(white)s;
}
MenuItem.-active {
    background: %(green)s;
    color: %(white)s;
}

/* ---- bottom status bar ---- */
StatusBar {
    dock: bottom;
    height: 1;
    width: 100%%;
    background: %(gray)s;
    color: %(black)s;
}

/* ---- dashboard status panels ---- */
#desktop {
    background: %(blue)s;
    padding: 1 2;
}
#desktop > Horizontal {
    height: 8;
}
.panel {
    border: double %(white)s;
    background: %(blue)s;
    color: %(white)s;
    padding: 0 1;
    width: 1fr;
    height: 1fr;
    margin: 0 1 1 0;
}
#panel-log {
    height: 1fr;
    min-height: 6;
    width: auto;
    background: %(cyan)s;
}
#log {
    background: %(cyan)s;
    color: %(blue)s;
}
.panel-title {
    color: %(yellow)s;
    text-style: bold;
}
JobProgress {
    height: auto;
}
Bar > .bar--bar {
    color: %(cyan)s;
}
Bar > .bar--complete {
    color: %(green)s;
}

/* ---- dialogs (modal) ---- */
TvDialog {
    align: center middle;
    /* transparent overlay so the desktop/windows stay visible behind the box */
    background: transparent;
}
#tv-shadow {
    background: %(dkgray)s;
    width: auto;
    height: auto;
}
#tv-dialog {
    border: double %(white)s;
    background: %(gray)s;
    color: %(black)s;
    padding: 1 2;
    width: 62;
    height: auto;
    /* expose the dark shadow container on the right and bottom edges */
    margin: 0 1 1 0;
}
#tv-dialog Label, #tv-dialog Static {
    color: %(black)s;
    background: %(gray)s;
}
#tv-dialog Input {
    color: %(black)s;
    background: %(white)s;
}
/* ---- file picker (classic Open-a-File look) ---- */
#tv-dialog #name {
    background: %(blue)s;
    color: %(white)s;
}
#fp-row {
    height: 14;
}
#tv-dialog OptionList {
    background: %(cyan)s;
    color: %(black)s;
    border: solid %(black)s;
    width: 1fr;
    height: 100%%;
    scrollbar-size-vertical: 1;
}
#tv-dialog OptionList > .option-list--option-highlighted,
#tv-dialog OptionList:focus > .option-list--option-highlighted {
    background: %(green)s;
    color: %(white)s;
    text-style: bold;
}
.fp-buttons {
    width: 12;
    height: 100%%;
    align: center top;
}
#cwd {
    color: %(black)s;
    background: %(gray)s;
}
#tv-dialog Button {
    background: %(gray)s;
    color: %(black)s;
    border: none;
    min-width: 12;
    margin: 1 1 0 0;
}
#tv-dialog Button:focus {
    background: %(green)s;
    color: %(white)s;
    text-style: bold;
}
.dialog-buttons {
    height: auto;
    align: center middle;
}

/* ---- calibrate dialog ---- */
#cal-instruction {
    color: %(black)s;
    background: %(gray)s;
    text-style: bold;
    height: auto;
}
#cal-log {
    background: %(cyan)s;
    color: %(blue)s;
    border: solid %(black)s;
    height: 8;
    margin: 1 0 0 0;
}

/* ---- About box (Turbo Pascal style: narrow, centred) ---- */
AboutDialog #tv-dialog {
    width: 40;
}
.about-title {
    width: 100%%;
    text-align: center;
    text-style: bold;
    color: %(white)s;
    background: %(gray)s;
}
.about-text {
    width: 100%%;
    text-align: center;
    color: %(black)s;
    background: %(gray)s;
}
.about-buttons {
    height: 2;
}
.jog-row {
    height: auto;
    align: left middle;
}
#tv-dialog .jog-row Button {
    /* override #tv-dialog Button's top margin so buttons line up with the label */
    margin: 0 1 0 0;
}
.jog-label {
    width: 10;
    height: 1;
    color: %(black)s;
    background: %(gray)s;
}

/* ---- pulldown menu ---- */
Pulldown {
    align: left top;
    /* transparent so the menu bar and desktop stay visible behind the menu */
    background: transparent;
}
#pulldown-shadow {
    background: %(black)s;
    width: auto;
    height: auto;
}
#pulldown-box {
    border: solid %(black)s;
    background: %(gray)s;
    color: %(black)s;
    height: auto;
    padding: 0 1;
    /* width is set inline (content + padding + border); auto fights the
       100%%-wide buttons and clips the shortcut column */
    /* expose the black shadow container on the right and bottom edges */
    margin: 0 1 1 0;
}
#pulldown-box PulldownItem {
    width: 100%%;
    background: %(gray)s;
    color: %(black)s;
    height: 1;
}
#pulldown-box PulldownItem:hover {
    background: %(green)s;
    color: %(white)s;
}
#pulldown-box PulldownItem.pd-disabled {
    color: #666666;
}
#pulldown-box PulldownItem.pd-disabled:hover {
    background: %(gray)s;
    color: #666666;
}
""" % {
    "blue": TV_BLUE,
    "gray": TV_GRAY,
    "dkgray": TV_DKGRAY,
    "white": TV_WHITE,
    "black": TV_BLACK,
    "cyan": TV_CYAN,
    "yellow": TV_YELLOW,
    "red": TV_RED,
    "green": TV_GREEN,
}
