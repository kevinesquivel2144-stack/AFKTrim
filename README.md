# AFKTrim Command Center
> v2.0.1 source: Testing was partial; no packaged .exe was tested. Roblox's FPS cap is not active. Without psutil, the Mini HUD may report Roblox is not running even when it is. In one test, a CPU core limit above the detected count was accepted.

![License: MIT](https://img.shields.io/badge/license-MIT-6D5BD0)
![Windows 10 and 11](https://img.shields.io/badge/Windows-10%20%7C%2011-6D5BD0)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-6D5BD0)
![Transparency: external only, no injection](https://img.shields.io/badge/transparency-external%20only%2C%20no%20injection-3FB950)

AFKTrim is a Windows companion for Roblox and Revolution Macro. It offers process and settings controls for AFK use and multiple Remote Desktop sessions. Results vary, and restoration was not fully tested in this snapshot.

**Source-only preview:** [Download the current source ZIP](https://github.com/kevinesquivel2144-stack/AFKTrim/archive/refs/heads/main.zip) | [Installation](#install) | [v2.0.1 release notes](https://github.com/kevinesquivel2144-stack/AFKTrim/releases/tag/v2.0.1)
No prebuilt executable is included.

![Dashboard](docs/dashboard.png)

## What it does

| | |
|---|---|
| **CPU** | CPU Saver (lower priority), CPU Core Limit, EcoQoS |
| **RAM** | Trim Now, Smart Auto-Trim, a trim after launch or after you leave the window |
| **Roblox settings** | Graphics level, settings-file backups, and FastFlags; the FPS cap is not active in v2.0.1 |
| **Launchers** | Finds plain Roblox, Bloxstrap and Fishstrap by itself |
| **AFK** | Auto-Rejoin (beta), power plan, cache cleaning, duplicate macro check |
| **Several sessions** | One Master Panel to see and control every RDP session on the PC |
| **Mini HUD** | A small window that stays on top with the live numbers |

## Screenshots

| Optimizations | Roblox settings |
| :---: | :---: |
| ![Optimizations](docs/optimizations.png) | ![Roblox settings](docs/roblox.png) |
| Processes | Mini HUD |
| ![Processes](docs/processes.png) | ![Mini HUD](docs/mini-hud.png) |

The pictures were taken with stand-in programs instead of the real Roblox. Swap
in your own by replacing the files in `docs/`.

## Transparency

Read the code before you trust it. This is all it does:

**It does**

- ask Windows to change a process's priority, processor cores, efficiency mode
  or RAM use, the same requests Task Manager and similar tools make
  (`core/winapi.py`)
- edit two of Roblox's settings files, only while Roblox is closed, after making
  a backup (`core/roblox_config.py`)
- read Roblox's own text logs, only for Auto-Rejoin (`core/rejoin.py`)
- end a process when you click End Task, or when Auto-Rejoin restarts a
  disconnected Roblox
- take one small screenshot of a session, only when you click Snap in the
  Master Panel (`core/pictures.py`)

**It does not**

- read or write the memory of Roblox or any other process
- load DLLs into other processes, inject code, or change Roblox's program files
- click, type or play for you
- change the screen resolution, or the size and place of the Roblox window
- connect to the internet. The link between sessions only listens on
  `127.0.0.1` and needs a secret token

**About bans.** Nobody outside Roblox can promise that a tool is free of risk,
and Roblox can change its rules at any time. AFKTrim stays outside the game,
which is the most a tool like this can do. It says nothing about your macro:
whether you may use one is between you, the game and Roblox.

AFKTrim is not affiliated with Roblox Corporation, Revolution Macro, Bloxstrap or
Fishstrap.

## Install

### From source

1. Install [Python 3.10 or newer](https://www.python.org/downloads/windows/).
2. On GitHub, click **Code > Download ZIP**, extract the ZIP, and open a Command Prompt in its folder.
3. Run:

   ```
   pip install -r requirements.txt
   python main.py
   ```

`pythonw main.py` starts it without a console. If the Dashboard asks for it, run
`pip install psutil`: without it the app still runs, but the CPU number and the
Roblox numbers stay empty. No packaged .exe was tested for this snapshot.

### Build the .exe

```
pip install -r requirements-build.txt
python build.py
```

The build script targets `dist/AFKTrim.exe`; no packaged build was tested for this snapshot. Other options:

| Command | Result |
|---|---|
| `python build.py --folder` | A folder instead of one file. Starts faster, and antivirus software tends to mind it less |
| `python build.py --tool nuitka` | Compiled with Nuitka. Needs Visual Studio 2022 or newer, and takes a while |
| `python build.py --tool both` | Both, one after the other |

The app icon and the version details are included. They make the file look
proper under Properties, but they do not stop warnings: Windows SmartScreen warns
about any new program without a paid code signing certificate, and antivirus
software sometimes flags PyInstaller programs by mistake. `build.py` prints the
file's SHA-256, so you can publish it next to the download.

## Use

1. Note your current settings and keep backups before making changes. Close Roblox when AFKTrim asks to change its files.
2. Try **AFK Overnight** on the Dashboard. The FPS cap is not active in v2.0.1; use Roblox's own framerate setting and check your actual results instead.
3. Start Roblox and your macro, then check that both work as expected. Keep the Mini HUD clear of the Roblox window.
4. Use **Balanced** or **Restore Everything** to undo changes, then verify your settings manually. Restoration was not fully tested in this snapshot.

Good to know:

- Switches that change Roblox's files need Roblox closed. The app tells you.
- Graphics changes are per Windows account. The FPS cap is inactive, and Roblox or launcher updates may change how settings behave.
- Keep the CPU core limit at or below the detected count; v2.0.1 accepted a higher value in one test.
- Keep the Mini HUD off the Roblox window, because it would block the macro's view
  and clicks. It always stays on your main screen.
- Auto-Rejoin is off by default and no preset turns it on. Turn off your
  macro's own reconnect first.

### What the labels mean

They go by what Roblox's files and Windows say, not by what you clicked.

| Label | Meaning |
|---|---|
| **Saved** | In Roblox's file. Used the next time Roblox starts |
| **Applied** | In Roblox's file, and Roblox is running |
| **Pending restart** | Roblox's file says something else, for example 60 FPS instead of 30. Close Roblox: AFKTrim saves the setting again, then start Roblox |
| **Not active** | A Roblox update removed the FastFlags. Close Roblox and switch it off and on |
| **Partial** | It worked for some processes or some switches. The label says which one failed and why |
| **Failed** | It worked for none |

"Access denied" usually means that Roblox was started as administrator. Start
AFKTrim as administrator too, or start Roblox normally.

### Several RDP sessions

Open Settings > Link Mode. Choose **Master Hub** on your main desktop and
**Worker** in every other session, and paste the same link token there. The
Master Panel can then trim, switch presets and take a screenshot. Those four
buttons are all a Worker accepts.

### Coming from an earlier version

Copy your old `config.json` next to `main.py` (or next to the `.exe`) **before**
the first start. It holds your original FPS and
graphics values and your power plan.

## Where it keeps things

| What | Where |
|---|---|
| Settings | `config.json` next to the app, or `%LOCALAPPDATA%\AFKTrim` if that folder is read-only |
| Logs and backups | `%LOCALAPPDATA%\AFKTrim` |

`config.json` holds file paths, your game link and the link token. Do not post
it when you ask for help. `.gitignore` already leaves it out.

## The code

```
main.py               entry point: display scaling, single instance, error handling
build.py              builds the .exe
core/                 everything except the window; never imports tkinter
  engine.py           what every switch, preset and button does
  winapi.py           every call to Windows
  optimizer.py        RAM, priority, cores, EcoQoS, process watchdog
  roblox_config.py    settings file, FastFlag allowlist, launcher detection
  system.py           folders, administrator check, power plan, backups
  telemetry.py        live numbers, on a thread that sleeps while hidden
  logger.py           log file and live feed
  ...
ui/                   the window
  main_window.py      connects the engine and the tabs
  pages/              one module per tab
  widgets.py          buttons, switches, cards, bars
  canvas_bg.py        the starfield
  mini_hud.py         the small overlay
tests/                python -m unittest
```

Checks before you send a change:

```
python -m unittest
pip install mypy types-psutil
mypy --strict --platform win32 .
```

The FastFlag allowlist is `ALLOWLIST` in `core/roblox_config.py`. Roblox can
change its list without notice, so compare it with the official one now and then.

## Feedback and contributions

Report bugs or suggest improvements in [GitHub Issues](https://github.com/kevinesquivel2144-stack/AFKTrim/issues). Pull requests are welcome; see the checks above.

For a bug report, include the AFKTrim version or commit, Windows and Python versions, steps to reproduce, and what you expected and observed. Issues are public: remove usernames, file paths, private-server links, tokens and other personal information from screenshots and logs before posting.

## License

[MIT](LICENSE). Free to use, change and share, also in things you sell, as long
as the license text stays with it.
