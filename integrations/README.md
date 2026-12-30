<a href="../index.html"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="../brand/PePoLa/Logo/PePoLa-reversed.svg">
  <img src="../brand/PePoLa/Logo/PePoLa.svg" width="216" alt="PePoLa">
</picture></a>

# PePoLa file icons

<img src="../brand/PePoLa/Editor/pep.svg" width="88" alt="PePoLa document with a folded corner and glass brackets">

The document icon identifies a `.pep` source file. The bracket symbol on its own identifies the language. The website and the source archives include the artwork. Finder, Windows Explorer and the editor each have their own icon settings.

All agents work with the same `.pep` source. These optional icons identify files. The compiler provides [inspection and previews](../LANGUAGE.md#editing-with-an-agent) even without an editor extension. The assistance levels in [Phase 4D](../docs/phase-4d.md) describe proposed workflows.

## macOS Finder

From the PePoLa source directory, run these commands once for your account.

```sh
bash integrations/macos/icon.sh install
bash integrations/macos/icon.sh check
```

The installer registers **PePoLa source code** as a source file type with macOS. It stores the icon in `~/Library/Application Support/PePoLa/PePoLa Source.app`. The bundle supplies document artwork only. It leaves your editor preference alone. If no app was assigned, macOS can offer a standard text editor.

The check uses Swift and compares the system icon for [core.pep](../examples/core.pep) and a new temporary file against the bundled icon. If a Finder window shows an old image, reopen the folder. Finder previews can also cover file type icons.

To unregister this copy, run `bash integrations/macos/icon.sh uninstall`. To rebuild the artwork from the source SVGs on macOS, use `bash integrations/macos/icon.sh build NEW_DIRECTORY` with `rsvg-convert` and `iconutil` installed.

## Antigravity IDE and VS Code

Choose **Extensions → Install from VSIX…**, select [PePoLa File Icons](editor/pepola-file-icons.vsix) and reload the editor. Open [previous.pep](../examples/previous.pep). Look for the document icon in Explorer and PePoLa in the language selector.

The extension declares the language and icon without running code. It keeps your current theme. Themes with their own file mappings may hide the language icon. Uninstall **PePoLa File Icons** to remove it.

## Windows Explorer

Keep [file_icon.py](windows/file_icon.py) and [pep.ico](windows/pep.ico) together in a permanent folder. Run these commands from that folder with Python 3.

```powershell
py -3 file_icon.py status
py -3 file_icon.py install
```

Refresh Explorer and check an existing and a new `.pep` file. The installer sets the icon for the current account. It preserves any other per-user icon and leaves the open command alone. Windows can give a program's file association priority.

Run `py -3 file_icon.py remove` before moving the folder. It removes only the registration for this copy of the icon.

## Artwork

The [full document](../brand/PePoLa/Editor/pep.svg) keeps the glass detail. The [compact version](../brand/PePoLa/Editor/pep-small.svg) uses stronger edges for file lists. The [application icon](../brand/PePoLa/App/PePoLa.png) and [Mac application artwork](../brand/PePoLa/Native/PePoLa.icns) use the square tile. See the [editor build instructions](editor/README.md) for the local extension.
