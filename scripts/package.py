"""Build the self-contained SC Radio install archive from this standalone checkout."""

import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from windows_audio import windows_audio

ROOT = Path(__file__).resolve().parents[1]
TINYTAG_HASHES = {
    "dependencies/sc_radio_tinytag/__init__.py": (
        "b901456763a1da35824e25ffbebec3123e3e37539a58120dfd5fbd2c8ddb626b"
    ),
    "dependencies/sc_radio_tinytag/tinytag.py": (
        "f3ffb48ddc305cda53b574cde9c314c08defa6a7b9705fe655ba2d5f52bf27a8"
    ),
    "dependencies/sc_radio_tinytag/LICENSE": (
        "497f61aac3d877f48539dfc38d3c35215ba53648d0f9c4ac7fec467a0dc0cb4d"
    ),
}
FILES = (
    "LICENSE",
    "NOTICE.md",
    "README.md",
    "docs/usage.md",
    "docs/studio.md",
    "logo.png",
    "assets/sc-radio.svg",
    "default_config.yaml",
    "main.py",
    "player-windows.json",
    "setup-player.ps1",
    "dependencies/sc_radio_display.py",
    "dependencies/sc_radio_adaptive.py",
    "dependencies/sc_radio_library.py",
    "dependencies/sc_radio_studio.py",
    "dependencies/sc_radio_focus.py",
    "dependencies/sc_radio_windows.py",
    "dependencies/sc_radio_pulsenet.py",
    "dependencies/sc_radio_sources.py",
    "dependencies/sc_panel_link_v1.py",
    *TINYTAG_HASHES,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Path to the new sc_radio ZIP")
    parser.add_argument("--wheels", type=Path, help="Use already downloaded, hash-checked wheels offline")
    args = parser.parse_args()
    out = args.output
    members = {name: (ROOT / name).read_bytes() for name in FILES}
    # A fresh checkout can use either Git line-ending convention.
    for name in members:
        if name != "logo.png" and name not in TINYTAG_HASHES:
            members[name] = members[name].replace(b"\r\n", b"\n")
    members.update(windows_audio(args.wheels))
    members["NOTICE.md"] = members["NOTICE.md"].replace(
        b"](scripts/windows-audio.lock.json)", b"](dependencies/windows-audio.lock.json)"
    )
    # Download links are relative on GitHub. Offline, point back to the public archive.
    members["README.md"] = members["README.md"].replace(
        b"](downloads/", b"](https://github.com/Fowlplaychiken/SC-Radio-Wingman/raw/NewRepo/downloads/"
    )
    for name, digest in TINYTAG_HASHES.items():
        if sha256(members[name]).hexdigest() != digest:
            parser.error(f"bundled TinyTag bytes differ from the pinned upstream wheel: {name}")
    with ZipFile(out, "x") as archive:
        for name, raw in members.items():
            info = ZipInfo(f"sc_radio/{name}", (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, raw, compress_type=ZIP_DEFLATED)
    print(out)


if __name__ == "__main__":
    main()
