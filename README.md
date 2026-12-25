# Reading Ruler

A reading ruler for Windows. It dims the whole screen except one horizontal band, so your eyes stay on the line you're reading. It sits on top of every app, and you scroll the text through the band.

## Use it

You need Python 3 on Windows. There's nothing else to install.

```
pythonw reading_ruler.pyw
```

| Do this | To |
|---|---|
| Press `Ctrl+Alt+R`, or click the tray icon | Turn the ruler on or off |
| Drag the yellow handle on the left edge | Move the band up or down |
| Scroll the wheel over the handle | Make the band taller or shorter |
| Right-click the tray icon or the handle | Change the dimming, start at login, or quit |

Clicks and scrolling pass straight through everything except the handle.

It remembers the band's position, height and dimming in `%APPDATA%\reading-ruler\config.json`. With more than one monitor, it shows up on the one your mouse is on when you toggle it.

To change the shortcut, edit `HOTKEY_VK` and `HOTKEY_LABEL` at the top of `reading_ruler.pyw`.

## Tests

```
python -m unittest
```
