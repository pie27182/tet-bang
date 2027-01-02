"""bang (방): a place to play, one of many that are equal. Each keeps all records and counts the
same players from them. This module is what one place has; net.py ties it to the others.

A place is a folder with three files:

    key         its key as a judge, made with "gibo key"
    places      a line for every place, this one too: its public key, and its address HOST:PORT;
                "-" instead: it is gone, but what it has sealed counts
    records.db  all records, in SQLite"""
import sqlite3
import time
from bisect import bisect_right
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import gibo
import naegong
from naegong import Book, Player

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    hash TEXT PRIMARY KEY, day TEXT NOT NULL, time INTEGER NOT NULL, id TEXT NOT NULL,
    text TEXT NOT NULL) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS days ON records (day, hash);
CREATE INDEX IF NOT EXISTS ids ON records (id);
"""
REMEMBERED = 5000                       # records that can be taken back without counting all again


def order(record):
    return record.time, record.id


def concerned(record) -> set[str]:
    """The keys of those who did it, and of those to whom it was done."""
    return {seat.key for seat in record.seats} | set(gibo.KEY.findall(record.deed))


class Ledger:
    """The players as all records make them, in the one order that all places have. A record that
    comes late, as games do that began before something else ended, is put where it belongs."""

    def __init__(self, records=()):
        self.going = {}         # games that go on, by id: how it stands, the seats that are out
        self.start(records)

    def start(self, records):
        self.book, self.last, self.done = Book(), {}, []
        self.times = {}                             # of the last record that concerns a player
        self.forgotten = (0, "")                    # the last that cannot be taken back
        records = naegong.counting([*records, *(record for record, _ in self.going.values())])
        for at, record in enumerate(records):
            if at < len(records) - REMEMBERED:
                self._count_for_good(record)
            else:
                self._count(record)

    def add(self, record) -> bool | None:
        """Whether it has changed anything; None: it is too late for that, start again."""
        if order(record) <= self.forgotten:
            return None
        at = bisect_right(self.done, order(record), key=lambda it: order(it[0]))
        later = [one for one, *_ in self.done[at:]]
        self._take_back(at)
        changed = self._count(record)
        for one in later:
            self._count(one)
        return changed

    def remove(self, record) -> bool:
        """False: it is too late for that, start again."""
        at = next((at for at, (one, *_) in enumerate(self.done) if one is record), None)
        if at is None:
            return False
        later = [one for one, *_ in self.done[at + 1:]]
        self._take_back(at)
        for one in later:
            self._count(one)
        return True

    def _count(self, record) -> bool:
        before = {key: (deepcopy(self.book.players.get(key)), self.last.get(key),
                        self.times.get(key, 0))
                  for key in concerned(record)}
        self.done.append((record, before, len(self.book.events), len(self.book.podiums)))
        if len(self.done) > 2 * REMEMBERED:
            self.forgotten = order(self.done[REMEMBERED - 1][0])
            del self.done[:REMEMBERED]
        return self._count_for_good(record)

    def _count_for_good(self, record) -> bool:
        if not self.done:
            self.forgotten = order(record)
        _, out = self.going.get(record.id, (None, None))
        changed = self.book.count(record, out)
        for key in concerned(record):
            self.times[key] = max(record.time, self.times.get(key, 0))
        for seat in record.seats:
            self.last[seat.key] = record
        return changed

    def _take_back(self, at: int) -> None:
        book = self.book
        while len(self.done) > at:
            _, before, events, podiums = self.done.pop()
            del book.events[events:]
            del book.podiums[podiums:]
            for key in before:
                for name in book.players.pop(key).names if key in book.players else ():
                    book.names.pop(name, None)
            for key, (player, last, since) in before.items():
                self.times[key] = since
                if player:
                    book.players[key] = player
                    book.names.update(dict.fromkeys(player.names, key))
                if last:
                    self.last[key] = last
                else:
                    self.last.pop(key, None)


class Place:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.seed = gibo.read_key(self.folder / "key")
        self.key = gibo.public(self.seed)
        self.places: dict[str, str] = {}            # the address of each, by key
        self.read_places()
        self.db = sqlite3.connect(self.folder / "records.db", isolation_level=None)
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(SCHEMA)
        self.ledger = Ledger(self._trusted())
        self.news = []                              # called with each new record
        self.news_of_games = []                     # and when a game stands otherwise

    def read_places(self) -> bool:
        """Whether the list has changed."""
        lines = (self.folder / "places").read_text().splitlines()
        places = {words[0]: words[1] for line in lines
                  if len(words := line.split()) > 1 and gibo.KEY.fullmatch(words[0])}
        if self.key not in places:
            raise ValueError(f"{self.folder / 'places'} has no line for this place: {self.key}")
        changed, self.places = places != self.places, places
        return changed

    def recount(self) -> None:
        self.ledger.start(self._trusted())

    def _trusted(self):
        records = (gibo.parse(text) for text, in self.db.execute("SELECT text FROM records"))
        return [record for record in records if record.judge in self.places]

    def deeds(self, *words: str) -> list:
        """All records of deeds that begin with one of these words."""
        found = []
        for text, in self.db.execute("SELECT text FROM records WHERE text LIKE 'gibo 1\ndeed %'"):
            _, _, word, *_ = text.split("\n", 2)[1].split(" ", 3)
            if word in words:
                found.append(gibo.parse(text))
        return [record for record in found if record.judge in self.places]

    @property
    def others(self) -> set[str]:
        """The other places that are not gone for good."""
        return {key for key, address in self.places.items() if address != "-"} - {self.key}

    # ---- records

    def add(self, text: str) -> bool:
        """One from another place. Whether it is new; ValueError if it is not true."""
        if self.has(gibo.hash(text)):
            return False
        record = gibo.read(text)
        if not record.seal or record.judge not in self.places:
            raise ValueError("no place that is known here has sealed this")
        self._keep(record)
        self.forget_game(record.id)
        if self.db.execute("SELECT count(*) FROM records WHERE id = ?", (record.id,)
                           ).fetchone()[0] > 1 or self.ledger.add(record) is None:
            self.recount()
        self._tell(record)
        return True

    def seal(self, record) -> None:
        """A game that has ended here."""
        record.judge = self.key
        self.add(record.write(self.seed))

    def so_far(self, record, out: set[int]) -> None:
        """A game goes on, but the seats that are out have what it brings them, and may use it. This
        is not kept: the record is, once the game is over."""
        record.judge, record.seal = self.key, "0" * 128
        self.take_so_far(record.write(), out)
        record.seal = ""

    def take_so_far(self, text: str, out: set[int]) -> None:
        """The same from another place."""
        record = gibo.parse(text)
        if self.db.execute("SELECT 1 FROM records WHERE id = ?", (record.id,)).fetchone():
            return
        self.forget_game(record.id)
        self.ledger.going[record.id] = record, out
        if self.ledger.add(record) is None:
            self.recount()
        for each in self.news_of_games:
            each(record, out)

    def forget_game(self, id: str) -> None:
        if id in self.ledger.going:
            record, _ = self.ledger.going[id]
            whole = self.ledger.remove(record)
            del self.ledger.going[id]
            if not whole:
                self.recount()

    def deed(self, key: str, words: str, now: float | None = None) -> bool:
        """What a player does here, if the rules let it."""
        player, last = self.ledger.book.players.get(key), self.ledger.last.get(key)
        record = gibo.Record("deed", 0, self.key, [
            gibo.Seat(1, 0, key, last.id if last else "-", player and player.name or "-")],
            deed=words)
        record.time = self.time_for(concerned(record), now)
        record = gibo.parse(record.write(self.seed))
        done = self.ledger.add(record)
        if not done:
            if done is not None:
                self.ledger.remove(record)
            return False
        self._keep(record)
        self._tell(record)
        return True

    def time_for(self, keys, now: float | None = None) -> int:
        """Of a new record of these players: now, or a second after the last one. So what one does
        after the other stays in that order."""
        times = self.ledger.times
        return max([int(now or time.time()), *(times[key] + 1 for key in keys if key in times)])

    def player(self, key: str, now: float | None = None) -> Player | None:
        """A copy, as it is now."""
        player = deepcopy(self.ledger.book.players.get(key))
        if player:
            player.profile.update(max(now or time.time(), player.profile.now))
        return player

    def _keep(self, record) -> None:
        self.db.execute("INSERT INTO records VALUES (?, ?, ?, ?, ?)", (
            gibo.hash(record.text), gibo.day(record.time), record.time, record.id, record.text))

    def _tell(self, record) -> None:
        for each in self.news:
            each(record)

    def has(self, hash: str) -> bool:
        found = self.db.execute("SELECT 1 FROM records WHERE hash = ?", (hash,))
        return found.fetchone() is not None

    def days(self) -> dict[str, str]:
        """A hash of what is there of each day: who has the same has the same records."""
        days = {}
        for day, hash in self.db.execute("SELECT day, hash FROM records ORDER BY day, hash"):
            days.setdefault(day, sha256()).update(hash.encode())
        return {day: hash.hexdigest() for day, hash in days.items()}

    def day(self, day: str) -> dict[str, str]:
        return dict(self.db.execute("SELECT hash, text FROM records WHERE day = ?", (day,)))
