"""Which places belong together. Each was let in by one that was in already, back to the first, so a
chain of signatures leads to everyone, and nobody keeps a list. The first may be gone: what it has
signed stays true.

What a place says of another is a deed in the form of gibo, with the sayer as its judge:

    trust HOST:PORT     it is one of us, and there it is
    doubt SECONDS       since then, what it seals does not count, nor what those seal whom it let in
    address HOST:PORT   of itself: I am there now

A doubt holds if it comes from above, from one in the chain that leads to that place, or from most
of the others that the same one let in, two at least. So whom a place lets in can never vote out
somebody else, however many they are and whatever times they write, and who is thrown out cannot
throw out the one who did it. In whatever order places hear this, they come to the same result."""
import asyncio
import heapq
import re
import secrets
import sqlite3
import time
from collections import defaultdict
from math import inf
from pathlib import Path

import gibo

SCHEMA = """
CREATE TABLE IF NOT EXISTS said (hash TEXT PRIMARY KEY, text TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS invitations (hash TEXT PRIMARY KEY, expires REAL NOT NULL) WITHOUT ROWID;
"""
ADDRESS = re.compile(r"[^\s/]+:\d{1,5}")
SAYS = re.compile(rf"(trust|address) {ADDRESS.pattern}|doubt \d{{1,11}}")
DAYS = 7                                # that an invitation is good


def open_db(folder: Path):
    db = sqlite3.connect(folder / "records.db", isolation_level=None)
    db.execute("PRAGMA journal_mode = WAL")
    db.executescript(SCHEMA)
    return db


class Members:
    """In the folder of a place: "key"; "places", where it all began: the first place, or those that
    knew each other before there were invitations; and "records.db", what has been said since."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.seed = gibo.read_key(self.folder / "key")
        self.key = gibo.public(self.seed)
        lines = (self.folder / "places").read_text().splitlines()
        self.first = {words[0]: words[1] for line in lines
                      if len(words := line.split()) > 1 and gibo.KEY.fullmatch(words[0])}
        self.db = open_db(self.folder)
        self.said = {}                              # by hash
        self.until: dict[str, float] = {}           # what each seals counts until then
        self.address: dict[str, str] = {}
        self.places: dict[str, str] = {}            # the same; "-": it is out, or gone for good
        self.by: dict[str, str] = {}                # who let it in; "": it was there first
        self.look()
        if self.key not in self.places:
            self.db.close()
            raise ValueError(f"nobody has let this place in yet: {self.key}")

    def look(self) -> list[str]:
        """What another program has added, such as an invitation's guest or a doubt."""
        new = [(hash, text) for hash, text in self.db.execute("SELECT hash, text FROM said")
               if hash not in self.said]
        self.said.update((hash, gibo.parse(text)) for hash, text in new)
        if new or not self.places:
            self._count()
        return [text for _, text in new]

    def texts(self) -> list[str]:
        return [record.text for record in self.said.values()]

    def hear(self, texts) -> list[str]:
        """From another place. What is new; who is unknown has nothing to say."""
        waiting = {}
        for text in texts:
            hash = gibo.hash(text)
            if hash not in self.said:
                record = gibo.read(text)
                if (record.mode != "deed" or not record.seal or not SAYS.fullmatch(record.deed)
                        or record.deed[0] == "a" and record.seats[0].key != record.judge):
                    raise ValueError("a place does not say this")
                waiting[hash] = record
        known, new = {*self.places, *(seat.key for record in self.said.values()
                                      for seat in record.seats)}, []
        while ready := [hash for hash, record in waiting.items() if record.judge in known]:
            for hash in ready:
                self.said[hash] = record = waiting.pop(hash)
                known.add(record.seats[0].key)
                self._keep(hash, record.text)
                new.append(record.text)
        if new:
            self._count()
        return new

    def say(self, key: str, words: str) -> None:
        """This place says it of the one with this key."""
        if not SAYS.fullmatch(words):
            raise ValueError(f"this is no address: {words.partition(' ')[2]}")
        last = max((record.time for record in self.said.values() if record.judge == self.key),
                   default=0)
        record = gibo.Record("deed", max(int(time.time()), last + 1), self.key,
                             [gibo.Seat(1, 0, key, "-", "-")], deed=words)
        text = record.write(self.seed)
        self._keep(gibo.hash(text), text)

    def _keep(self, hash: str, text: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO said VALUES (?, ?)", (hash, text))

    def _count(self) -> None:
        """Goes down from the first places, and from each to those it let in. Who has been let in by
        several counts as the guest of the one with whom it counts longest."""
        guests, doubts, moved = defaultdict(dict), {}, {}
        guests[""] = {key: (0, address) for key, address in self.first.items()}
        for record in sorted(self.said.values(), key=lambda it: (it.time, it.id)):
            by, key, (word, what) = record.judge, record.seats[0].key, record.deed.split(" ")
            if word == "address":
                moved[key] = what
            elif word == "trust":
                doubts.pop((by, key), None)
                guests[by][key] = record.time, what
            else:
                doubts[by, key] = min(int(what), record.time)
        self.until, self.by, self.address, line = {}, {}, {}, {}
        # First who counts longest, then who is nearest to the first.
        queue = [(-_most(key, guests[""], doubts, ()), 0, at, key, "", address)
                 for at, (key, (_, address)) in enumerate(guests[""].items())]
        heapq.heapify(queue)
        while queue:
            limit, depth, _, key, by, address = heapq.heappop(queue)
            if key in self.until:
                continue
            self.until[key], self.by[key] = -limit, by
            self.address[key] = moved.get(key, address)
            above = line[key] = (*line.get(by, ()), key)
            for guest, (since, address) in guests[key].items():
                if guest not in self.until:
                    until = min(-limit, _most(guest, guests[key], doubts, above),
                                *(doubts.get((each, guest), inf) for each in above))
                    heapq.heappush(queue, (-until, depth + 1, since, guest, key, address))
        self.places = {key: "-" if self.until[key] != inf or self.first.get(key) == "-" else address
                       for key, address in self.address.items()}

    # ---- a new one

    def invite(self) -> str:
        """One line for one new place."""
        if self.places[self.key] == "-":
            raise ValueError("this place is out itself")
        code = secrets.token_hex(16)
        self.db.execute("INSERT INTO invitations VALUES (?, ?)",
                        (gibo.hash(code), time.time() + DAYS * 86400))
        return f"{self.places[self.key]}/{self.key}/{code}"

    @property
    def inviting(self) -> bool:
        self.db.execute("DELETE FROM invitations WHERE expires < ?", (time.time(),))
        return self.db.execute("SELECT 1 FROM invitations").fetchone() is not None

    def welcome(self, key: str, code: str, address: str) -> None:
        """Lets it in. An invitation is good once."""
        if not ADDRESS.fullmatch(address):
            raise ValueError("it does not say where it is")
        if not self.inviting or not self.db.execute(
                "DELETE FROM invitations WHERE hash = ?", (gibo.hash(code),)).rowcount:
            raise ValueError("it has no invitation")
        self.say(key, f"trust {address}")

    def about(self) -> dict:
        """All that a new one has to know."""
        return dict(first=[*self.first.items()], places=self.texts())


def _most(key: str, guests: dict, doubts: dict, above: tuple) -> float:
    """Since when most of the other guests of the same place doubt this one. Those who are in doubt
    above have no voice."""
    others = [each for each in guests if each != key
              and not any((one, each) in doubts for one in above)]
    since = sorted(doubts[each, key] for each in others if (each, key) in doubts)
    needed = max(2, len(others) // 2 + 1)
    return since[needed - 1] if len(since) >= needed else inf


def key_of(members: Members, start: str) -> str:
    """By its first characters, or its address."""
    found = [key for key, address in members.address.items()
             if start and (key.startswith(start) or address.rpartition(":")[0] == start)]
    if len(found) != 1:
        raise ValueError(f"{len(found)} places are called {start!r}")
    return found[0]


async def join(folder, invitation: str, address: str) -> None:
    """A new place comes in: it has a key, and gets what the others know of each other."""
    from .net import LONGEST, PATIENCE, Link
    folder = Path(folder)
    if (folder / "places").exists():
        raise ValueError(f"{folder} belongs to others already")
    if not ADDRESS.fullmatch(address):
        raise ValueError(f"this is no address: {address}")
    try:
        where, key, code = invitation.split("/")
        host, _, port = where.rpartition(":")
        streams = await asyncio.wait_for(
            asyncio.open_connection(host, int(port), limit=LONGEST), PATIENCE)
    except asyncio.TimeoutError:
        raise OSError(f"{where} does not answer") from None
    link = Link(*streams)
    try:
        await link.greet(gibo.read_key(folder / "key"), key.__eq__)
        link.send(join=code, address=address)
        while "first" not in (said := await link.receive()):
            pass
    except (EOFError, ConnectionError, asyncio.TimeoutError):
        raise ValueError("the invitation is not good: it was used, is too old, or is another's"
                         ) from None
    finally:
        link.writer.close()
    text = "".join(f"{key} {address}\n" for key, address in said["first"])
    (folder / "places").write_text(text)
    try:
        db = open_db(folder)
        db.executemany("INSERT OR IGNORE INTO said VALUES (?, ?)", (
            (gibo.hash(gibo.read(text).text), text) for text in said["places"]))
        db.close()
        Members(folder).db.close()
    except ValueError:
        (folder / "places").unlink()
        raise


def show(members: Members) -> str:
    """Who let in whom."""
    guests = defaultdict(list)
    for key, by in members.by.items():
        guests[by].append(key)
    lines = []

    def add(by: str, depth: int) -> None:
        for key in guests[by]:
            out = members.until[key]
            state = ("" if out == inf else
                     time.strftime(" out since %Y-%m-%d %H:%M UTC", time.gmtime(out)))
            lines.append(f"{'  ' * depth}{key[:8]} {members.address[key]}{state}"
                         + " (this one)" * (key == members.key))
            add(key, depth + 1)

    add("", 0)
    return "\n".join(lines)
