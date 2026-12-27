"""Assemble the reviewed Windows audio projection. Only a packager fetches wheels."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile


LOCK = Path(__file__).with_name("windows-audio.lock.json")
_REQUIRED = {
    "winrt-runtime", "winrt-Windows.Foundation", "winrt-Windows.Foundation.Collections",
    "winrt-Windows.Storage.Streams", "winrt-Windows.Media", "winrt-Windows.Media.Core",
    "winrt-Windows.Media.Playback",
}


def windows_audio(wheels: Path | None = None) -> dict[str, bytes]:
    """Ship one dependency tree including its licenses, no install hook or pip at runtime."""
    lock = json.loads(LOCK.read_bytes())
    if len(lock) != len(_REQUIRED) or {r["name"] for r in lock} != _REQUIRED:
        raise ValueError("Missing or duplicate audio package")
    result = {"dependencies/windows-audio.lock.json": LOCK.read_bytes().replace(b"\r\n", b"\n")}
    for r in lock:
        filename, url = r["file"], r["url"]
        if ("/" in filename or "\\" in filename or ":" in filename or not filename.endswith(".whl")
                or not url.startswith("https://files.pythonhosted.org/packages/")
                or url.rsplit("/", 1)[-1].replace("%21", "!") != filename):
            raise ValueError("Unexpected audio wheel")
        if wheels is not None:
            data = (wheels / filename).read_bytes()
        else:
            with urlopen(url, timeout=20) as reply:
                if reply.geturl() != url:
                    raise ValueError("Unexpected audio wheel redirect")
                data = reply.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024 or sha256(data).hexdigest() != r["sha256"]:
            raise ValueError("Incorrect audio wheel: " + filename)
        with ZipFile(BytesIO(data)) as z:
            members = [m for m in z.namelist() if m.startswith("winrt/")
                       and "__pyinstaller" not in m and m.endswith((".py", ".pyd", ".pywinrt"))]
            license_file, = (m for m in z.namelist() if m.endswith(".dist-info/licenses/LICENSE"))
            result["dependencies/licenses/" + r["name"] + ".txt"] = z.read(license_file)
            for member in members:
                key = "dependencies/" + member
                if (".." in member or "\\" in member or ":" in member or key in result
                        or any(not s for s in member.split("/"))):
                    raise ValueError("Invalid audio dependency path")
                result[key] = z.read(member)
    # Wingman only adds dependencies to sys.path while it imports main.py.
    # Anchor this namespace without loading the native runtime until first play.
    result["dependencies/winrt/__init__.py"] = (
        b'"""Windows Runtime projection. See adjacent licenses and windows-audio.lock.json."""\n'
        b'from pkgutil import extend_path\n__path__ = extend_path(__path__, __name__)\n'
    )
    return result
