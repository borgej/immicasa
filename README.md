<p align="center"><img src="ImmiCasa.png" width="128" alt=""></p>
<h1 align="center">ImmiCasa</h1>
<p align="center">A Windows photo app in the spirit of Google Picasa, for the pictures on your PC and on your own <a href="https://immich.app">Immich</a> server.</p>

![The library, with the list for finding pictures by colour](docs/bibliotek.png)

In English and Norwegian. Read the [user guide](docs/user-guide.md) ([på norsk](docs/bruksanvisning.md)).

## What it does

- **One wall for everything.** Scroll through all your pictures by month, or jump with the timeline. Switch between *Locally* (this PC) and *Immich* at the top.
- **Search.** Immich's smart search on the server, and hits while you type on the PC. Filter by folder, album, label, year, type or colour. “On this day” shows the same date every year.
- **View.** Full screen, film strip, zoom to an area, slide show, video (also from old cameras), GIF and WebP, and a panel with date, place, camera, people and histogram.
- **Video in another light.** Turn, zoom, and change light, colour and effects while a video plays. The file is not changed.
- **Find the same picture.** Right-click a picture to see exact copies, other versions of it and those very much like it.
- **Edit.** Crop, straighten, take away spots and red eyes, write text, draw, give it another shape without cropping, light, colour and 41 effects, with before and after side by side, for one picture or many at once.
- **Map.** See your pictures where they were taken, on a map from OpenStreetMap, and search for places. Click the map to say where pictures were taken.
- **Face film.** One person through the years, with the face in the same place while the pictures glide into each other. Saved as MP4.
- **Collage.** Put up to a hundred pictures together as a mosaic, grid, pile or contact sheet, and save it or use it as wallpaper.
- **Organise.** Labels in levels (`Holiday/Italy`), stars, albums, names on faces in Immich and in local files (found on your own PC), and new names for many files with undo.
- **Upload to Immich.** Drag in files or folders. Pictures that are there already are not uploaded again, and labels and captions come along.
- **Glass look** in light and dark, with the colours of the pictures behind it. It can be turned off.
- **Export** as JPEG, PNG, WebP or TIFF, in another size, or with a largest file size, with or without the camera data and the place.
- **Open pictures from Explorer** in a window of their own that starts quickly, also from folders outside the library.
- **Clean up duplicates**, both those Immich has found and those on the PC, with the best picture suggested.

## What you can do with a picture

Click *Edit* while you look at a picture. The tools are on three tabs, and you see the result at once. *Save* puts the changes on the picture and keeps the original; *Save as copy* makes a new picture beside it.

| Basic | Crop |
| :---: | :---: |
| ![The basic tools](docs/rediger-enkelt.jpg) | ![Cropping a picture](docs/rediger-beskjaer.jpg) |
| Crop, turn, mirror and straighten. *Enhance* fixes contrast, colour and midtones in one click; automatic contrast and colour are there on their own too. Fill light brightens the shadows. | Drag the frame, freely or in a fixed shape. |

| Light | Effects |
| :---: | :---: |
| ![The tools for light and colour](docs/rediger-lys.jpg) | ![The effects](docs/rediger-effekter.jpg) |
| Highlights, shadows, brightness, contrast, gamma and colour temperature. | 36 effects, shown on your own picture, with a slider for the strength: from sepia, film grain, vignette, Lomo and HDR to pencil, neon, comic, tint, focal colour, and frames such as Polaroid and museum. Some have a colour you choose, or a place you click on. |

Undo and redo every step, or go back to the original. You can copy the light, colour and effect of one picture to many others.

The same tools work on a video while it plays. There they only change what you see, never the file:

![A video with the effects open](docs/video-effekter.jpg)

Your pictures on a map:

![Pictures on a map](docs/kart.jpg)

Choose several pictures to put them together in a collage:

![Making a collage](docs/kollasj.jpg)

## Your pictures are safe

- The files on the PC are only changed when you save an edit on the picture, and then the original is kept, so that you can bring it back. Labels, stars and captions are kept in the app's own database. If you choose to, captions and labels are written in the files as well, without compressing the picture again.
- The app starts **read-only** towards Immich. Click the padlock at the top when you want to change something there.
- Deleted pictures go to the recycle bin, in Windows or in Immich.
- The API key is kept in Windows Credential Manager, never in a file.
- The app talks to your Immich server and nothing else, except when you turn on face recognition: then a model and two libraries are downloaded once, from huggingface.co and pypi.org. Faces are found on your PC, and no picture is sent anywhere. The model (InsightFace buffalo_l) is for non-commercial use only. *Show on map* opens a map site in your browser, with the place of that picture, only when you choose it.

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

Scanning of old paper photos, and animations and videos made of several pictures.

## Photographs

The pictures in the screenshots are from [Unsplash](https://unsplash.com), by way of [Lorem Picsum](https://picsum.photos).

## License

[MIT](LICENSE). ImmiCasa uses [Qt for Python](https://doc.qt.io/qtforpython-6/) (PySide6), which has its own license, the LGPL.

ImmiCasa is not made by or connected to Immich or Google.
