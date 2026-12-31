"""Build the offline PePoLa VSIX and optionally the Windows document icon."""

import argparse
from io import BytesIO
import json
from pathlib import Path
from struct import pack
from subprocess import check_output
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
BRAND = HERE.parents[1] / "brand" / "PePoLa"
WINDOWS = HERE.parent / "windows"


def extension():
    manifest = (HERE / "package.json").read_bytes()
    data = json.loads(manifest)
    identity = " ".join(
        f"{key}={quoteattr(data[field])}"
        for key, field in (("Id", "name"), ("Version", "version"), ("Publisher", "publisher"))
    )
    metadata = f"""<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="en-US" {identity}/>
    <DisplayName>{escape(data["displayName"])}</DisplayName>
    <Description xml:space="preserve">{escape(data["description"])}</Description>
    <Categories>Programming Languages</Categories>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value={quoteattr(data["engines"]["vscode"])}/>
    </Properties>
    <License>extension/LICENSE.txt</License>
    <Icon>extension/agent.png</Icon>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Icons.Default" Path="extension/agent.png" Addressable="true"/>
  </Assets>
</PackageManifest>"""
    types = """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="txt" ContentType="text/plain"/>
  <Default Extension="json" ContentType="application/json"/>
  <Default Extension="png" ContentType="image/png"/>
  <Default Extension="svg" ContentType="image/svg+xml"/>
  <Default Extension="vsixmanifest" ContentType="text/xml"/>
</Types>"""
    files = {
        "[Content_Types].xml": types.encode(),
        "extension.vsixmanifest": metadata.encode(),
        "extension/package.json": manifest,
        "extension/LICENSE.txt": (HERE.parents[1] / "LICENSE").read_bytes(),
        "extension/agent.png": (BRAND / "App/Sizes/PePoLa-128.png").read_bytes(),
        "extension/pep-small.svg": (BRAND / "Editor/pep-small.svg").read_bytes(),
    }
    archive = BytesIO()
    with ZipFile(archive, "w") as package:
        for name, contents in files.items():
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            package.writestr(entry, contents)
    return archive.getvalue()


def document_icon():
    sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    directory = pack("<HHH", 0, 1, len(sizes))
    offset = len(directory) + 16 * len(sizes)
    payload = bytearray()
    for size in sizes:
        source = BRAND / "Editor" / ("pep-small.svg" if size <= 48 else "pep.svg")
        png = check_output(["rsvg-convert", "-w", str(size), str(source)])
        header = pack(">8sI4sIIBB", b"\x89PNG\r\n\x1a\n", 13, b"IHDR", size, size, 8, 6)
        if not png.startswith(header):
            raise ValueError(f"Expected a {size}px RGBA PNG")
        edge = size % 256
        directory += pack("<4B2H2I", edge, edge, 0, 0, 1, 32, len(png), offset + len(payload))
        payload.extend(png)
    return directory + payload


def publish(path, contents, check):
    if check:
        if path.read_bytes() != contents:
            raise SystemExit(f"Stale {path.name}")
    else:
        with TemporaryDirectory(dir=path.parent) as directory:
            stage = Path(directory) / path.name
            stage.write_bytes(contents)
            stage.replace(path)
    print(("Verified" if check else "Built"), path.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows", action="store_true", help="include pep.ico using rsvg-convert")
    parser.add_argument("--check", action="store_true", help="compare without writing")
    args = parser.parse_args()
    artifacts = {HERE / "pepola-file-icons.vsix": extension()}
    if args.windows:
        artifacts[WINDOWS / "pep.ico"] = document_icon()
    for path, data in artifacts.items():
        publish(path, data, args.check)


if __name__ == "__main__":
    main()
