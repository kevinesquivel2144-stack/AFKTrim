"""The text of the setup guide."""

from __future__ import annotations

from typing import NamedTuple

from core.system import is_packaged

GUIDE_STEPS = """\
1.  Run the RDPWrapKit installer. Choose Install and "Create new users".

2.  Create an account for the macro. Give it a strong password, because \
Remote Desktop accepts sign-ins with it.

3.  In the shortcut settings, use 1920 x 1080 (1366 x 768 is the minimum) \
and leave the quality options unchecked.

4.  In the Launchers tab, click "Open RDP" and pick the .rdp shortcut from \
your desktop. Click it again to connect, then sign in.

5.  Inside the session, set display scale to 100% and turn HDR off.

6.  Close Roblox on your main desktop. Install and run Roblox and Revolution \
only inside the session.

7.  Run this app inside the session too. Windows does not let it change \
another account's Roblox, and Low-FPS Mode applies per account. If Python is \
missing there, see the RDP Python Setup tab.

8.  To see every session from your main desktop, open Settings > Link Mode. \
Choose Master Hub there and Worker in the session, with the same token."""

GUIDE_NOTE = """\
RDPWrapKit is an unofficial third-party tool. It changes how Windows Remote \
Desktop works, antivirus software may flag it, and running several sessions \
may break the Windows license terms."""

PYTHON_COMMAND = "winget install Python.Python.3.12"
PYTHON_NOTE = (
    "Only the .py version of this app needs Python. The .exe version runs without it.")


class GuideStep(NamedTuple):
    title: str
    picture: str
    text: str
    hint: str = ""
    command: str = ""


def python_steps() -> list[GuideStep]:
    """How to install Python inside an RDP session, one step per page."""
    if is_packaged():
        run = "start the app again"
    else:
        run = "run: pip install -r requirements.txt, then python main.py"
    return [
        GuideStep(
            "Check", "step1_blank_icon.png",
            "Blank white file icon? Python isn't installed for this RDP user yet."),
        GuideStep(
            "Open", "step2_open_cmd.png",
            "Open Command Prompt from the Start menu inside your RDP session."),
        GuideStep(
            "Install", "step3_winget_cmd.png",
            f"Run: {PYTHON_COMMAND}", command=PYTHON_COMMAND),
        GuideStep(
            "Run", "step4_installed.png",
            "Type y to accept terms. Wait for 'Successfully installed'. Then open a "
            f"new Command Prompt in this app's folder and {run}.",
            "If it says 'python' is not recognized, that window is still the old one."),
    ]

GUIDE_LINKS = (
    ("RDPWrapKit on GitHub", "https://github.com/cpdx4/RDPWrapKit"),
    ("Revolution RDP docs",
     "https://revolutionmacro.com/docs/getting-started/run-on-rdp/"),
)
