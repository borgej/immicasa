<p align="center"><img src="ImmiCasa.png" width="128" alt=""></p>
<h1 align="center">ImmiCasa</h1>
<p align="center">
  <a href="https://github.com/borgej/immicasa/actions/workflows/tests.yml"><img src="https://github.com/borgej/immicasa/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="https://github.com/borgej/immicasa/actions/workflows/security.yml"><img src="https://github.com/borgej/immicasa/actions/workflows/security.yml/badge.svg" alt="Security"></a>
  <a href="https://github.com/borgej/immicasa/actions/workflows/release.yml"><img src="https://github.com/borgej/immicasa/actions/workflows/release.yml/badge.svg" alt="Release"></a>
  <a href="https://github.com/borgej/immicasa/releases/latest"><img src="https://img.shields.io/github/v/release/borgej/immicasa?label=latest%20release" alt="Latest release"></a>
</p>
<p align="center">A Windows photo app in the spirit of Google Picasa, for the pictures on your PC and on your own <a href="https://immich.app">Immich</a> server.</p>

![The library, with the list for finding pictures by colour](docs/bibliotek.png)

In English and Norwegian. Read the [user guide](docs/user-guide.md) ([på norsk](docs/bruksanvisning.md)).

## What it does

**Look**

- One wall with all your pictures by month, and a timeline to travel in. Thumbnails in their own shape, or all of them in squares of the same size. The file name or the caption can be shown under the pictures. Switch between *Locally* (this PC) and *Immich* at the top.
- Full screen, film strip, slide show, and zoom to an area, with a **100 %** button that jumps to the picture's own pixels, a small overview of where in the picture you are, and “16 of 19” that says which picture you are looking at.
- Video, also from old cameras: zoom in while it plays and drag to look around, with the same small overview, turn it the right way up, and click or press Space to pause. Animated GIF and WebP play too.
- A panel with date, place, camera, histogram, people, labels and caption. Click any of them to see the other pictures.
- “On this day” shows today's date in every year.
- Open pictures from Explorer in a window of their own that starts quickly, also from folders outside the library.

**Find**

- Immich's smart search on the server (“children on the beach”), and in captions and the text in the pictures. Narrow it by people, labels, place, camera, dates, rating and more. On the PC, hits while you type, anywhere or only in file names, folders, labels, captions or people, with * and ?, and between dates. The filters are about what is shown: a folder, an album, a person, or everything. Screenshots get a label and an entry of their own, and can be hidden from the views and from searches on the PC. The search field suggests people, albums, labels, folders and places while you type, and remembers your last eight searches. Content search finds local pictures by what is in them too (“beach”, “mountain”), in many languages and without sending anything anywhere. When it is on, an ordinary search shows them below the hits by name. Choose between three models, and tune how strict it is.
- **Text in pictures on the PC:** find receipts, signs, letters and notes by what is written in them, handwriting too. Turned on in the settings, and nothing is sent anywhere. Videos too, if you want, and a click takes you to the place in the video.
- By folder, album, label, person, place, camera, type and colour. Sort by date, name or size.
- Similar pictures, from a right-click: exact copies, other versions, those very much like it, and those with much the same in them.
- A map from OpenStreetMap with your pictures where they were taken. Open a picture and a small map of its place is shown under “About the picture”; click it to go to that place on the map.

**Edit**

- Crop, straighten, turn and mirror. Take away spots, scratches and red eyes. Write text, draw, and give the picture another shape without cropping. A pure turn of a JPEG on the PC redraws no pixel and keeps all its quality.
- Light, colour and 41 effects, with before and after side by side, for one picture or many at once. Rotate straight from the right-click menu. The original is kept.
- Collages of up to a hundred pictures as a mosaic, grid, pile or contact sheet, to save, print or use as wallpaper.
- Movies from your pictures: a GIF that plays everywhere, or a smaller MP4, with your own delay and size.
- Scans of old paper photos: a wizard picks the scanner, resolution and colour mode, scans the glass, finds every picture, straightens and cuts it out, turns it the right way up, and lets you look over the ones it was unsure about before saving each as its own file. The scan itself is kept as it is.
- Printing, with one to sixteen pictures on each page and a preview of every page.
- Face films: one person through the years, with the face in the same place while the pictures glide into each other. Saved as MP4.

**Organise**

- All the EXIF data in a picture, which you can change in JPEG and PNG on the PC without compressing the picture again.
- Stars, albums, captions, and labels in levels (`Holiday/Italy`). Labels from Picasa, Lightroom, digiKam and Windows are read from the files.
- People: faces are found on your own PC, also in videos, and those from Immich are shown too. Name, join and hide people, also right where their pictures are shown, choose their main picture, and see the pictures where several are together. Set how thoroughly faces are looked for in pictures and in videos.
- Correct when and where pictures were taken, one or many at a time, without changing the files.
- Rename many files and move them to other folders, with undo.
- Choose which folders to include by ticking them, and which of them to keep up to date.
- A backup of what you have done with local pictures: people and faces, albums, stars, labels and captions in one file, which can be brought back if you start over or get a new PC.
- Clean up duplicates, both those on the PC and those Immich has found, with the best picture suggested.

**Immich and export**

- Upload by dragging in files or folders. Pictures that are there already are not uploaded again, and labels, captions, places and dates come along.
- “Is it in Immich?” shows which pictures on the PC are missing on the server, and uploads them if you like.
- The locked folder in Immich, opened with your login and PIN code. Nothing from it is stored on the PC.
- A mark on the Immich button shows whether the server answers, and the side list how much storage is used.
- Drag pictures from the grid to a folder to save copies there, both from the PC and from Immich. While they download, the dialog shows how far it has come and how fast the bytes are coming.
- Export as JPEG, PNG, WebP or TIFF, in another size or with a largest file size, with or without the camera data and the place.

**The app itself**

- Works just as well without Immich: then there is nothing about Immich to see. Add a server in the settings when you want one.
- Finding faces, text and content goes on in the background, one after the other. You see how far it has come in the side list and on the button in the taskbar, and can pause it.
- A search field in the settings finds a setting while you type.
- A glass look in light and dark, with the colours of the pictures behind it. It can be turned off.
- The words follow the Windows text size, so everything grows when you make text bigger in Windows.
- English and Norwegian, and shortcuts for nearly everything.
- See how much space the app uses, for what and where, and clear the thumbnails if you like.
- Tells you when there is a new version, and updates itself if you like.

## What you can do with a picture

Click *Edit* while you look at a picture. The tools are on three tabs, and you see the result at once. *Save* puts the changes on the picture and keeps the original; *Save as copy* makes a new picture beside it.

| Basic | Crop |
| :---: | :---: |
| ![The basic tools](docs/rediger-enkelt.jpg) | ![Cropping a picture](docs/rediger-beskjaer.jpg) |
| Crop, turn, mirror and straighten. *Enhance* fixes contrast, colour and midtones in one click; automatic contrast and colour are there on their own too. Fill light brightens the shadows. | Drag the frame, freely or in a fixed shape. |

| Light | Effects |
| :---: | :---: |
| ![The tools for light and colour](docs/rediger-lys.jpg) | ![The effects](docs/rediger-effekter.jpg) |
| Highlights, shadows, brightness, contrast, gamma and colour temperature. | 41 effects, shown on your own picture, with a slider for the strength: from sepia, film grain, vignette, Lomo and HDR to pencil, neon, comic, tint, focal colour, and frames such as Polaroid and museum. Some have a colour you choose, or a place you click on. |

Undo and redo every step, or go back to the original. You can copy the light, colour and effect of one picture to many others.

Many of the effects work on videos too, while they play. The file is not changed:

![A video shown with an effect](docs/video-effekter.jpg)

Zoom in while a video plays, and drag to look around. The small overview shows where you are:

![Zoomed in on a video, with an overview in the corner](docs/video-zoom.jpg)

All the EXIF data in a picture can be seen, and changed in JPEG and PNG on the PC:

![The window with the EXIF data of a picture](docs/exif.jpg)

## Finding pictures

Type “beach”. Those with the word in the name, folder, label or text come first, and below them those with a beach in the picture:

![Local pictures found by name and by what is in them](docs/smartsok.jpg)

The search field suggests what is in your library, and remembers your last searches:

![Suggestions below the search field](docs/forslag.jpg)

| In Immich | On the PC |
| :---: | :---: |
| ![Searching in Immich with filters](docs/sok.jpg) | ![Searching in local files with filters](docs/lokalsok.jpg) |
| By content, narrowed by people, labels, place, camera, dates and stars. | In one kind of place, with * and ?, and between dates. |

Your pictures on a map:

![Pictures on a map](docs/kart.jpg)

## People

Faces are found on your own PC, and those who are in many pictures are gathered by themselves. Give them a name, and see all the pictures of each:

![Everyone with a name, and how many pictures they are in](docs/personer.jpg)

| ![The people in a picture, in the panel beside it](docs/ansikt.jpg) | ![Choosing who it is, with the one it looks like first](docs/hvem.jpg) |
| :---: | :---: |
| Who is in the picture, in the panel beside it. | Who is this? The one it looks like comes first. |

## Faces, content and text

All three are found on your own PC, and you choose the model and how thorough it is:

| People | Picture content | Text in pictures |
| :---: | :---: | :---: |
| ![The settings for people](docs/innstillinger.jpg) | ![The settings for picture content](docs/innstillinger-sok.jpg) | ![The settings for text in pictures](docs/innstillinger-tekst.jpg) |

## Folders, space and backup

Tick the folders you want. The settings show what the app keeps on the PC, and save what you have done with the pictures in a file:

| Folders | Local data | Backup |
| :---: | :---: | :---: |
| ![Choosing folders](docs/mapper.jpg) | ![What the app keeps on the PC](docs/innstillinger-data.jpg) | ![The settings for backup](docs/innstillinger-kopi.jpg) |

## Collages, movies and printing

Choose several pictures to put them together:

![Making a collage](docs/kollasj.jpg)

Make a movie from them too: a GIF that plays everywhere, or a smaller MP4. You choose how long each
picture shows and the size, and the movie is saved as a new file — the originals are never touched.

Old paper photos are scanned in a wizard: open **Photo scanning** from the three dots at the
top right, choose the scanner and its settings, put the photos on the glass and press **Scan**.
ImmiCasa finds every picture, straightens and cuts it out, and turns it the right way up. Look over
the pictures it was unsure about - drag the corners, turn the selected picture with the buttons
under the preview (or Ctrl+Left and Ctrl+Right), flip it, draw a frame for one that was missed -
and the preview follows **Include the white frame** and **Bring back the colours**, which makes
faded colours stronger in the copy, never in the scan. Then save them all as files of their own,
with a folder, a name and a date of your choice. The wizard then goes back to the glass with the
same scanner and settings, so you can scan batch after batch; it closes only when you cancel. A
sheet you scanned earlier can be opened instead. The scanner is reached through the scanner
support built into Windows, so no other program is needed.

![Reviewing the pictures found on the scanner glass](docs/skann.jpg)

Print pictures and collages, and see every page first:

![Printing four pictures on a page](docs/utskrift.jpg)

## Your pictures are safe

- The files on the PC are only changed when you save an edit or new EXIF data on the picture, and then the original is kept, so that you can bring it back. Labels, stars and captions are kept in the app's own database. If you choose to, captions and labels are written in the files as well, without compressing the picture again.
- The app starts **read-only** towards Immich. Click the padlock at the top when you want to change something there.
- Deleted pictures go to the Recycle Bin, in Windows or in Immich. When many go at once, a small window shows how far it has come and can be stopped, while pictures fall into a little bin.
- The API key is kept in Windows Credential Manager, never in a file. The password and PIN code for the locked folder are not kept at all.
- The app talks to your Immich server. When it starts it also asks GitHub whether there is a newer version. GitHub is only told which version you have, and you can turn it off in the settings. The map fetches its pieces from OpenStreetMap. When you turn on face recognition, a model and two libraries are downloaded once, from huggingface.co and pypi.org. Faces are found on your PC, and no picture is sent anywhere. The models (InsightFace) are for non-commercial use only. Content search and text in pictures work the same way in local files, with the models SigLIP2 and PP-OCRv6. *Show on map* opens a map site in your browser, with the place of that picture, only when you choose it.

## Getting started

Download `ImmiCasa.exe` from the [latest release](https://github.com/borgej/immicasa/releases/latest) and start it. It is one file for Windows, and needs neither Python nor installation. It is not code signed, so Windows may warn you the first time: choose **More info** and **Run anyway**. GitHub builds the file from this source, and each release says how to check that. Immich is optional; the app is made for version 4.

To run it from the source instead, you need Python 3.13:

```powershell
git clone https://github.com/borgej/immicasa.git
cd immicasa
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python main.py
```

At the first start you choose folders on the PC, and connect to Immich if you have a server, with the address of the server and an API key. You make the key in Immich, under your account settings. The easiest is to select all permissions; the app and the [user guide](docs/user-guide.md#settings) list the ones it uses. For pictures on the PC the app then asks whether you want to find people, contents and text in them, and downloads the models you say yes to.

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

The order may change, and there are no dates.

**Later**

- **Clearer video:** less noise and higher resolution for poor old videos, as an experiment.
- **Negatives and slides** on the scanner glass, and handwriting on the back of paper photos, when the hardware is tried.

**Ideas that are not decided**

- Edits that can be changed later, without a new file.

## Support ImmiCasa

ImmiCasa is free, and made by BJSolutions. If you like it, you can buy me a coffee:

[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/beejeey)

Found something wrong, or miss something? [Open an issue](https://github.com/borgej/immicasa/issues).

## Photographs

The pictures in the screenshots are everyday photos from [Flickr](https://www.flickr.com), found with [Openverse](https://openverse.org). Those who took them have given them to everyone ([CC0](https://creativecommons.org/publicdomain/zero/1.0/)). The names of the people are made up. Thank you!

## License

ImmiCasa is free of charge for you at home, and for schools, charities, public institutions and any other use that is not commercial. You may change it and share it on the same terms. **Commercial use is not allowed.** The terms are the [PolyForm Noncommercial License 1.0.0](LICENSE). Versions up to and including 0.56.6 were released under the MIT license, and still are.

ImmiCasa builds on what others have made, under their own licenses: [Qt for Python](https://doc.qt.io/qtforpython-6/) (LGPL), [FFmpeg](https://ffmpeg.org/) (LGPL), [Python](https://www.python.org/) and [HTTPX](https://www.python-httpx.org/). All of them, with the full texts, are in the app under **About ImmiCasa → Libraries and licenses**.

The models for faces, content and text are not in the app. They are fetched when you turn them on, and have their own terms. The face models from [InsightFace](https://github.com/deepinsight/insightface#license) are released for non-commercial research only.

ImmiCasa is not made by or connected to Immich or Google.
