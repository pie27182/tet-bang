"""What ties the places together. Every place has a connection to every other and keeps it. What is
new goes to all at once; who was away gets what it has missed when it is back.

A line is JSON, and a code before it proves from whom it is. First both sides show a number for a
key that only they will have (Diffie-Hellman), signed with the key of their place. Nothing
is secret.

    {"places": [TEXT]}              who belongs to us (members.py), first when a connection begins
    {"days": {DAY: HASH}}           what I have, after that
    {"day": DAY, "has": [HASH]}     of this day, as yours is another
    {"records": [TEXT]}
    {"even": false}                 that was all I have to ask for; true: and you have got it
    {"game": TEXT, "out": [SEAT]}   how a game stands that goes on here, and whose place is certain
    {"here": {KEY: WHERE}}          players who are here, with what gate says of them; null: gone
    {"ask": N, "name": NAME, "key": KEY}        may this player have this nickname?
    {"ask": N, "come": KEY}                     may this player come in here?
    {"answer": N, "yes": BOOL}
    {"free": NAME}                  I have given it, or do not want it after all
    {"to": WORDS}                   for the gate there
    {"join": CODE, "address": HOST:PORT}        from a new place that is not in yet: let me in
    {"first": [[KEY, ADDRESS]], "places": [TEXT]}       you are, or out; this is who we are"""
import asyncio
import hashlib
import hmac
import json
import logging
import secrets
import time
from itertools import count
from math import inf

import gibo

from . import Place

PATIENCE = 5                            # seconds for an answer
SILENCE = 9                             # seconds without a word until a place counts as away
AGAIN = 3                               # seconds until it is called again
GONE = 6                                # seconds until the others go on without it
LONGEST = 1 << 24                       # bytes of a line
BATCH = 50                              # records in one
# The group of 2048 bits of RFC 3526.
PRIME = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DD"
    "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
    "83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
    "15728E5A8AACAA68FFFFFFFFFFFFFFFF", 16)

log = logging.getLogger("bang")


class Link:
    """A connection to another place."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.sent, self.heard, self.key, self.code = 0, 0, "", b""

    async def greet(self, seed: str, known) -> None:
        """Afterwards self.key is who it is. known: whether to talk to one with this key."""
        mine = self.mine = gibo.public(seed)
        own = secrets.randbits(512)
        number = f"{pow(2, own, PRIME):x}"
        nonce = secrets.token_hex(16)
        self.writer.write(f"{mine} {number} {nonce}\n".encode())
        key, theirs, other = (await self._line()).split()
        if not known(key) or not 1 < int(theirs, 16) < PRIME - 1:
            raise ValueError(f"{key[:8]} is not one of us")
        said = f"bang {mine} {number} {nonce} {key} {theirs} {other}\n"
        self.writer.write(gibo.sign(seed, said).encode() + b"\n")
        proof = await self._line()
        if not gibo.SIGNATURE.fullmatch(proof) or not gibo.signed(
                key, f"bang {key} {theirs} {other} {mine} {number} {nonce}\n", proof):
            raise ValueError(f"that is not {key[:8]}")
        shared = f"{pow(int(theirs, 16), own, PRIME):x}"
        self.code = hashlib.sha256(" ".join([shared, *sorted([nonce, other])]).encode()).digest()
        self.key = key

    async def _line(self) -> str:
        line = await asyncio.wait_for(self.reader.readline(), SILENCE)
        if not line.endswith(b"\n"):
            raise EOFError
        return line[:-1].decode()

    def _proof(self, who: str, number: int, text: str) -> str:
        return hmac.new(self.code, f"{who} {number} {text}".encode(), "sha256").hexdigest()

    def send(self, **words) -> None:
        text = json.dumps(words, ensure_ascii=False)
        self.writer.write(f"{self._proof(self.mine, self.sent, text)} {text}\n".encode())
        self.sent += 1

    async def receive(self) -> dict:
        proof, _, text = (await self._line()).partition(" ")
        if not hmac.compare_digest(proof, self._proof(self.key, self.heard, text)):
            raise ValueError("somebody else has spoken")
        self.heard += 1
        return json.loads(text)


class Net:
    """This place among the others."""

    def __init__(self, place: Place, hear=lambda sender, words: None):
        self.place, self.hear = place, hear
        self.links: dict[str, Link] = {}            # to the places that are there, by key
        self.here: dict[str, object] = {}           # the players here, and where they are
        self.there: dict[str, dict] = {}            # those of the other places
        self.coming: set[str] = set()               # players who want to come in here
        self.names: dict[str, tuple] = {}           # nicknames about to be given: player, place
        self.even: set[str] = set()                 # the places whose records are all here
        self.seen: dict[str, float] = {}            # when a place was here last
        self.began = time.monotonic()
        self.answers: dict[int, asyncio.Future] = {}
        self.numbers, self.calls, self.talks = count(1), {}, set()
        place.news.append(self._pass_on)
        place.news_of_games.append(self._tell_of_game)

    async def run(self, host: str, port: int, *, started: asyncio.Event | None = None) -> None:
        async with await asyncio.start_server(self._talk, host, port, limit=LONGEST):
            if started is not None:
                started.set()
            try:
                while True:
                    self._spread(self.place.change(self.place.members.look))
                    for key in self.place.others - set(self.links):
                        if key not in self.calls or self.calls[key].done():
                            self.calls[key] = asyncio.create_task(self._call(key))
                    for link in self.links.values():
                        link.send()                 # I am still there
                    await asyncio.sleep(AGAIN if self.belongs else 20 * AGAIN)
            finally:
                for task in {*self.calls.values(), *self.talks}:
                    task.cancel()
                for link in self.links.values():        # before Python 3.12 wait_for may go on
                    link.writer.close()

    def _spread(self, new: list[str], but: Link | None = None) -> None:
        """Who belongs to us has changed: all hear it, and who is out has to go."""
        if not new:
            return
        for link in self.links.values():
            if link is not but:
                link.send(places=new)
        for key in set(self.links) - self.place.others:
            self._lose(self.links[key])
        if not self.belongs:
            log.warning("the others do not trust this place any more: nobody can play here")

    async def _welcome(self, link: Link) -> None:
        """A new one comes with an invitation, or one that is out and may not know it."""
        words = await link.receive()
        if "join" in words:
            self.place.members.welcome(link.key, str(words["join"]), str(words["address"]))
            self._spread(self.place.change(self.place.members.look))
            log.info("%s is one of us now: %s", link.key[:8], words["address"])
        elif link.key not in self.place.places:
            return
        await self._introduce(link)

    async def _introduce(self, link: Link) -> None:
        link.send(**self.place.members.about())
        await asyncio.wait_for(link.writer.drain(), SILENCE)
        while await asyncio.wait_for(link.reader.read(1 << 16), SILENCE):
            pass                                # it hangs up when it has got this

    async def _call(self, key: str) -> None:
        host, _, port = self.place.places[key].rpartition(":")
        try:
            streams = await asyncio.wait_for(
                asyncio.open_connection(host, int(port), limit=LONGEST), PATIENCE)
        except (OSError, ValueError, asyncio.TimeoutError):
            return
        await self._talk(*streams, called=True)

    async def _talk(self, reader, writer, called: bool = False) -> None:
        link, task = Link(reader, writer), asyncio.current_task()
        self.talks.add(task)
        try:
            await link.greet(self.place.seed, lambda key: key != self.place.key and (
                key in self.place.places or self.place.members.inviting))
            if link.key not in self.place.others:
                await self._welcome(link)
                return
            # If both have called, the call of the one with the lower key is the one that stays.
            if old := self.links.get(link.key):
                if called != (self.place.key < link.key):
                    return
                self._lose(old)
            self.links[link.key], self.there[link.key] = link, {}
            log.info("%s is there", link.key[:8])
            link.send(places=self.place.members.texts())
            link.send(days=self.place.days())
            link.send(here=self.here)
            for record, out in self.place.ledger.going.values():
                if record.judge == self.place.key:
                    link.send(game=record.text, out=sorted(out))
            while self.links.get(link.key) is link:
                await self._answer(link, await link.receive())
                await asyncio.wait_for(writer.drain(), SILENCE)
        except (EOFError, OSError, asyncio.TimeoutError):
            pass
        except (ValueError, LookupError, TypeError, AttributeError) as wrong:
            log.warning("%s: %s", link.key[:8] or "somebody", wrong)
        finally:
            self.talks.discard(task)
            self._lose(link)

    def _lose(self, link: Link) -> None:
        link.writer.close()
        if self.links.get(link.key) is link:
            log.info("%s is away", link.key[:8])
            del self.links[link.key], self.there[link.key]
            self.even.discard(link.key)
            for id, (record, _) in list(self.place.ledger.going.items()):
                if record.judge == link.key:
                    self.place.forget_game(id)
            self.seen[link.key] = time.monotonic()
            self.names = {name: whose for name, whose in self.names.items()
                          if whose[1] != link.key}
            for future in self.answers.values():
                if not future.done() and future.place == link.key:
                    future.set_result(None)

    async def _answer(self, link: Link, words: dict) -> None:
        place = self.place
        match words:
            case {"first": _, "places": texts}:
                self._spread(place.change(lambda: place.members.hear(texts)), link)
                raise EOFError                  # for them this place is out
            case {"places": texts}:
                self._spread(place.change(lambda: place.members.hear(texts)), link)
            case {"join": _}:                   # it is in, but has not heard so
                await self._introduce(link)
            case {"days": days}:
                own = place.days()
                for day in {*days, *own}:
                    if days.get(day) != own.get(day):
                        link.send(day=day, has=list(place.day(day)))
                link.send(even=False)
            case {"day": day, "has": has}:
                known = set(has)
                missing = [text for hash, text in place.day(day).items() if hash not in known]
                for at in range(0, len(missing), BATCH):
                    link.send(records=missing[at:at + BATCH])
                    await asyncio.wait_for(link.writer.drain(), SILENCE)
            case {"records": texts}:
                for text in texts:
                    try:
                        place.add(text)
                    except ValueError as wrong:
                        log.warning("%s sent a record that is not taken: %s", link.key[:8], wrong)
                    await asyncio.sleep(0)
            case {"even": done}:
                if done:
                    self.even.add(link.key)
                else:
                    link.send(even=True)
            case {"game": text, "out": out}:
                if gibo.parse(text).judge == link.key:
                    place.take_so_far(text, set(out))
            case {"here": players}:
                for key, where in players.items():
                    self.there[link.key][key] = where
                    if where is None:
                        del self.there[link.key][key]
            case {"ask": number, "name": name, "key": key}:
                link.send(answer=number, yes=self._reserve(name, key, link.key))
            case {"ask": number, "come": key}:
                link.send(answer=number, yes=key not in self.here and key not in self.coming)
            case {"answer": number, "yes": yes}:
                future = self.answers.get(number)
                if future and not future.done() and future.place == link.key:
                    future.set_result(bool(yes))
            case {"free": name}:
                if self.names.get(name, ("", ""))[1] == link.key:
                    del self.names[name]
            case {"to": said}:
                self.hear(link.key, said)

    def _pass_on(self, record) -> None:
        for link in self.links.values():
            link.send(records=[record.text])

    def _tell_of_game(self, record, out) -> None:
        if record.judge == self.place.key:
            for link in self.links.values():
                link.send(game=record.text, out=sorted(out))

    def _reserve(self, name: str, key: str, place: str) -> bool:
        return name not in self.place.ledger.book.names and self.names.setdefault(
            name, (key, place)) == (key, place)

    async def _ask(self, **words) -> bool | None:
        """Whether everyone who is there agrees; None: nobody says no, but somebody says nothing, or
        has just gone."""
        futures = {}
        for key, link in self.links.items():
            number = next(self.numbers)
            future = futures[number] = asyncio.get_running_loop().create_future()
            future.place = key
            self.answers[number] = future
            link.send(ask=number, **words)
        try:
            if futures:
                await asyncio.wait(futures.values(), timeout=PATIENCE)
        finally:
            for number in futures:
                del self.answers[number]
        said = [future.result() if future.done() else None for future in futures.values()]
        return False if False in said else None if None in said else True

    # ---- for the gate

    @property
    def belongs(self) -> bool:
        """Whether this place is one of the others still."""
        return self.place.members.until[self.place.key] == inf

    @property
    def ready(self) -> bool:
        """Everything that the others have is here, or they have been away for some time. Until then
        nobody comes in, and nobody gets a nickname."""
        now = time.monotonic()
        return self.belongs and all(key in self.even or key not in self.links
                   and now - self.seen.get(key, self.began) > GONE for key in self.place.others)

    async def name(self, key: str, name: str, words: str) -> bool | None:
        """Give a player a name (Player.names), by the deed in these words, if everyone who is
        there agrees that nobody has it or is about to. None: ask again in a moment."""
        if not self.ready:
            return None
        if not self._reserve(name, key, self.place.key):
            return False
        try:
            agreed = await self._ask(name=name, key=key)
            return self.place.deed(key, words) if agreed else agreed
        finally:
            self.names.pop(name, None)
            for link in self.links.values():
                link.send(free=name)            # after the record, if there is one

    async def come(self, key: str, where=True) -> bool:
        """A player comes in, if it is nowhere else. By the answers all that it did elsewhere is
        here, too, as what comes from a place comes in order."""
        if not self.ready or key in self.here or key in self.coming:
            return False
        self.coming.add(key)
        try:
            if not await self._ask(come=key):
                return False
            self.move(key, where)
            return True
        finally:
            self.coming.discard(key)

    def move(self, key: str, where) -> None:
        """A player is somewhere else here now; None: it goes."""
        self.here[key] = where
        if where is None:
            del self.here[key]
        for link in self.links.values():
            link.send(here={key: where})

    def find(self, key: str) -> tuple[str, object] | None:
        """The place where a player is, and where there."""
        if key in self.here:
            return self.place.key, self.here[key]
        return next(((place, players[key]) for place, players in self.there.items()
                     if key in players), None)

    def tell(self, place: str, words) -> bool:
        """To the gate of another place."""
        if place in self.links:
            self.links[place].send(to=words)
        return place in self.links
