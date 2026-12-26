<p align="center"><img src="ImmiCasa.png" width="128" alt=""></p>
<h1 align="center">ImmiCasa</h1>
<p align="center">A Windows photo app in the spirit of Google Picasa, for the pictures on your PC and on your own <a href="https://immich.app">Immich</a> server.</p>

![The library, with the list for finding pictures by colour](docs/bibliotek.png)

> **The user interface is in Norwegian only, for now.** The full [user guide](docs/bruksanvisning.md) is in Norwegian too.

## What it does

- **One wall for everything.** Scroll through all your pictures by month, or jump with the timeline. Switch between *Denne PC-en* (this PC) and *Immich* at the top.
- **Search.** Immich's smart search on the server, and hits while you type on the PC. Filter by folder, album, label, year, type or colour.
- **View.** Full screen, film strip, zoom to an area, slide show, video (also from old cameras), GIF and WebP, and a panel with date, place, camera, people and histogram.
- **Edit.** Crop, straighten, light, colour and 15 effects, for one picture or many at once.
- **Organise.** Labels in levels (`Holiday/Italy`), stars, albums, names on faces (Immich), and new names for many files with undo.
- **Upload to Immich.** Drag in files or folders. Pictures that are there already are not uploaded again, and labels and captions come along.
- **Glass look** in light and dark, with the colours of the pictures behind it. It can be turned off.
- **Clean up duplicates** that Immich has found, with the best picture suggested.

## What you can do with a picture

Click *Rediger* (edit) while you look at a picture. The tools are on three tabs, and you see the result at once. On the PC the result is saved as a new copy; in Immich the original is kept.

| Enkelt (simple) | Crop |
| :---: | :---: |
| ![The simple tools](docs/rediger-enkelt.jpg) | ![Cropping a picture](docs/rediger-beskjaer.jpg) |
| Crop, turn, mirror and straighten. *Forbedre* fixes contrast, colour and midtones in one click; automatic contrast and colour are there on their own too. Fill light brightens the shadows. | Drag the frame, freely or in a fixed shape. |

| Lys (light) | Effekter (effects) |
| :---: | :---: |
| ![The tools for light and colour](docs/rediger-lys.jpg) | ![The effects](docs/rediger-effekter.jpg) |
| Highlights, shadows, brightness, contrast, gamma and colour temperature. | 15 effects, shown on your own picture, with a slider for the strength: sharpen, sepia, black and white, warmer, film grain, saturation, soft focus, glow, vignette, Lomo, 1960s, infrared, duotone, poster and negative. |

Undo and redo every step, or go back to the original. You can copy the light, colour and effect of one picture to many others.

## Your pictures are safe

- The contents of picture files on the PC are never changed. Edits are saved as new copies; labels, stars and captions are kept in the app's own database.
- The app starts **read-only** towards Immich. Click the padlock at the top when you want to change something there.
- Deleted pictures go to the recycle bin, in Windows or in Immich.
- The API key is kept in Windows Credential Manager, never in a file.
- The app talks to your Immich server and nothing else. *Vis i kart* (show on map) opens a map site in your browser, with the place of that picture, only when you choose it.

## Getting started

You need Windows and Python 3.13. Immich is optional; the app is made for version 4. There is no finished download yet, so run it from the source:

```powershell
git clone https://github.com/borgej/immicasa.git
cd immicasa
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python main.py
```

At the first start you choose folders on the PC, or connect to Immich with the address of the server and an API key. You make the key in Immich, under your account settings.

Some formats, such as HEIC and RAW, need support in Windows itself.

## Development

```powershell
venv\Scripts\python -m pip install pytest pyinstaller
venv\Scripts\python -m pytest -q
venv\Scripts\python build_exe.py --no-bump
```

The last one makes `dist\ImmiCasa.exe`, one file that runs without Python. The tests use a fake server and pictures they make themselves.

| Folder | Contents |
| --- | --- |
| `core/` | Immich client, the library on the PC, labels, uploads, light and colour |
| `ui/` | The windows, made with PySide6 (Qt Widgets) |
| `tests/` | pytest |

## Planned

English user interface, collage, printing with a check for pictures that are too small, a map, face movies, faces and duplicates on the PC, export to more formats, and scanning of old paper photos.

## Photographs

The pictures in the screenshots are from [Unsplash](https://unsplash.com), by way of [Lorem Picsum](https://picsum.photos).

## License

[MIT](LICENSE). ImmiCasa uses [Qt for Python](https://doc.qt.io/qtforpython-6/) (PySide6), which has its own license, the LGPL.

ImmiCasa is not made by or connected to Immich or Google.
