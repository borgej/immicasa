"""Tuning values, all in one place."""

# Network (seconds)
CONNECT_TIMEOUT, READ_TIMEOUT, UPLOAD_TIMEOUT = 8, 30, 300
MAX_CONNECTIONS = 12
SEARCH_PAGE, SEARCH_LIMIT = 200, 1000
SEARCHES_KEPT = 8               # what was searched for lately, for the PC and for Immich
SUGGEST_LATELY, SUGGEST_NAMES, SUGGEST_ROW = 3, 6, 34     # below the search field while the user types: rows of each kind, and pixels
TYPING_PAUSE_MS = 180            # so long after the last letter the hits are found, for pictures on the PC
INSIDE_PAUSE_MS = 450            # and so long after them, those by what is in the pictures: half a word means something else
INSIDE = "inside"                # the name of the part with them
FILTER_PAGE, FILTER_LIMIT = 1000, 50_000      # everything from one place or camera

# Thumbnails
THUMB_WORKERS, THUMBS_IN_MEMORY, THUMB_RETRY_S = 8, 1500, 30
CELL_MIN, CELL_DEFAULT, CELL_MAX = 110, 190, 360      # height of a row of pictures

# Lightbox layout (pixels)
ROW_FIT = 1.25                  # rows keep their height by stretching or squeezing pictures up to this much
HEADER, GAP, MARGIN, SECTION_SPACE = 48, 6, 20, 18
TEXT_H = 20                     # the line with the file name or caption under a picture, when that is chosen
CARD, CARD_GAP, CARD_ABOVE = (240, 150), 8, 14      # the memories over «Denne dagen», and the room above them
RATIO_GUESS, RATIO_MIN, RATIO_MAX = 1.2, 0.45, 3.2      # guess: for months not loaded yet
HEAD = 40                       # height of the line with the page title
CHECK = 22                      # the round tick on a picture
SCREENS_AHEAD, SCREENS_BEHIND = 3, 0.5     # pictures fetched beyond what is seen, the way the wall is scrolled
ARRIVED_MS = 25                 # small pictures that arrive this close together are drawn together
SETTLE_MS = 60                  # scrolling must rest this long before anything is fetched

# Viewer
SIDE, FACT_WIDTH = 272, 208     # the panels on each side, and the text in them
FACE = 40                       # a face in the panel
READ_HIGH, READ_WIDEST = 48, 3200       # pixels: a line of text as the reader wants it, and the longest one
READ_SURE, READ_BOX = 0.2, 0.45         # how sure it must be of each point, and of the whole line, that something is written there
READ_GROW = 1.4                         # the finder marks the middle of the letters, so the frame is made this much larger
READ_LINES, READ_BATCH = 400, 6         # at most in a picture, and how many are read together
READ_LEAST = 0.3                        # less sure than this is not even kept
READ_SHOW, READ_SHOW_RANGE = 0.6, (30, 95)      # from here on it is used, and what the user may choose, in hundredths
READ_FILM_SHOW = 0.75                   # the same for videos: with so many pictures more is read that is not text
READ_FILM_GAP_S, READ_FILM_MOST = 5, 60 # a video is read this often, and at most in so many places
READ_GAP_RANGE, READ_PLACES_RANGE = (1, 30), (10, 600)
READ_NEXT = 20                          # files at a time, so that new pictures do not have to wait for all the videos
READ_FILM_TOLD = 12                     # lines shown beside the video
TOP_TIGHT, FIELD_LEAST, FIELD_USUAL = 1100, 120, 240       # a window narrower than this has no words on the button for a new version; the least width of the search field, and the least when there is room
WORK_GAP, WORK_SPACE, WORK_LINE, WORK_BUTTON = 20, 8, 4, 28     # between each kind of work at the top, inside one, its line, and the height of its button
WORK_ICON, WORK_ICON_MS, WORK_ICON_ROUND_S = 26, 50, 2.4    # the picture in front of the work: its side, and how it moves
TASKBAR_MS = 1000                       # between each look at how far the work has come, for the button on the taskbar
READ_TOLD = 400                         # letters shown beside the picture
FOLD = 120                             # longer picture writing stays behind a click, as one line
DAY_CELL = 36                   # pixels for each day in the calendar
FACE_LEAST = 0.01               # a smaller frame than this is a slip of the mouse
GAMMA_SHOWN = 0.5, 2.0          # limits of the display gamma
SAME_SHAPE = 0.02               # how much two sizes of one picture may differ in shape
AREA_LEAST = 8                  # a drag shorter than this many pixels is a click
WHEEL_ZOOM, BUTTON_ZOOM, MAX_ZOOM = 1.2, 1.3, 12.0
CROP_LEAST, CROP_GRIP = 0.03, 12
TILES_MS = 120                  # effect previews wait until the sliders rest
REDRAW_MS = 3000                # time the server gets to redraw an edited thumbnail

# Light and colour
BRIGHTNESS = 0.4                # a slider at 100 adds this much of the full range
CONTRAST_UP, CONTRAST_DOWN = 1.5, 0.7
FILL = 0.55                     # how strongly fill light lifts the shadows
HIGHLIGHTS, SHADOWS = 0.35, 0.35         # how far white comes down and black comes up at 100
WARMTH = 0.18                   # red up and blue down (or the other way) at 100
STRAIGHTEN = 10                 # degrees at 100
AUTO_COLOUR = 0.7               # how much of a colour cast "Auto farge" removes
ENHANCE_CLIP = 0.005            # share of the pixels that may become pure black or white
ENHANCE_BLACK, ENHANCE_WHITE = 0.15, 0.7    # never call anything brighter black, or darker white
ENHANCE_COLOUR = 0.35           # how much of a colour cast to remove; 1 would ruin sunsets
ENHANCE_MIDDLE, ENHANCE_BEND = 0.42, (0.75, 1.15)
GRAIN_ACROSS = 1600             # grains along the longest side
READABLE = {".jpg", ".jpeg", ".jpe", ".png", ".webp", ".gif", ".bmp"}      # originals Qt can open
PICKED = READABLE | {".heic", ".heif", ".avif", ".tif", ".tiff", ".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2",
                     ".raf", ".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".mts", ".3gp"}      # shown when choosing files
RAW = {".dng", ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".orf", ".rw2", ".raf", ".pef", ".srw", ".raw", ".rwl",
       ".gpr", ".3fr", ".fff", ".iiq", ".cap", ".x3f", ".erf", ".mef", ".mos", ".mrw", ".kdc", ".dcr"}     # also those that are not shown
SAMPLE = 200                    # pixels along the longest side when colours are counted
COPY_QUALITY = 95               # JPEG
REPLACED = {".jpg", ".jpeg", ".jpe", ".png"}    # files on the PC that can be saved over: written the way they were
ORIGINALS = ".immicasa-originals"       # beside the picture, and hidden. The search goes past names that begin with a dot
DRAWN_WAIT = 12                 # seconds Immich gets to draw a new picture before it is shown without waiting
HAND_TRIES = 3                  # looks at the old picture in Immich before it goes, until nothing more is said about it
MADE_BY = "BJSolutions"
COFFEE = "https://buymeacoffee.com/beejeey"
SOURCE = "https://github.com/borgej/immicasa"
TERMS = "https://polyformproject.org/licenses/noncommercial/1.0.0"
RELEASES = "https://api.github.com/repos/borgej/immicasa/releases/latest"
PROGRAM = "ImmiCasa.exe"         # the file in each release
UPDATE_WAIT = 8                 # seconds without an answer from GitHub
UPDATE_TRIES, UPDATE_PAUSE = 10, 0.3
UPDATE_LEFT = 24 * 3600         # seconds before a half download is taken for forgotten
PICK_HEIGHT, SEARCH_WIDTH, LOCAL_SEARCH_WIDTH = 132, 900, 800     # the lists of names in the search window, and the window itself
SETTINGS_WIDTH, SETTINGS_INDEX, SETTINGS_ROW = 800, 190, 38
FIELD_NAMES, TUNER_WORDS = (130, 180), 80       # the words before the fields, and after a slider
LOCKED_SIZE = 1100, 760
ABOUT_ICON = 72
ANSWER_SIGN = 16                # the ring or the sign before the words about a newer version
CREDITS_SIZE, CREDITS_LIST, CREDITS_ROW = (860, 620), 210, 28       # the window with licenses, and the names in it
FIRST_YEAR = 1800               # no picture is older
DIALOG_TEXT = 360               # how wide the words of a small question may be
DRAWN_ASK = .5                  # seconds between each time it is asked
DECODE_MB = 1024                # largest unpacked picture

# The line that shows that something is on its way: when it appears, the least time it stays, seconds per pass
BUSY_AFTER_MS, BUSY_LEAST_MS, BUSY_ROUND_S = 400, 500, 1.4

# Pictures on this PC
FILM_OPEN_MS, FILM_DRAW_MS = 4000, 1000         # how long to wait for a video to open, and then for its first picture
FILM_LOOK_MS = 50                               # between each look at whether it is worth waiting on
SEEK_STEP_MS = 5000                             # the arrow keys on the time line; Page Up and Page Down go four times as far
VIDEOS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".mts", ".3gp"}
HEAD_BYTES = 256 * 1024         # how much of a file is read to find date, camera and tags
SCAN_WORKERS, SCAN_BATCH = 4, 300       # threads reading files; files stored at a time
SCAN_TELL_S = 0.3               # how often the search says how far it has come
FACES_WAIT_MS = 3000            # after the library was opened, before the search for faces goes on
SCAN_SHOW_MS = 4000             # how often new pictures are shown while it goes on
SCAN_REST_S = 60                # coming back to the window searches again if it is longer ago than this
PIXELS_AT_ONCE = 2_000_000      # turned or given other light at a time, for the same reason
THUMB_READ_MAX = 80 * 1024 * 1024       # larger files are left to Windows when small pictures are drawn
THUMB_SIDE, THUMB_QUALITY = 400, 88     # pixels along the longest side; JPEG
PREVIEW_SIDE, FULL_SIDE = 2560, 16000   # for formats only Windows can draw

# Uploading
UPLOADS_AT_ONCE = 2
UPLOAD_WIDTH, UPLOAD_ROW, UPLOAD_ROWS = 380, 48, 5      # the panel: pixels, pixels, rows before it scrolls
UPLOAD_EDGE, UPLOAD_VIEWER = 16, 60     # distance from the window's edge; from the bottom beside a picture
UPLOAD_SHOWN_MS = 8000          # how long the panel stays when all went well

# Duplicates
DUP_CELL, DUP_PICTURE, DUP_GAP = 152, 114, 12           # pixels
SMALLER_COPY = 1.3              # times as many pixels, to be the original of a smaller copy
DUP_COMPARE = 6                 # pictures side by side in the large view
DUP_BATCH = 100                 # groups per request; the whole list is checked before each
EXPORT_QUALITY, EXPORT_BEST, EXPORT_LEAST, EXPORT_STEP = 90, 95, 50, 2     # of JPEG and WebP; the least before the picture is made smaller
EXPORT_SIDES = (4096, 2560, 1920, 1280)
EXPORT_LIMITS = (10_000_000, 5_000_000, 2_000_000, 1_000_000, 500_000, 200_000)        # bytes
EXPORT_WORDY = 0.5              # what the camera wrote is left out when it takes more than this part of the largest file
EXPORT_SAMPLES = 3              # pictures that are made to see how much they take up
EXPORT_WAIT_MS = 250            # after the last change, before they are made
EXPORT_WORDS, EXPORT_WIDTH = 92, 500
PORTRAIT = 36                   # pixels, the face before the name above the pictures
LOOSE_WAIT_S = 5                # for the library, when another window is writing in it
LOOSE_DAYS = 1                  # so old, what is left of a folder that was only looked at is thrown away
FACE_CUT_MS = 2500, 10_000       # when to ask Immich for the new face of a person: it is not cut out at once
DUP_BATCH_PC = 10                # and on the PC
TWIN_PLAIN = 12                 # a picture with less between its darkest and its lightest part says too little to be compared
TWIN_BREATH = 200               # after so many pictures the others get their turn
TWIN_PAIRS = 100                # so many copies of one file are looked at two by two
DUP_REGRET_MS = 6000            # how long the last clearing can be regretted before it is sent
MAP_TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"       # can be changed in settings.json: map_tiles and map_search
MAP_SEARCH = "https://nominatim.openstreetmap.org/search"
MAP_FRESH, MAP_KEEP = 7 * 86400, 60 * 86400     # seconds a piece of map is used without asking, and kept without being looked at
MAP_TIMEOUT, MAP_RETRY, MAP_WORKERS, MAP_IN_MEMORY, MAP_HITS = 15, 20, 2, 400, 6
MAP_LEAST, MAP_MOST, MAP_NEAR = 2, 19, 15       # zoom; the last one is for pictures that are all in one place
MAP_GROUP, MAP_PICTURE, MAP_STEP = 76, 56, 120  # pixels: how near pictures are shown as one, how large it is, and a step with the arrow keys
MAP_DARK, MAP_REST, MAP_SEARCH_WIDTH = 95, 60, 240      # how much it is dimmed (of 255), ms, pixels
MAP_ASK = 60                    # more pictures than this, and the whole timeline of Immich is read once instead of one by one
MAP_TILE = 256                  # the edge of a piece of map, in pixels
MAP_EXCERPT, MAP_EXCERPT_ZOOM = 116, 13   # the little map under «Om bildet»: its height in pixels, and how near it is drawn
DUP_LOOK_MS = 500               # what comes up next must have been on the screen this long
DUP_RETRY_MS = 3000
GLIDE_S = 0.07                  # the mouse wheel: about three times this until the page is at rest
TILES_BYTES = 96 * 1024 * 1024  # pictures kept ready in the size they are shown, some screens of them
DUP_SETTLE_MS = 60              # fetch this long after the scrolling began

# Slideshow
SLIDE_S, FADE_MS = 4, 700

TOAST_MS, REGRET_MS = 5000, 12_000        # the longer one when something can be undone
TRAY_GUARD_MS = 400             # the photo tray ignores the mouse this long after it appears
CLOSE_WAIT_MS = 5000            # how long closing waits for a change that is being sent
LABELS_LOOKED_UP = 50           # Immich is asked about each picture; for more, only new labels are put on
LABELS_RECENT = 8               # those used last come first
MENU_WIDTH = 240
OPENING_MS = 800                # the library on the PC opens faster than this, or the user is told what the app is doing
MIDDLE_LEAST = 690              # the pictures and what is above them, however wide the list beside them is drawn
WINDOW = (1360, 860)            # the first time, where the screen has room for it
WINDOW_FRAME = (16, 40)         # what Windows adds around it
WAYS_BACK = 10                  # places the back button of the mouse remembers
SAVE_TRIES = (0.02, 0.05, 0.1)  # seconds between the attempts when another program has the settings file open
AHEAD_BYTES, AHEAD_WORKERS = 400 << 20, 2      # pictures ready beside the open one
FULL_EDGE, FULL_LOOK_MS, FULL_REST_S, FULL_SLIDE_MS = 48, 50, 2.0, 140     # full screen: what slides in at the edges
MOVING = {".gif", ".webp"}      # may be animations
MOVING_MOST = 60 << 20
BAR_LEAST = 420                 # below it the buttons for zoom are left out of the bar under the picture
BAR_ROOM, SEEK_LEAST = 800, 120 # below it there are fewer words in the bar
CAPTION_LINES = 6               # as tall as the field grows; the rest scrolls
STEP_ICON, STEP_WIDTH, STEP_TIGHT = 20, 64, 36          # the arrows to the next picture, and where there is little room
ZOOM_STEPS, ZOOM_WIDTH = 200, 120             # the slider for zoom, and its width
VIDEO_ROOM, VIDEO_ZOOM = 1080, 910      # what the bar below a video needs for the words and the button for slides, and for the zoom slider
VOLUME_WIDTH, VOLUME_STEP, SAVE_SOON_MS = 96, 5, 400
CHOSEN_FRAME, CHOSEN_TINT = 4, 50        # pixels; how strong, of 255
CHOSEN_LEAST, CHOSEN_MOST, CHOSEN_FEW = 110, 420, 200      # pixels; more pictures than this are asked for in pages
GLASS_REST_MS = 120             # the glass around a picture takes its colours when the sliders have rested this long
TOOLS_LEAST, FACTS_LEAST = 200, 160     # heights
# The same picture elsewhere (core/alike.py). How different two may be is in shades of grey, from 0 to 255, on average.
MISSING, ELSE = "missing:", "sent:"              # begins the name of a part with files that Immich does not have, and of the others
PRESENT_ASK = 1000                             # so many files Immich is asked about at a time
ALIKE_SAME, ALIKE_LIKE, ALIKE_CODE = 2.0, 9.0, 14.0
ALIKE_SHAPE, ALIKE_MS = 0.03, 1500      # how different their shape and length may be
ALIKE_MOST, ALIKE_LOOK_AT = 60, 200     # so many that are only like it are shown, and so many are looked at in Immich
ALIKE_BATCH, ALIKE_WORKERS, ALIKE_KEPT = 96, 6, 100_000
GREY_GAIN, GREY_REACH = (0.4, 2.5), 0.004       # how much a channel may be changed; how far around the click, of the longest side
GREY_DARK = 20                  # a darker place says nothing about the colour of the light
SPLIT_GAP = 8                   # pixels between before and after
COLLAGE_MIDDLE = 0.5            # of the width and height, for the large picture
COLLAGE_EMPTY = 0.6             # how much an empty cell counts against a grid
COLLAGE_PILE, COLLAGE_PILE_MOST = 1.1, 1.15     # in a pile: the area of a picture, and the most of its width and height, in those of its part of the sheet
COLLAGE_PILE_SHEET, COLLAGE_PILE_OUT = 0.94, 0.005       # the most of the sheet for one, and how far a corner may be over the edge, in sheets
COLLAGE_OFF, COLLAGE_TILT = 0.05, 6     # how far off its place one may be, in parts, and how much it may lean, in degrees
COLLAGE_GAP, COLLAGE_GAP_MOST = 12, 60  # between the pictures, in thousandths of the shorter side
COLLAGE_EDGE, COLLAGE_SHADOW, COLLAGE_NAMES = 0.045, 0.012, 0.032       # the white edge of a print, the shadow, and the height of a name
COLLAGE_SIDE = 4096             # pixels, the longest side of what is saved
COLLAGE_MOST, COLLAGE_SMALL = 100, 640  # pictures in one, and how large they are in the window
COLLAGE_BOARD, COLLAGE_WINDOW, COLLAGE_CHOICES, COLLAGE_LEAST = (480, 320), (1280, 800), 284, 160       # and the least height of the choices
# Zoomed in: a small picture of all of it in the corner
OVERVIEW_SIDE, OVERVIEW_LEAST, OVERVIEW_EDGE = 170, 28, 14     # its longest side, its shortest, and how far from the corner
OVERVIEW_BAR = 96               # in full screen a bar comes up from below
OVERVIEW_ROOM = 340             # with less room than this it would only be in the way
CRISP_FROM = 2.0                # points on the screen for each in the picture, before they are shown as squares
# A face film
FACEFILM_RATE, FACEFILM_WAIT_S = 30, 20         # pictures a second, and how long Windows may take over one of them
FACEFILM_FADE = 0.5             # of the time a picture has, for gliding into the next
FACEFILM_HEIGHT = 0.45          # how far down the middle of the face is
FACEFILM_SIZE, FACEFILM_SIZE_RANGE = 38, (20, 70)       # of the face, in hundredths of the shorter side
FACEFILM_EACH, FACEFILM_EACH_RANGE = 10, (3, 40)        # tenths of a second for each picture
FACEFILM_LEAST = 70             # pixels: a smaller face is only a blur
FACEFILM_MANY, FACEFILM_MANY_FIRST, FACEFILM_MOST = (25, 50, 100, 200), 1, 400  # pictures to choose between, the first choice, and the most
FACEFILM_SMALL, FACEFILM_TELL_MS = 900, 250     # the pictures in the window, and how often new ones are let in
FACEFILM_TEXT, FACEFILM_SHADE = 0.04, 0x50000000        # the height of the date, and what dims the picture behind
# A GIF or MP4 of several pictures
ANIM_SIZES = (640, 960, 1280)               # the longest side of the pictures, in pixels
ANIM_EACH, ANIM_EACH_RANGE = 10, (3, 40)    # tenths of a second for each picture, and the range
ANIM_MOST = 40                              # the most pictures in one GIF or MP4
# Old paper photos on the scanner glass
SCAN_SIDE = 560                             # the longest side of the copy that is examined
SCAN_DIFF = 42                              # how far a pixel must be from the glass, 0–255, to be a photo
SCAN_MIN_SHARE = 0.004                      # the least a find may be of the whole scan
SCAN_FILL = 0.70                            # how much of its own rectangle a photo must fill
SCAN_SKY = 14                               # the brightness between top and bottom that says which way up
SCAN_TOUCH = 3                              # pixels from the edge: a find that close is marked «Se over»
SCAN_FRAME = 0.03                          # of the short side: how far out «Ta med hvit ramme» reaches
SCAN_DPI = (150, 200, 300, 600)            # the scan resolutions offered in the wizard
SCAN_DPI_USUAL = 300
SCAN_COLOUR_USUAL = "color"
SCAN_LIST_S = 20                           # how long Windows gets to list the scanners
SCAN_TIMEOUT_S = 900                       # how long one scan may take before it is given up
PRINT_MARGIN, PRINT_MARGIN_MOST, PRINT_GAP = 10, 40, 4       # millimetres: around the pictures, and between them
LOG_MOST, LOG_TELL_S = 200_000, 60       # characters in the log of mistakes, and seconds between each time the user is told
TRASH_STEP, TRASH_TOLD = 100, 30        # files between each time the library is brought up to date, and from how many it is shown how far it has come
THUMBS_SWEEP_DAYS, THUMBS_DISK = 7, 8_000_000_000       # how often old thumbnails are cleared away, and the most bytes that are kept
DIALOG_MARGINS = 28, 24, 28, 22
ANIM_WIDTH = 420
FIRST_WIDTH = 560               # the question at the first start
COLLAGE_PRINTED = 1600          # pixels, a collage as it is seen before it is printed
PRINT_PDF = "Microsoft Print to PDF"     # the same name in all languages
PRINT_WINDOW, PRINT_WAIT_MS = (1100, 800), 60
PRINT_COPIES, PRINT_COPIES_WIDTH = 99, 56
PRINT_KEPT = 48                 # small pictures in memory on each side of the page that is seen
COLLAGE_LONG = 3.0              # the longest shape a picture counts as
SHEET_MOST = 300_000_000        # pixels: a long panorama on a square sheet would take all the memory
SHEET_SAME = 0.005              # how near a picture must be to the shape to have it already
SHEET_BLUR, SHEET_DARK, SHEET_SMALL = 0.05, 70, 320      # the picture behind: how blurred, how dark (of 255), and the size it is made in
DRAW_LEAST, DRAW_MOST, DRAW_SIZE = 1, 40, 6     # thousandths of the longest side
DRAW_STEP, DRAW_SHORT = 0.0015, 0.008   # how far the mouse goes before the next point, and how long a line must be to be one
MARKER, MARKER_WIDE = 0.4, 4    # how much of it that covers, and how much wider it is than the pen
ARROW_HEAD, ARROW_ANGLE = 5, 32 # in widths of the line, and degrees to each side
SETUPS_KEPT, SETUP_NAME = 40, 40  # saved set-ups of light and effect, and how long their names can be
SHAPES_KEPT = 8                 # own shapes for cropping; the oldest gives way
MEND_AWAY, MEND_WAYS = (2.2, 3.5), 12   # where to look for what can cover a spot: so many sizes of it away, in so many directions
MEND_LEAST, MEND_MOST, MEND_SIZE = 4, 80, 20     # thousandths of the longest side
TEXT_FONTS = ("Segoe UI", "Arial", "Georgia", "Times New Roman", "Impact", "Comic Sans MS", "Segoe Print", "Segoe Script", "Courier New")
TEXT_LEAST, TEXT_MOST, TEXT_SIZE = 12, 250, 60  # thousandths of the longest side
TEXT_FAINT = 10                 # percent, the least of it that can be seen
TEXT_PLACE = (0.5, 0.85)        # where a new text begins, in the picture as it is seen
TEXT_ROOM = 0.92                # of the width of the picture, before a line is broken
TEXT_AIR, TEXT_LINE, TEXT_BOX = 0.35, 0.09, 0.6     # around the words and the width of the outline, in heights of the letters; how dark the background is
TOOLS_ROOM = 90                 # for the tools themselves, between the tabs and the buttons
BOTH_ROOM = 1100                # width of the window for the tools on the left and the facts on the right. Below it the facts give way
FILM_MOST = 13                  # pictures in the strip above the open one
KIND_PAGE = 1000                # Immich gives no more at a time
NAMES_KEPT = 200_000            # file names whose place in the alphabet is remembered
DETAIL_WAIT_MS = 400            # a picture is looked at this long before all of it is fetched
LIST_ROWS = 18                  # rows in a list under a combo box before it scrolls
TRAY_AIR = 18                  # between the small pictures, what is said about them and the buttons at the bottom
NAME_FIELD = 120, 320, 44       # pixels: the narrowest, the widest, and what it has beside the name
TITLE_ROOM = 200                # the title above the pictures gets this much before the buttons get their words
HINT_ROOM = 28                  # pixels the search field keeps for its frame and margins, away from the hint
LABELS_SHOWN = 300              # rows in the dialog; typing finds the rest
DATE_EDIT_BYTES, DATE_EDIT_SHARE = 8192, 0.01       # how much a file may change in size when only its date is corrected

# Colours of a picture (core/colours.py). Shares are from 0 to 1.
COLOUR_SOLID = 128              # of 255: what is more see-through than this has no colour of its own
COLOUR_POINTS = 20, 15          # points across and down that are looked at
COLOUR_CODE_POINTS = 6, 4       # the same in the small code Immich sends with each picture, which has no more details
COLOUR_TURN_S, COLOUR_REST_S = .002, .001       # work and rest in turns, so that the window does not stutter
COLOUR_WORKERS, COLOUR_BATCH = 3, 60            # pictures at the same time, and how many are stored together
COLOUR_TELL_S = 1.5             # how often the numbers grow while the pictures are looked at
COLOUR_DOTS = {"red": "#e0382f", "orange": "#f28a1e", "yellow": "#f5cf2e", "green": "#3fa64b", "blue": "#2f78dc", "purple": "#8a4fd0",
               "pink": "#f08fb8", "brown": "#8a5a36", "black": "#151515", "white": "#ffffff", "grey": "#8c8c8c", "mono": "#ffffff"}
COLOUR_LIST = 230              # how wide the list of colours is, with a number at the right
COLOUR_LOADERS = 4              # months asked for at the same time when Immich's pictures are gone through
COLOURS_KEPT = 200_000          # answers remembered for pictures in Immich
COLOUR_BLACK, COLOUR_WHITE, COLOUR_GREY, COLOUR_FAINT = .16, .82, .12, .09
# where each colour ends on the circle, in degrees
COLOUR_ENDS = ((14, "red"), (42, "orange"), (68, "yellow"), (165, "green"), (255, "blue"), (290, "purple"), (338, "pink"), (361, "red"))
COLOUR_PINK = .55, .75          # red paler than the first and lighter than the second is pink
COLOUR_BROWN_LIGHT, COLOUR_RED_FULL = .62, .6   # darker than the first is brown, but a red as full as the second stays red
COLOUR_SKIN_FULL = .45          # orange paler than this is brown: skin, sand, wood
COLOUR_MOSTLY = .6              # a black-and-white picture with more than this of black or white is also called that
COLOUR_LEAST, COLOUR_LEAST_PLAIN = .12, .35     # how much of the picture a colour must fill; more for black, white and grey
COLOUR_TINT = 4                 # below this mean difference between red, green and blue (0–255) it is a black-and-white picture

# Many pictures at once
BATCH_WORKERS = 3               # pictures being changed at the same time
BATCH_PIXELS = 75_000_000       # and at most so many pixels in all of them: each takes up to 28 bytes of memory while it is changed
BATCH_GIVE_UP = 3               # pictures in a row the server did not answer about, before the rest are left alone
SAMPLES, SAMPLE_SIDE, SAMPLE_GAP = 4, 132, 8         # how many are shown first, and their size in pixels
SAMPLE_LEAST = 64               # their size on a low screen
TITLE_BAR = 40                  # pixels above a dialog that Windows draws itself
CARRIED_WIDTH = 300             # most pixels for the name of the picture an edit was copied from
BATCH_WORDS = 92                # pixels for what stands before the samples and the choices
LOOK_ICON = 32                  # width of the small picture beside each effect in the list
NAMES_SHOWN, RENAME_WIDTH = 5, 460
NAME_MOST = 200                 # letters in a name; Windows allows 255 with the date, the number and the ending
NAME_TRIES = 50                 # copies made at the same time may want the same name
RENAME_WAITS = .05, .2, .5      # seconds between the tries when somebody is reading the file, as when its small picture is made

# Faces on the PC
FACE_SURE = 0.6                 # how sure the finder must be that it is a face
FACE_SMALL = 24                 # the fewest pixels across one, in a picture of FACE_SIDE
FACE_SIDE = 1440                # pictures are looked at in this size
FACE_SAME = 0.5                 # likeness of two faces: from here on it is the same person
FACE_HINT = 0.35                # and from here on it is worth suggesting
FACE_HINTS = 3                  # so many are marked as alike at most. The others only come in order
FACE_ASKED = 50                 # faces of someone without a name that are compared with everyone, at most
FACE_GROUP = 3                  # so many alike become a person without a name
FACE_ROOM = 1.4                 # a face is shown with this much around it
FACE_OVERLAP = 0.4              # two frames in one picture are the same face when they share this much
WORDS_ROOM = 65536                          # bytes. A file may have grown this much by a caption and labels, and still be the same picture
FACE_SURELY = 0.8                           # so much of the two frames is the same that it is the same face
FACE_FILM_GAP_S, FACE_FILM_MOST = 3, 40        # a video is looked at this often, and at most in so many places
# What the user can set, as (least, most) in the units of the slider
FACE_SURE_RANGE, FACE_SMALL_RANGE = (30, 90), (12, 120)         # hundredths, and pixels
FACE_GAP_RANGE, FACE_PLACES_RANGE = (1, 10), (20, 600)          # seconds between the places in a video, and how many at most
FACE_SAME_RANGE, FACE_GROUP_RANGE = (35, 70), (2, 10)           # hundredths, and pictures
CONTACT_MS, CONTACT_WAIT_S = 60_000, 5   # how often the server is asked whether it is there, and how long it may take
FACE_FILM_PART = 4              # places at a time, so that small pictures of videos do not have to wait long
FILM_NEAR_MS = 1000             # a picture further from the place than this belongs to another one
FILM_JUMP_MS = 2500             # how long to wait for the picture from another place in a video
FILM_FACES_KEPT = 512           # small pictures of persons from videos, in memory
FACE_AIR = 0.5                  # put around a face Immich has cut out: without it the finder sees nothing
FACE_KEPT_SIDE = 192            # the picture of a person from Immich, kept here
FACE_TRY = 200                  # pictures that are looked through before the user is asked about the rest
SEEN_AGAIN_S = 20               # how often what is left is counted while the search by content waits
FACE_AGAIN = 8                  # pictures of each person that another model reads first, to know them
FACE_AHEAD = 4                  # pictures that are drawn before they are needed
FACE_SORT_EVERY = 200           # faces are compared with each other after so many pictures, and then more and more seldom
FACE_THREADS = 4                # at most, and never more than a third of the processor
DRAG_SIDE, DRAG_BADGE = 112, 22 # the picture that follows the mouse, and the number on it
DRAG_CHECKED = 200              # with more files than this, nobody looks whether each of them is still there
DRAG_KEPT_S = 12 * 3600         # how long files from Immich that were dropped stay in the temporary folder: Windows may still be copying
LOOK_USUAL = "siglip2-b16"      # smart search: the model that is used until the user chooses another
LOOKS = {                       # what each model is given and answers: (the size of a picture, the least a hit fits the words, and what is to be added
    "siglip2-b32": (256, 0.039, -0.055, 0.0),   # to LOOK_NEAR and LOOK_LIKE for as many hits as with the usual one). Measured on 600 pictures and 28 words
    LOOK_USUAL: (224, 0.055, 0.0, 0.0),
    "siglip2-l16": (256, 0.0425, -0.08, 0.0)}
LOOK_NEAR, LOOK_NEAR_RANGE = 0.62, (40, 90)     # a hit fits at least this much of how well the best one does; and in hundredths what may be chosen
LOOK_STRICT = 0.35              # so much nearer to the best one when the best are not to come first
LOOK_MOST, LOOK_MOST_RANGE = 10, (1, 50)        # hits, in hundreds
LIKE_SERVER = 24                # Immich does not say how alike they are, so only the nearest
LOOK_LIKE, LOOK_LIKE_RANGE, LIKE_MOST = 0.78, (60, 95), 100         # two pictures with much the same in them; measured on 42 000: 0.53 for any two, 0.88 within the same minute
LOOK_IDLE_S, LOOK_WORDS_S = 180, 180    # the other process is closed after so long, and forgets the words while it only looks at pictures
SHOT_FOLDERS = 104                              # the height of the list of folders with screenshots in the settings
SIGN_GAP = 8                                    # between the icon and the words on a button in a dialog
EXIF_WINDOW, EXIF_NAMES, EXIF_ROW = (720, 680), 260, 28      # the window with all the Exif, its first column, and a line in it
FACE_IDLE_S = 60                # the other process is closed after so long without work
