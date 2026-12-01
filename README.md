# sarau

*[Leia em português](README.pt-BR.md)*

A terminal music player written in Python with curses, using [mpv](https://mpv.io) to play.
It plays the songs in a folder and organizes everything by artist and album on its own. It also shows the album
cover and synced lyrics, and downloads songs with [yt-dlp](https://github.com/yt-dlp/yt-dlp).

![sarau playing a song, with the album cover, synced lyrics, audio bars and the queue](docs/screenshot-queue.png)

<sub>The music in the screenshot is freely licensed — see [Screenshot credits](#screenshot-credits).</sub>

## Features

- **Queue, playlists, artists and albums.** You create your own playlists. Artists and albums are built from the
  files' tags or from [MusicBrainz](https://musicbrainz.org), and albums play in disc order.
- **Album covers.** In Konsole, kitty, WezTerm and Ghostty the cover is shown as a real image. In other terminals
  and in tmux it's drawn with characters. Covers come from the [Cover Art Archive](https://coverartarchive.org).
- **Lyrics** from [LRCLIB](https://lrclib.net), karaoke style when the lyrics have timing. You can write them,
  shift their timing and sync them by hand.
- **Audio bars** that follow the music, from bass to treble.
- **Animations in place of the queue** (`V`) that follow the song itself, its bands and its beats, drawn in
  halftone dots (`e` changes the effect, `F` shows it in full screen).
- **Picks up where you left off.** sarau remembers each queue's order (shuffled too) and the song and second
  you were at. When you open it again, that queue is there, paused at the same moment, ready to continue. Going
  back to a queue while sarau is open also continues where it stopped (`-a` starts a new shuffle instead).
- **Listening stats:** the Stats tab shows how many hours you've spent listening (all time, per year and per month,
  past ones too) and your most listened songs, artists and albums in each period. Bars show a retrospective,
  year by year or month by month: `p` switches between all time, year and month, and `[`/`]` go back and forward. Only the time a song is actually playing counts (pauses and skipping ahead don't).
- **Media controls:** the media keys, your wireless headphones' buttons and the media player in the taskbar and on
  the lock screen (with the album cover) control sarau, like any other music player.
- **Downloads** (from YouTube, with yt-dlp): one song at a time, or a whole album. For a whole album, only the songs you don't have
  yet are downloaded.
- **Export and import song lists** as text, to take your songs and playlists to another computer.
- **Backup of everything** in a single file (playlists, stats, lyrics, covers, where each queue stopped and,
  if you want, the songs themselves), to restore on another computer.
- **Commands without closing sarau:** press `:` and type `export`, `import`, `backup`, `restore` or `lang`, the
  same as on the command line (see [Commands inside sarau](#commands-inside-sarau)).
- Filtering, selecting many songs at once, deleting to the trash, mouse support.
- **Interface in English or Portuguese**, and other languages can be added (see [Languages](#languages)).

## Installation

Works on any Linux with Python 3.9 or newer.

```sh
git clone https://github.com/VictorVinicius2004/sarau.git
cd sarau
./install.sh
```

`install.sh` detects your package manager (pacman, apt, dnf, zypper, xbps, apk or emerge) and asks before
installing the dependencies with `sudo`. Then it copies `sarau` to `~/.local/bin`, which needs no root. On Debian
and Ubuntu the repositories' yt-dlp is usually too old for today's YouTube, so the installer offers to download the
official build to `~/.local/bin`. sarau itself keeps that build up to date when YouTube changes.

| Option | What it does |
|---|---|
| `--link` | creates a link instead of a copy (for people who edit the code and update with `git pull`) |
| `--no-deps` | only installs `sarau` |
| `--dry-run` | shows what it would do, without changing anything |
| `-y` | doesn't ask anything |
| `--uninstall` | removes only the `sarau` command (to remove its data too, see [Uninstalling](#uninstalling)) |

### Dependencies

| Program | What for | Required? |
|---|---|---|
| **mpv** | playing the songs | yes |
| **ffmpeg** (ffprobe) | song durations, audio bars and animations | no |
| **yt-dlp** | downloading from YouTube | no |
| **Pillow** | album covers | no |
| **numpy** | audio bars and animations | no |
| **dbus-python** and **PyGObject** | media keys, headphone buttons, taskbar and lock screen controls | no |

Without an optional program, only the feature that needs it is turned off.

To install them by hand on Arch Linux:

```sh
sudo pacman -S mpv ffmpeg yt-dlp python-pillow python-numpy python-dbus python-gobject
```

## Quick start

1. **Install it** (see above) and open a terminal.
2. **Run `sarau`.** The first time, it asks where your music folder is. Press Enter to use the suggested one, or
   type another path.
3. **Get some music.** If the folder already has songs, they show up right away, organized by artist and album.
   If it's empty, sarau opens on the Download tab: press `/` to search for a song, or `A` to download a whole album,
   and press Enter on a result.
4. **Play.** On the Playlists, Artists or Albums tab, choose with `↑`/`↓` and press Enter. `space` pauses, `n` and
   `p` go to the next and previous song.
5. **Make a playlist.** In the queue, mark songs with `m` and press `a` to add them to a new or existing playlist.
6. **See the lyrics.** Press `l` while a song plays. If it has no lyrics yet, press `b` to search for them.
7. **Need help?** Press `?` on any tab to see all its shortcuts. `q` quits.

## First run

sarau has no fixed music folder. The first time you open it, it asks which folder to use (it suggests your
system's music folder, such as `~/Music`; press Enter to accept it or type another path). The folder is created if
it doesn't exist, and the choice is saved.

You don't need any songs to start: with an empty folder, sarau opens on the Download tab, where you can search for a
song (`/`) or download a whole album (`A`). You can also fill it from a list with `sarau --import FILE`.

To choose or change the music folder from the command line:

```sh
sarau --music-dir ~/Music   # sets the default folder (it is remembered) and opens sarau
sarau ~/OtherFolder         # uses another folder only this time
```

If you pass a folder before choosing any default, that folder becomes the default.

## Usage

```sh
sarau                       # opens your music folder where you left off, paused (the first time, on the Playlists tab)
sarau ~/OtherFolder         # another folder, only this time
sarau -f "My playlist"      # starts playing a playlist
sarau -b "josh wood"        # only one artist (part of the name is enough)
sarau -l "the slip"         # only one album
sarau -a                    # shuffle mode
```

Inside the program, press **`?`** to see every shortcut of the current tab. The main ones:

| Key | What it does |
|---|---|
| `Tab` / `Shift+Tab` | switches tab (Queue, Playlists, Artists, Albums, Stats, Download) |
| `Enter` | plays the selected song, playlist, artist or album |
| `space`, `n`, `p` | pause, next, previous |
| `/` | filters the queue |
| `m` / `M` | marks one song / all visible songs |
| `a` | adds the marked songs to a playlist |
| `a` (on the Playlists, Artists or Albums tab) | adds the playlist, artist or album to the end of the queue, without changing any playlist |
| `x` | removes the song from the playlist (songs marked `+`, only added to the queue, just leave the queue) |
| `Del` | sends the marked songs to the trash |
| `l`, `b`, `t` | shows the lyrics, searches for lyrics, syncs them by hand |
| `y` | searches YouTube for a song |
| `A` (on the Download tab) | downloads a whole album |
| `:` | types a command: export, import, backup, restore… (see below) |
| `q` | quits |

### Export and import

```sh
sarau --export all -o songs.txt            # every song
sarau --export "My playlist" -o list.txt   # a playlist, an album or an artist
sarau --import songs.txt                   # downloads the missing songs and creates or completes the playlists
sarau --export "My playlist" -o study --with-songs   # a folder "study" with study.txt and the music files
```

By default the export is only the text file. With `--with-songs` it is a folder holding the list and a copy of each
song's file (exporting again into the same folder only copies what changed). Importing that list, on this or
another computer, copies the songs from the folder instead of downloading them; the ones that aren't there are
downloaded as usual.

The file has one song per line. The album and the duration are optional, so you can write a list by hand:

```
# playlist: Free Music
Nine Inch Nails - The Slip - Discipline [4:19]
Brad Sucks - Making Me Nervous
```

The lines after `# playlist: Name` go to that playlist. Other lines starting with `#` are ignored.
With sarau open, import inside it with `:import FILE` (see [Commands inside sarau](#commands-inside-sarau)).

### Backup

```sh
sarau --backup                             # everything sarau saved, in sarau-backup-DATE.tar.gz
sarau --backup ~/backup.tar --with-songs   # the music files too (the file gets as big as the folder)
sarau --restore ~/backup.tar               # puts it all back into the default music folder
```

The backup has the playlists, the song order, each song's artist and album, the listening stats, where each queue
stopped, the lyrics and the covers. With `--with-songs`, it also has the music files.

`--restore` needs a default music folder. On a new computer, choose it first with `sarau --music-dir FOLDER`.
Nothing that's already there is overwritten: songs and lyrics that already exist stay as they are, playlists with
the same name get the missing songs, and the stats are merged (restoring the same backup twice doesn't count
anything twice). A backup without the songs only finds them if they're in the folder with the same names.
For the ones that aren't, sarau offers to download them from YouTube (with yt-dlp): each one goes to the path it
had, as `.mp3`, and goes back into its playlists, in the same place, with its artist, album and lyrics.
With sarau open, restore inside it with `:restore FILE`.

### Commands inside sarau

You don't need to close sarau to export, import, back up or restore. Press `:` on any tab and type the command,
as you would on the command line:

```
:export all -o songs.txt          every song (or a playlist, an album or an artist)
:export My playlist -o list.txt   quotes are optional
:export My playlist --with-songs  a folder with the list and the music files
:import songs.txt                 the missing songs join the Download queue, the playlists fill in as they arrive
:backup ~/backup.tar --with-songs
:restore ~/backup.tar             into the open music folder
:lang pt                          the language for the next time sarau opens
:help                             lists the commands
```

`Tab` completes the command and the file names, and `Esc` cancels. Relative paths start at the folder you opened
sarau from. Backup and restore run in the background, so the music keeps playing, and the result shows up in a
window when they finish. Inside sarau, `:backup` also has what was only in memory (where the queue is now and the
latest stats), and `:restore` goes straight into the open sarau: the restored playlists and songs show up right
away. Without `-o`, `:export` saves to `NAME.txt` (or, with `--with-songs`, to the folder `NAME`).

## Languages

The interface is in English. To change it, run once:

```sh
sarau --lang pt       # Portuguese (Brazil)
sarau --lang en       # back to English
sarau --lang list     # shows the installed languages
```

The choice is saved in `~/.config/sarau/config.json`. The `SARAU_LANG` environment variable also works
(e.g. `SARAU_LANG=pt sarau`).

### Adding a language

Translations are JSON files in the [`lang/`](lang/) folder, one per language, named after the language code
(`es.json`, `fr.json`, `de_DE.json`…). To create one:

1. Copy `lang/pt_BR.json` to `lang/<code>.json`.
2. Translate the **values** (on the right). The keys (on the left) are the English texts of the program and must
   stay as they are.
3. Keep the `{names}` between braces exactly as they are: they are filled in by the program, and in the help texts
   they are the keys (`{Enter}`, `{space}`…).
4. Plurals are `["singular", "plural"]`. The `"."` entry is the decimal separator and `"y"` is the first letter of
   "yes" in your language (`y` always works too).
5. Test it with `sarau --lang <code>`. Missing texts just show up in English.

sarau looks for translations next to the program, in `~/.local/share/sarau/lang/` and in
`/usr/share/sarau/lang/`. `install.sh` copies the `lang/` folder to `~/.local/share/sarau/lang/`.

## Uninstalling

```sh
sarau --uninstall --dry-run   # shows what would be deleted, without deleting anything
sarau --uninstall             # removes sarau and everything it created (asks before deleting)
```

`--uninstall` removes the `sarau` command, its translations, the playlists, the saved lyrics, the album covers and
the settings. **Your music files are never deleted.** If you run it from a `git clone`, the source code folder stays
too. To keep parts of it:

| Option | What it keeps |
|---|---|
| `--keep-playlists` | the playlists, the song order and the artist/album of each song |
| `--keep-lyrics` | the saved lyrics |
| `--keep-covers` | the downloaded album covers |
| `--keep-settings` | the language and the music folder |
| `--keep-program` | the `sarau` command itself (to only reset its data) |

yt-dlp is a separate program, so it stays unless you add `--remove-yt-dlp` (this only removes the one in
`~/.local/bin`, never a system package). The programs installed by your package manager (mpv, ffmpeg…) are not
touched. `-y` skips the confirmation.

## Where the data lives

Playlists, each song's artist and album, listening stats (`stats.json`), lyrics and covers are kept in `~/.local/share/sarau/` (or
`$XDG_DATA_HOME/sarau/`). Song files are renamed to `Artist - Album - Song.mp3`.

The music folder and the language are saved in `~/.config/sarau/config.json`. To change the music folder, use
`sarau --music-dir FOLDER`.

## Development

The tests use only Python's standard library and never touch your real data or the internet:

```sh
python3 -m unittest discover -s tests
```

## Disclaimer

sarau doesn't host or distribute any music. To download, it uses yt-dlp, a separate program. Downloading content
from YouTube may go against the site's terms of service and against copyright. Only download content you have the
right to download. Whoever uses it is responsible for how it's used.

## Screenshot credits

The screenshot shows freely licensed music, from the [Internet Archive](https://archive.org):

- Nine Inch Nails — *The Slip* ([CC BY-NC-SA 3.0 US](https://creativecommons.org/licenses/by-nc-sa/3.0/us/))
- Josh Woodward — *The Wake* ([CC BY 3.0](https://creativecommons.org/licenses/by/3.0/))
- Kimiko Ishizaka — *The Open Goldberg Variations* ([CC0](https://creativecommons.org/publicdomain/zero/1.0/))
- Brad Sucks — *Out of It* ([CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/))

## How it was made

sarau was developed with [Claude](https://claude.ai), Anthropic's AI assistant, using
[Claude Code](https://claude.com/claude-code): the code was written by Claude from the author's requests, and the
author tested, reviewed and decided every change.

## License

[MIT](LICENSE)
