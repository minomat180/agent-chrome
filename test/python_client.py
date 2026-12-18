"""Checks for the Python client, run by test/run.sh against its throwaway browser.

Prints one line per failure and a final "python: passed N, failed M".
"""

import base64
import io
import math
import os
import sys
import tempfile
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from agent_chrome import AgentChrome, AgentChromeError, ctl, skill_dir  # noqa: E402

F = "http://localhost:8765"
passed = failed = 0


def check(name, cond, got=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print("FAIL  python: %s\n      got: %s" % (name, str(got)[:300].replace("\n", "~")))


def has(name, needle, fn):
    try:
        out = fn()
    except Exception as err:  # noqa: BLE001
        out = "%s: %s" % (type(err).__name__, err)
    check(name, needle in str(out), out)
    return out


b = AgentChrome(session="py-test")
has("open lists the page", 'button "Save form"', lambda: b.open(F + "/index.html"))
has("title", "agent-chrome fixture", b.title)
has("url", "/index.html", b.url)
has("snap find", 'textbox "Email"', lambda: b.snap(find="email"))
has("fill reports", "filled", lambda: b.fill("#email", "py@example.com"))
has("value", "py@example.com", lambda: b.value("#email"))
has("eval via stdin", "42", lambda: b.eval("const a = 40; a + 2"))
has("eval large stdin", "65536", lambda: b.eval('"' + 'x' * 65536 + '".length'))
has("eval keeps quotes", 'it\'s "ok"', lambda: b.eval("'it\\'s \"ok\"'"))
check("count", b.count("input") > 3, b.count("input"))
has("secret never echoed", "", lambda: b.secret("#pw", "hunter2-py"))
check("secret not in report", "hunter2-py" not in b.snap(), "secret leaked into snap")
has("run batch", "[2]", lambda: b.run(["get title", "get url"]))

try:
    b.run(["get title", "click #does-not-exist", "get url"])
    check("run failure raises", False, "no exception")
except AgentChromeError as err:
    check("run failure raises", "stopped" in err.output, err.output)

try:
    b.click("#does-not-exist")
    check("error raises", False, "no exception")
except AgentChromeError as err:
    check("error has message", bool(err.message) and err.returncode == 1, err)

shot = b.shot(Path(tempfile.mkdtemp()) / "py shot.png")
check("shot saves to path with a space", shot.is_file() and shot.stat().st_size > 1000, shot)

# Capture a locally generated tone and decode the saved clip in Chrome. A
# nonempty WebM container alone would also pass for a silent recording.
has("audio needs playback", "start playback", lambda: b.audio(shot.with_suffix(".webm")))
has("audio duration limit", "between 1 and 60", lambda: b.audio(shot.with_suffix(".webm"), 61))
tone = io.BytesIO()
with wave.open(tone, "wb") as wav:
    wav.setparams((1, 1, 8000, 0, "NONE", ""))
    wav.writeframes(bytes(int(128 + 16 * math.sin(i * math.pi / 10)) for i in range(40000)))
src = base64.b64encode(tone.getvalue()).decode()
try:
    b.eval("""(async () => {
        const el = document.body.appendChild(new Audio("data:audio/wav;base64,%s"));
        el.muted = %s;
        await el.play();
    })()""" % (src, "false" if sys.platform == "darwin" else "true"))
    clip = b.audio(shot.with_suffix(".webm"), 1)
    data = base64.b64encode(clip.read_bytes()).decode()
    has("audio contains samples", "true", lambda: b.eval("""(async () => {
        const bytes = Uint8Array.from(atob("%s"), c => c.charCodeAt(0));
        const ctx = new OfflineAudioContext(1, 1, 48000);
        const audio = await ctx.decodeAudioData(bytes.buffer);
        return audio.duration > 0.5 && audio.getChannelData(0).some(x => Math.abs(x) > 0.05);
    })()""" % data))
    has("playback advances", "true", lambda: b.eval('document.querySelector("audio").currentTime > 0.5'))
finally:
    b.eval('document.querySelector("audio")?.pause()')

down = AgentChrome(port=9, session="py-test")
try:
    down.status()
    check("browser down raises", False, "no exception")
except AgentChromeError as err:
    check("browser down hints ctl start", "agent-chrome-ctl start" in str(err), err)

has("ctl status", "9557", lambda: ctl("status"))
check("skill dir bundled", (skill_dir() / "SKILL.md").is_file(), skill_dir())

with AgentChrome(session="py-ctx") as c:
    c.open(F + "/page2.html")
has("context manager closes its tab", "none yet", lambda: AgentChrome(session="py-ctx").status())
has("close", "closed", b.close)

print("python: passed %d, failed %d" % (passed, failed))
sys.exit(1 if failed else 0)
