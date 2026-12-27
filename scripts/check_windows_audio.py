"""Check a locally built Windows x64 package with a silent file and no Wingman profile."""

import argparse
import asyncio
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import wave


async def check(folder: Path) -> None:
    audio = folder / "silence 1.wav"
    with wave.open(str(audio), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(bytes(48000))
    sys.path.insert(0, str(folder / "sc_radio" / "dependencies"))
    try:
        from sc_radio_windows import WindowsAudio
    finally:
        sys.path.pop(0)  # Mirror the skill loader's temporary dependency search path.
    assert "winrt._winrt" not in sys.modules

    player = WindowsAudio()
    path = str(audio)
    try:
        await player.start([path, path], 0)
        assert player.running
        await player.command("set_property", "mute", True)
        await player.command("set_property", "pause", True)
        assert await player.command("get_property", "pause")
        assert player.player.is_muted and player.player.volume == 0
        await player.command("loadfile", path, "insert-next")
        await player.command("loadfile", path, "append")
        assert await player.command("get_property", "playlist-count") == 4
        await player.command("set_property", "pause", False)
        await player.command("playlist-next", "weak")
        assert await player.command("get_property", "playlist-pos") == 1
        await player.command("playlist-prev", "weak")
        assert await player.command("get_property", "playlist-pos") == 0
        await player.command("seek", 0, "absolute")
        await player.command("set", "loop-file", "inf")
        assert player.player.is_looping_enabled
    finally:
        player.close()
    assert not player.running and player.runtime is None

    player = WindowsAudio()
    try:
        await player.start([path], 0)
        async with asyncio.timeout(5):
            while player.runtime is not None:
                await asyncio.sleep(0.05)
        assert player.ended.is_set() and not player.running and not player.failed.is_set()
    finally:
        player.close()


if __name__ == "__main__" and sys.argv[1:2] == ["--extracted"]:
    asyncio.run(check(Path(sys.argv[2])))
elif __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, ZipFile(args.zip) as package:
        for member in package.namelist():
            if not member.startswith("sc_radio/dependencies/"):
                continue
            if ".." in member or ":" in member or "\\" in member or not member.isprintable():
                raise ValueError("Bad archive path")
            package.extract(member, tmp)
        # The native extension remains mapped until its interpreter exits.
        subprocess.run([sys.executable, "-I", "-B", __file__, "--extracted", tmp],
                       check=True, timeout=25)
    print("Windows audio started, responded and released the player.")
