"""Texts of the screen: tabs, help and the shortcut lines of the footer ({key} is highlighted)."""

from ..i18n import _

# {key} is highlighted; the rest is the description
HELP = {
    "queue": [
        _("{space} pause   {n}/{p} next/previous   {←}/{→} -/+5s   {,}/{.} -/+30s   {0}-{9} jump to 0%-90%   {+}/{-} volume"),
        _("{↑}/{↓} move   {Enter} play   {K}/{J} move song (saved)   {s} shuffle   {r} repeat"),
        _("{o} sort the queue A-Z / most played first (each press switches)   {O} reverse the order (Z-A, least played first...)"),
        _("{m} mark/unmark song   {M} mark all visible   {a} add to playlist (the selected or the marked ones)"),
        _("{x} remove from playlist (a song marked + was only added to the queue: it just leaves the queue)"),
        _("{Del} delete from the computer (the selected or the marked ones; they go to the trash)"),
        _("{Esc} clears filter / marks   (tip: {/} filters, {M} marks everything left and {Del} deletes them at once)"),
        _("{f} playlists, artists and albums   {N} new playlist"),
        _("{i} edit song name/artist/album   {I} identify artist/album online"),
        _("{L} write/edit lyrics   {b} search lyrics online   {B} search all missing lyrics in the playlist"),
        _("{y} search and download from YouTube   {l} show lyrics (♫ synced, ♪ text only)   {t} sync lyrics"),
        _("{/} filter the queue by name, artist or album ({Esc} clears the filter)   {c} back to the playing song"),
        _("{(}/{)} lyrics late/early: shifts 0.25 s per press (saved for the song)"),
        _("{v} turns the bars that follow the music on/off (in the top card)"),
        _("{V} shows an animation that follows the music in place of the queue   {e}/{E} changes the effect"),
        _("{F} shows the animation in full screen ({F} or {Esc} leaves it)"),
    ],
    "artists": [
        _("{↑}/{↓} choose   {Enter} play all songs by the artist (in release order)"),
        _("{a} add the artist's songs to the end of the queue (no playlist changes)"),
        _("{/} filter the list by name ({Esc} clears the filter)"),
        _("The list on the right shows the selected artist's songs   {Esc} or {f} back to the queue"),
    ],
    "albums": [
        _("{↑}/{↓} choose   {Enter} play the album (in disc order)"),
        _("{a} add the album to the end of the queue (no playlist changes)"),
        _("{/} filter by album or artist name ({Esc} clears the filter)"),
        _("The cover and songs of the selected album appear on the right   {Esc} or {f} back to the queue"),
        _("{o} on “No album”: sort its songs by artist, by modification date (newest first) or most played first"),
        _("{O} on “No album”: reverse that order (Z-A, oldest first, least played first)"),
    ],
    "add": [
        _("{↑}/{↓} move   {Enter} add   {Esc} cancel"),
    ],
    "youtube": [
        _("{↑}/{↓} choose   {Enter} download (you can queue several, one after another)   {/} new search   {Esc} back"),
        _("★ = best result (official audio when there is one)"),
        _("{A} download a whole album: finds the album and downloads only the songs you don't have yet"),
        _("{y} and paste a playlist link (YouTube or YouTube Music): downloads all its songs, and you choose "
          "whether they also become a playlist"),
    ],
    "album": [
        _("Choose the album with {↑}/{↓} and {Enter}: its songs appear, with ✔ on the ones you already have"),
        _("{Enter} on the song list downloads all missing ones   {/} search another album   {Esc} back"),
    ],
    "sync": [
        _("{Enter} marks the start of the highlighted line   {Backspace} undo   {space} pause   {←}/{→} -/+5s   {Esc} cancel"),
        _("Tip: press Enter when the singer starts the line; at the end the lyrics are saved automatically"),
    ],
    "search": [
        _("{↑}/{↓} choose result (preview on the right)   {Enter} save these lyrics   {/} search another text"),
        _("{Esc} cancel"),
    ],
    "playlists": [
        _("{↑}/{↓} move   {Enter} play   {N} new playlist   (on your playlists: {e} choose songs   {R} rename   {d} delete)"),
        _("{a} add the playlist to the end of the queue: it only changes the queue, so adding two playlists doesn't join them"),
        _("{/} filter the list by name ({Esc} clears the filter)"),
        _("Artists and albums are created automatically from the songs' information   {Esc} back to the queue"),
    ],
    "edit": [
        _("{↑}/{↓} move   {space} or {m} mark/unmark   {Enter} save   {Esc} cancel"),
        _("{o} sort by name (A-Z), artist, album, date (newest first) or most played first (by artist and album, "
          "each album's songs stay in disc order)"),
        _("{O} reverse the order (Z-A, oldest first, least played first...)"),
        _("{/} filter the songs by name, artist or album ({Esc} clears the filter; the marks stay)"),
    ],
    "keep": [
        _("These songs are also in other playlists. Mark with {space} or {m} the ones that stay:"),
        _("✔ stays on the computer and in the other playlists (it only leaves this one)   ✗ goes to the trash"),
        _("{A} marks all / none   {Enter} deletes the playlist and the unmarked songs   {Esc} cancels everything"),
    ],
    "stats": [
        _("Time listened (all time, per year, per month, per day) and the most listened songs, artists and albums"),
        _("A song counts as played after 30 s (or half of it, if it is shorter); skipping ahead doesn't count"),
        _("{p} switches the period: all time, a year, a month or a day   {[}/{]} goes to the earlier/later year, month or day"),
        _("The bars are the retrospective: year by year (all time), month by month or day by day (in a day) — click one to open it"),
        _("{↑}/{↓} scroll   {←}/{→} other list (when they don't all fit)   {Esc} back to the queue"),
    ],
}


TABS = [("queue", _("Queue")), ("playlists", _("Playlists")), ("artists", _("Artists")),
        ("albums", _("Albums")), ("stats", _("Stats")), ("youtube", _("Download"))]
TAB_OF = {"queue": "queue", "search": "queue", "sync": "queue", "add": "queue", "playlists": "playlists",
          "edit": "playlists", "keep": "playlists", "artists": "artists", "albums": "albums", "youtube": "youtube", "album": "youtube",
          "stats": "stats"}
MONTHS = [_("January"), _("February"), _("March"), _("April"), _("May"), _("June"), _("July"), _("August"),
          _("September"), _("October"), _("November"), _("December")]  # the first 3 letters are the abbreviation

ESORT = ["name", "artist", "album", "date", "plays"]  # orders of the song list when choosing a playlist's songs (o key)
ESORT_LABELS = {"name": _("by name"), "artist": _("by artist"), "album": _("by album"), "date": _("newest first"),
                "plays": _("most played first")}
ESORT_REV_LABELS = {"name": _("by name (Z-A)"), "artist": _("by artist (Z-A)"), "album": _("by album (Z-A)"),
                    "date": _("oldest first"), "plays": _("least played first")}  # the same, reversed (O key)

EQ_FRAMES = [" ▁▃", " ▃▅", " ▅▂", " ▂▆", " ▆▃", " ▃▁", " ▄▆", " ▆▄"]  # icon of the playing song

# shortcut line in the footer (the rest is in the help, ? key)
FOOTER = {
    "queue": _("{space} pause  {n}/{p} next/prev.  {←}/{→} -/+5s  {/} filter  {m} mark  {a} to playlist  {l} lyrics  {f} playlists  {?} help  {q} quit"),
    "playlists": _("{↑}/{↓} choose  {Enter} play  {/} filter  {a} add to queue  {N} new playlist  {e} choose songs  {R} rename  {d} delete  {?} help"),
    "artists": _("{↑}/{↓} choose  {Enter} play this artist  {/} filter  {a} add to queue  {y} download  {Tab} other tab  {Esc} queue  {?} help"),
    "albums": _("{↑}/{↓} choose  {Enter} play this album  {/} filter  {a} add to queue  {y} download  {Tab} other tab  {Esc} queue  {?} help"),
    "youtube": _("{/} search  {A} download album  {↑}/{↓} choose  {Enter} download  {Tab} other tab  {Esc} queue  {?} help"),
    "album": _("{↑}/{↓} choose  {Enter} open album / download the missing ones  {/} another album  {Esc} back  {?} help"),
    "search": _("{↑}/{↓} choose  {Enter} save these lyrics  {/} search another text  {Esc} cancel"),
    "sync": _("{Enter} marks the line  {Backspace} undo  {space} pause  {←}/{→} -/+5s  {Esc} cancel"),
    "add": _("{↑}/{↓} choose  {Enter} add  {Esc} cancel"),
    "edit": _("{↑}/{↓} move  {space} mark/unmark  {/} filter  {o}/{O} sort/reverse  {Enter} save  {Esc} cancel"),
    "keep": _("{↑}/{↓} move  {space} stays/goes  {A} all/none  {Enter} delete the rest  {Esc} cancel"),
    "stats": _("{p} period  {[}/{]} earlier/later  {↑}/{↓} scroll  {←}/{→} other list  {y} download  {Tab} other tab  {Esc} queue  {?} help"),
}
ANIM_FOOTER = _("{space} pause  {n}/{p} next/prev.  {←}/{→} -/+5s  {e} other effect  {F} full screen  {V} back to the queue  {l} lyrics  {?} help  {q} quit")
LYRICS_FOOTER = _("{l} close lyrics  {(} lyrics earlier  {)} later  {t} sync by hand  {u}/{d} scroll  {b} search  {?} help")
HELP_GENERAL = [
    _("{Tab}/{Shift+Tab} switch tab   {?} open/close this help   {q} quit"),
    _("{space} pause   {n}/{p} next/previous   {s} shuffle   {r} repeat   {+}/{-} volume   (on any tab)"),
    _("{:} commands without closing sarau: export, import, backup, restore, lang   ({:}help lists them)"),
    _("Mouse: click selects · double click plays · wheel scrolls the list · click on the progress bar seeks"),
    _("       click ⇄ / ↻ toggles shuffle / changes repeat · click ▶ pauses"),
]
