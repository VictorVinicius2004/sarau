"""The Stats tab: time listened (all time, in a year, a month or a day, past ones too), a retrospective in
bars and the most listened songs, artists and albums of the period."""

import calendar
import datetime
import time

import curses

from ..i18n import _, _n
from ..stats import fmt_hours
from .screen import fit, plain_len
from .texts import FOOTER, HELP, MONTHS
from .view import View


def shift_month(ym, delta):
    """'2025-03' plus delta months."""
    n = int(ym[:4]) * 12 + int(ym[5:7]) - 1 + delta
    return f"{n // 12}-{n % 12 + 1:02d}"


def with_day(ym, day):
    """'2025-02' with the day number day ('2025-02-28' if the month is shorter)."""
    return f"{ym}-{min(day, calendar.monthrange(int(ym[:4]), int(ym[5:7]))[1]):02d}"


class StatsView(View):
    mode = tab = "stats"
    in_tabs = True
    help, footer = HELP["stats"], FOOTER["stats"]

    def __init__(self, app):
        super().__init__(app)
        self.which, self.scroll = 0, 0  # list shown (narrow screen) and scrolling
        self.kind = "all"               # period "all" (all time), "year", "month" or "day"
        self.at = time.strftime("%Y-%m-%d")  # the chosen day (and its month and year)

    def pick(self, kind, at):
        """A period clicked with the mouse."""
        self.kind, self.at, self.scroll = kind, at, 0

    def wheel(self, delta):
        self.scroll = max(0, self.scroll + delta)

    def prefix(self):
        """Period chosen in the stats: "" (all time), "2025" (year), "2025-03" (month) or "2025-03-14" (day)."""
        return {"all": "", "year": self.at[:4], "month": self.at[:7], "day": self.at}[self.kind]

    def label(self, kind, at):
        if kind == "all":
            return _("All time")
        if kind == "year":
            return at[:4]
        if kind == "month":
            return _("{month} {year}", month=MONTHS[int(at[5:7]) - 1], year=at[:4])
        return _("{day} {month} {year}", day=int(at[8:10]), month=MONTHS[int(at[5:7]) - 1], year=at[:4])

    def move(self, delta):
        """[ / ]: previous/next year, month or day (between the first day with listening and today)."""
        if self.kind == "all":
            self.kind = "year"
            return
        first, today = self.pl.stats.first_day(), time.strftime("%Y-%m-%d")
        if self.kind == "day":
            new = (datetime.date.fromisoformat(self.at) + datetime.timedelta(days=delta)).isoformat()
            if not first <= new <= today:
                return
        else:  # the same day number in the other month (or its last day)
            ym = shift_month(self.at[:7], delta * (12 if self.kind == "year" else 1))
            if self.kind == "year":  # year: any day of it works, as long as the year has listening
                ym = min(ym, today[:7])
                if ym[:4] < first[:4]:
                    return
            elif not first[:7] <= ym <= today[:7]:
                return
            new = min(with_day(ym, int(self.at[8:10])), today)
        self.at, self.scroll = new, 0

    def draw_chart(self, y, x, w):
        """Retrospective: bars per year (all time), month by month (in the year and in the month) or day by day
        (in the day). Clicking picks the period."""
        P, st = self.P, self.pl.stats
        now = time.strftime("%Y-%m-%d")  # also compares with years and months: '2026-11' < '2026-11-27'
        days = self.kind == "day"
        if self.kind == "all":
            first = int(st.first_month()[:4])
            keys = [str(a) for a in range(first, int(now[:4]) + 1)]
            values, labels = st.series("", 4), keys
        elif days:
            ym = self.at[:7]
            keys = [with_day(ym, d) for d in range(1, calendar.monthrange(int(ym[:4]), int(ym[5:7]))[1] + 1)]
            values, labels = st.series(ym, 10), [str(int(k[8:])) for k in keys]
        else:
            keys = [f"{self.at[:4]}-{m:02d}" for m in range(1, 13)]
            values, labels = st.series(self.at[:4], 7), [MONTHS[m][:3] for m in range(12)]
        top = max(values.values(), default=0) or 1
        sw = max(3 if days else 5, min(9, w // len(keys)))
        fit = max(1, w // sw)
        if days:  # the days that fit around the chosen one
            start = max(0, min(keys.index(self.at) - fit // 2, len(keys) - fit))
        else:  # many years: the most recent ones
            start = max(0, len(keys) - fit)
        keys, labels = keys[start:start + fit], labels[start:start + fit]
        steps, rows = " ▁▂▃▄▅▆▇█", 3
        for n, (k, label) in enumerate(zip(keys, labels)):
            cx = x + n * sw
            v = values.get(k, 0)
            fill = max(1, round(v / top * rows * 8)) if v > 0 else 0
            sel = k == self.prefix() and self.kind in ("month", "day")
            fg = P["white"] if sel else P["acc"] if self.kind in ("all", "year") else P["dim"]
            bw = sw - 2 if sw >= 5 else sw - 1
            for r in range(rows):
                part = max(0, min(8, fill - 8 * r))
                if part:
                    self.s.put(y + rows - 1 - r, cx, steps[part] * bw, self.s.col(fg))
            if not v and k <= now:
                self.s.put(y + rows - 1, cx, "·".center(bw), self.s.col(P["faint"]))
            self.s.put(y + rows, cx, label.center(bw)[:bw],
                     self.s.col(P["white"] if sel else P["faint"] if k > now else P["dim"], P["selbg"] if sel else -1,
                              bold=sel))
            if self.kind == "all":
                kind, at = "year", min(k + "-12-31", now)
            elif days:
                kind, at = "day", k
            else:
                kind, at = "month", min(with_day(k, int(self.at[8:10])), now)
            if k <= now:
                self.s.hit("stats_period", y, y + rows, cx, cx + bw - 1, kind, at)

    def draw(self, y, x, h, w):
        """Stats: time listened (all time, in a year or in a month, past ones too), a retrospective in
        bars and the most listened songs, artists and albums in the chosen period."""
        P, st = self.P, self.pl.stats
        per = self.prefix()
        self.s.box(y, x, h, w, _("Listening statistics") + " · " + self.label(self.kind, self.at),
                 right=_("since {date}", date=st.since))
        cx = x + 3
        for kind, prefix in (("all", ""), ("year", self.at[:4]), ("month", self.at[:7]), ("day", self.at)):
            on = kind == self.kind
            chip = f" {self.label(kind, self.at)}: ⏱ {fmt_hours(st.totals(prefix)[0])} "
            self.s.put(y + 1, cx, chip, self.s.col(P["white"] if on else P["dim"], P["selbg"] if on else -1, bold=on))
            self.s.hit("stats_period", y + 1, y + 1, cx, cx + len(chip) - 1, kind, self.at)
            cx += len(chip) + 2
        hint = _("{p} period  {[}/{]} earlier/later")
        if cx + plain_len(hint) < x + w - 1:  # only if it fits entirely (it's also in the footer)
            self.s.put_help(y + 1, cx, hint)
        secs, plays, n_songs = st.totals(per)
        self.s.put(y + 2, x + 4, _n("{n} play", "{n} plays", plays) + "  ·  " +
                 _n("{n} different song", "{n} different songs", n_songs), self.s.col(P["faint"]), maxw=w - 8)
        ly, lh = y + 4, h - 5
        if h >= 18:  # the retrospective bars fit
            self.draw_chart(y + 4, x + 4, w - 8)
            ly, lh = y + 9, h - 10
        lists = [(_("Most listened songs"), st.top_tracks(per)), (_("Most listened artists"), st.top_artists(per)),
                 (_("Most listened albums"), st.top_albums(per))]
        cols = 3 if w >= 120 else 1
        self.which %= len(lists)
        shown = lists if cols == 3 else [lists[self.which]]
        longest = max(len(rows) for _t, rows in shown)
        self.scroll = max(0, min(self.scroll, longest - (lh - 1)))
        cw = (w - 4) // cols
        self.s.hit("stats", ly, ly + lh - 1, x, x + w - 1)  # mouse wheel scrolls the lists
        for n, (title, rows) in enumerate(shown):
            cx = x + 2 + n * cw
            head = title if cols == 3 else f"‹ {title} ›  ({self.which + 1}/{len(lists)})"
            self.s.put(ly, cx + 1, head, self.s.col(P["acc"], bold=True), maxw=cw - 2)
            if not rows:
                if n == 0 or cols == 1:
                    self.s.put(ly + 2, cx + 1, _("nothing yet — play some music"), self.s.col(P["faint"]), maxw=cw - 2)
                continue
            for r, g in enumerate(rows[self.scroll:self.scroll + lh - 1]):
                rank = self.scroll + r + 1
                right = fmt_hours(g["seconds"]).rjust(10) + f"{g['plays']:>6}×"
                tw = max(4, cw - 5 - len(right) - 2)
                sub = g.get("artist") if g["name"] != g.get("artist") else ""
                main = fit(g["name"], tw)
                if sub and len(g["name"]) + 3 < tw:
                    main = g["name"] + " · "
                    self.s.put(ly + 1 + r, cx + 5 + len(main), fit(sub, tw - len(main)), self.s.col(P["dim"]))
                self.s.put(ly + 1 + r, cx, f"{rank:>3}. ", self.s.col(P["yel"] if rank <= 3 else P["faint"], bold=rank <= 3))
                self.s.put(ly + 1 + r, cx + 5, main, self.s.col(P["white"] if rank <= 3 else P["text"], bold=rank <= 3),
                         maxw=tw)
                self.s.put(ly + 1 + r, cx + cw - len(right) - 1, right, self.s.col(P["dim"]))

    def key(self, k):
        if k in (27, ord("f")):
            self.app.go("queue")
        elif k in (curses.KEY_UP, ord("k")):
            self.scroll = max(0, self.scroll - 1)
        elif k in (curses.KEY_DOWN, ord("j")):
            self.scroll += 1  # the limit is adjusted when drawing
        elif k == curses.KEY_PPAGE:
            self.scroll = max(0, self.scroll - 10)
        elif k == curses.KEY_NPAGE:
            self.scroll += 10
        elif k == curses.KEY_HOME:
            self.scroll = 0
        elif k == ord("p"):
            order = ["all", "year", "month", "day"]
            self.kind, self.scroll = order[(order.index(self.kind) + 1) % len(order)], 0
        elif k in (ord("["), ord("]")):
            self.move(-1 if k == ord("[") else 1)
        elif k in (curses.KEY_LEFT, curses.KEY_RIGHT, ord("h"), ord("l")):
            self.which += -1 if k in (curses.KEY_LEFT, ord("h")) else 1
            self.scroll = 0

