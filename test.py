import asyncio
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import gibo
import naegong

from bang import Ledger, Place, net
from bang.__main__ import doubt, found
from bang.members import Members, join, key_of

T = 1798776635
PLAYERS = [gibo.public(f"{number:064x}") for number in range(1, 7)]


def folder(path, name, seed, places):
    here = Path(path, name)
    here.mkdir()
    (here / "key").write_text(seed)
    (here / "places").write_text("".join(f"{key} {address}\n" for key, address in places.items()))
    return here


def game(time, *numbers, ms=60000, prev="-"):
    return gibo.Record("items", time, "0" * 64, [
        gibo.Seat(seat, 0, PLAYERS[number], prev, f"p{number}", place=seat, ms=ms)
        for seat, number in enumerate(numbers, 1)], host=1, ms=ms)


class OnePlace(unittest.TestCase):
    def setUp(self):
        self.path = tempfile.TemporaryDirectory()
        self.addCleanup(self.path.cleanup)
        seed = "1" * 64
        self.folder = folder(self.path.name, "a", seed, {gibo.public(seed): "-"})
        self.place = Place(self.folder)
        self.addCleanup(self.place.db.close)

    def test_everything_is_there_again(self):
        place = self.place
        for number in range(2):
            self.assertTrue(place.deed(PLAYERS[number], f"name p{number}", T))
        place.seal(game(T + 100, 0, 1))
        self.assertTrue(place.deed(PLAYERS[0], "buy PF0HT10005D003 2", T + 200))
        self.assertFalse(place.deed(PLAYERS[0], "buy PF0HT10005D003 9", T + 200))
        self.assertTrue(place.deed(PLAYERS[0], "room", T + 200))    # a second after the other one
        self.assertEqual(place.ledger.last[PLAYERS[0]].time, T + 201)
        self.assertEqual(sorted(record.deed for record in place.deeds("name", "room")),
                         ["name p0", "name p1", "room"])
        again = Place(self.folder)
        self.addCleanup(again.db.close)
        self.assertEqual(again.ledger.book.players, place.ledger.book.players)
        self.assertEqual(again.player(PLAYERS[0], T + 300).profile.points, 1000 + 6 - 300)

    def test_a_podium_survives_a_late_record_and_restart(self):
        place = self.place
        for number in range(3):
            self.assertTrue(place.deed(PLAYERS[number], f"name p{number}", T))
        paid = naegong.match.PLAY_TP_FROM + 2 * 86400
        words = f"rank-prize daily 2027-01-16 {' '.join(PLAYERS[:3])}"
        self.assertTrue(place.deed(PLAYERS[0], words, paid))
        late = gibo.Record("deed", paid - 1, place.key, [
            gibo.Seat(1, 0, PLAYERS[1], "-", "p1")], deed="grant-tp 50")
        place.add(late.write(place.seed))
        self.assertFalse(place.deed(PLAYERS[0], words, paid + 1))
        again = Place(self.folder)
        self.addCleanup(again.db.close)
        self.assertEqual(again.ledger.book.podiums, [("daily", "2027-01-16", tuple(PLAYERS[:3]))])
        self.assertEqual([again.player(key, paid + 2).profile.points for key in PLAYERS[:3]],
                         [1300, 1230, 1100])

    def test_who_is_not_on_the_list(self):
        record = game(T, 0, 1)
        record.judge = gibo.public("2" * 64)
        with self.assertRaisesRegex(ValueError, "no place that is known"):
            self.place.add(record.write("2" * 64))

    def test_late_records_go_where_they_belong(self):
        dice, records = random.Random(1), []
        for number, _ in enumerate(PLAYERS):
            record = gibo.Record("deed", T + number, "0" * 64, [gibo.Seat(
                1, 0, PLAYERS[number], "-", "-")], deed=f"name p{number}")
            records.append(record)
        for n in range(400):
            time = T + 10 + n * 20
            if n % 3:
                records.append(game(time, *dice.sample(range(6), dice.randrange(2, 7))))
            else:
                words = dice.choice(["buy PF0HT10005D003 1", "buy PM0HT10002D030 1", "room",
                                     f"give PF0HT10005D003 1 {dice.choice(PLAYERS)} hi",
                                     "grant-tp 300", "name q", f"friend {dice.choice(PLAYERS)}",
                                     f"event tp 2 {time + 1} {time + 200}",
                                     f"part {dice.choice(PLAYERS)}"])
                records.append(gibo.Record("deed", time, "0" * 64, [gibo.Seat(
                    1, 0, dice.choice(PLAYERS), "-", "-")], deed=words))
        for record in records:
            record.seal = "0" * 128
            record.write()
        whole = naegong.Book()
        for record in naegong.counting(records):
            whole.count(record)
        ledger = Ledger()
        for at in range(0, len(records), 20):
            some = records[at:at + 30]
            dice.shuffle(some)
            records[at:at + 30] = some
        for record in records:
            ledger.add(record)
            if dice.random() < .1:
                ledger.remove(record)
                ledger.add(record)
        self.assertEqual(ledger.book.players, whole.players)
        self.assertEqual(ledger.book.names, whole.names)
        self.assertEqual(ledger.book.events, whole.events)


class Places(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for name, value in dict(AGAIN=.05, GONE=.5, PATIENCE=2).items():
            patch = mock.patch.object(net, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        path = tempfile.TemporaryDirectory()
        self.addCleanup(path.cleanup)
        seeds = [f"{number}" * 64 for number in range(1, 4)]
        ports = [port + random.randrange(1000) for port in (21000, 22000, 23000)]
        places = {gibo.public(seed): f"127.0.0.1:{port}" for seed, port in zip(seeds, ports)}
        self.ports = ports
        self.folders = [folder(path.name, seed[0], seed, places) for seed in seeds]
        self.nets, self.tasks = [None] * 3, [None] * 3
        self.addAsyncCleanup(self.stop, 0, 1, 2)

    async def start(self, *numbers):
        for number in numbers:
            self.nets[number], listens = net.Net(Place(self.folders[number])), asyncio.Event()
            self.tasks[number] = asyncio.create_task(
                self.nets[number].run("127.0.0.1", self.ports[number], started=listens))
            await asyncio.wait_for(listens.wait(), 5)
        await self.until(lambda: all(self.nets[number].ready for number in numbers))

    async def stop(self, *numbers):
        for number in numbers:
            if self.tasks[number]:
                self.tasks[number].cancel()
                await asyncio.gather(self.tasks[number], return_exceptions=True)
                self.tasks[number] = None
                self.nets[number].place.db.close()

    async def until(self, true):
        for _ in range(500):
            if true():
                return
            await asyncio.sleep(.02)
        self.fail("it did not happen")

    def same(self, *numbers):
        books = [self.nets[number].place.ledger.book for number in numbers]
        return all(book.players.keys() == books[0].players.keys() and
                   book.names == books[0].names and
                   [each.profile.record for _, each in sorted(book.players.items())] ==
                   [each.profile.record for _, each in sorted(books[0].players.items())]
                   for book in books)


class ManyPlaces(Places):
    async def test_all_have_all(self):
        await self.start(0, 1, 2)
        a, b, c = self.nets
        for number, one in enumerate(self.nets):
            self.assertTrue(await one.name(PLAYERS[number], f"p{number}", f"name p{number}"))
        self.nets[1].place.seal(game(T, 0, 1, 2))
        await self.until(lambda: self.same(0, 1, 2) and len(a.place.ledger.done) == 4)

        await self.stop(2)                              # one is away, and comes back
        await self.until(lambda: len(a.links) == 1)
        self.assertIsNone(await a.name(PLAYERS[3], "late", "name late"))     # not at once
        await self.until(lambda: a.ready)
        self.assertTrue(await a.name(PLAYERS[3], "late", "name late"))
        b.place.seal(game(T + 500, 3, 1))
        await self.start(2)
        self.assertTrue(self.same(0, 2))                # as soon as it is ready
        self.assertFalse(await self.nets[2].name(PLAYERS[4], "late", "name late"))

        await self.stop(0, 1)                           # one is left, and everything works
        last = self.nets[2]
        await self.until(lambda: not last.links and last.ready)
        self.assertTrue(await last.name(PLAYERS[4], "alone", "name alone"))
        self.assertTrue(await last.come(PLAYERS[4]))
        self.assertTrue(last.place.deed(PLAYERS[4], "buy PF0HT10005D003 1"))
        await self.start(0, 1)
        self.assertTrue(self.same(0, 1, 2))

    async def test_a_line_that_comes_while_a_place_stops(self):
        """Before Python 3.12 that one task is not cancelled."""
        for turns in range(4):
            await self.start(0, 1)
            (here,), (there,) = (each.links.values() for each in self.nets[:2])
            with mock.patch.object(here, "writer") as writer:
                here.send()
            there.reader.feed_data(writer.write.call_args.args[0])
            for _ in range(turns):
                await asyncio.sleep(0)
            self.tasks[1].cancel()
            await asyncio.wait_for(self.until(lambda: not self.nets[0].links), 3)   # not SILENCE
            await self.stop(0, 1)

    async def test_records_cross_a_chain_and_recover_after_it_breaks(self):
        edge = {gibo.public("1" * 64), gibo.public("3" * 64)}
        dial = net.Net._call

        async def call(place, key):
            if {place.place.key, key} != edge:
                await dial(place, key)

        with mock.patch.object(net.Net, "_call", call):
            await self.start(0, 1, 2)
            a, _, c = self.nets
            self.assertNotIn(c.place.key, a.links)
            self.assertTrue(await a.name(PLAYERS[0], "alice", "name alice"))
            await self.until(lambda: self.same(0, 1, 2))
            await self.stop(1)
            await self.until(lambda: a.ready and c.ready and not a.links and not c.links)
            self.assertTrue(await a.name(PLAYERS[1], "bobby", "name bobby"))
            self.assertTrue(await c.name(PLAYERS[2], "carol", "name carol"))
            await self.start(1)
            await self.until(lambda: self.same(0, 1, 2))

    async def test_a_game_that_goes_on(self):
        """Who is out may spend what the game has brought, in every place, and only once."""
        await self.start(0, 1)
        a, b = self.nets[:2]
        for number in range(3):
            a.place.deed(PLAYERS[number], f"enter M p{number}", T)
        a.place.deed(PLAYERS[0], "buy PF0TT10015C001 3", T)         # 100 TP are left
        a.place.deed(PLAYERS[0], "buy PF0HT10021H003 1", T)         # and now none
        going = game(T + 100, 1, 2, 0)
        a.place.so_far(going, {3})
        tp = a.place.player(PLAYERS[0]).profile.points
        self.assertEqual((tp, a.place.player(PLAYERS[1]).profile.points), (4, 1000))
        await self.until(lambda: b.place.player(PLAYERS[0]) and
                         b.place.player(PLAYERS[0]).profile.points == 4)
        b.place.deed(PLAYERS[0], "grant-tp 96", T + 130)
        self.assertTrue(b.place.deed(PLAYERS[0], "buy PF0HT10021H003 1", T + 140))
        self.assertFalse(b.place.deed(PLAYERS[0], "buy PF0HT10021H003 1", T + 150))
        await self.until(lambda: a.place.player(PLAYERS[0]).profile.points == 0)
        a.place.seal(going)
        await self.until(lambda: self.same(0, 1) and not b.place.ledger.going)
        for one in a, b:
            self.assertEqual(one.place.ledger.going, {})
            self.assertEqual([one.place.player(key).profile.points for key in PLAYERS[:3]],
                             [0, 1006, 1005])
        place = Place(self.folders[1])
        self.addCleanup(place.db.close)
        self.assertEqual(place.ledger.book.players, b.place.ledger.book.players)

        a.place.so_far(game(T + 200, 1, 2, 0), {3})                 # its place goes, and it is over
        await self.until(lambda: b.place.ledger.going)
        await self.stop(0)
        await self.until(lambda: not b.place.ledger.going)
        self.assertEqual(b.place.player(PLAYERS[0]).profile.points, 0)

    async def test_a_name_is_given_once(self):
        await self.start(0, 1, 2)
        for turn in range(10):
            given = await asyncio.gather(*(one.name(PLAYERS[number], "same" + str(turn),
                                                    "name same" + str(turn))
                                           for number, one in enumerate(self.nets)))
            self.assertLessEqual(given.count(True), 1)
        await self.until(lambda: self.same(0, 1, 2))
        self.assertTrue(await self.nets[0].name(PLAYERS[5], "free", "name free"))

    async def test_a_player_is_in_one_place(self):
        await self.start(0, 1, 2)
        a, b, _ = self.nets
        self.assertTrue(await a.come(PLAYERS[0], "lobby"))
        self.assertFalse(await b.come(PLAYERS[0]))
        await self.until(lambda: b.find(PLAYERS[0]) == (a.place.key, "lobby"))
        a.move(PLAYERS[0], None)
        self.assertTrue(await b.come(PLAYERS[0]))
        said = []
        a.hear = lambda sender, words: said.append((sender, words))
        self.assertTrue(b.tell(a.place.key, ["hello", 1]))
        await self.until(lambda: said == [(b.place.key, ["hello", 1])])

    async def test_the_same_name_while_they_were_apart(self):
        await self.start(0)
        self.assertTrue(await self.nets[0].name(PLAYERS[0], "same", "name same"))
        await self.stop(0)
        await asyncio.sleep(1.1)
        await self.start(1)
        b = self.nets[1]
        self.assertTrue(await b.name(PLAYERS[1], "same", "name same"))
        b.place.seal(game(T * 2, 1, 2))
        await self.start(0)
        await self.until(lambda: self.same(0, 1))
        first, second = (b.place.player(key) for key in PLAYERS[:2])
        self.assertEqual((first.name, second.name, second.profile.record.wins), ("same", "", 1))
        self.assertTrue(await b.name(PLAYERS[1], "other", "name other"))

    async def test_strangers(self):
        await self.start(0)
        for said in (b"", b"GET / HTTP/1.1\r\n\r\n", b"0 1 2\n",
                     f"{self.nets[0].place.key} 5 5\n".encode(),
                     f"{gibo.public('2' * 64)} 5 5\n{'0' * 128}\n".encode()):
            reader, writer = await asyncio.open_connection("127.0.0.1", self.ports[0])
            writer.write(said)
            writer.write_eof()
            await asyncio.wait_for(reader.read(), 5)
            writer.close()
        self.assertEqual(self.nets[0].links, {})


SEEDS = [f"{number:064x}" for number in range(100, 140)]
KEYS = [gibo.public(seed) for seed in SEEDS]


def said(by, about, words, time):
    return gibo.Record("deed", time, KEYS[by], [gibo.Seat(1, 0, KEYS[about], "-", "-")],
                       deed=words).write(SEEDS[by])


def trust(by, about, time=T):
    return said(by, about, f"trust h{about}:1", time)


class WhoBelongs(unittest.TestCase):
    """0 is the first; it lets in 1, 2, 3 and 4; 1 lets in 5, and 5 lets in 6."""
    tree = [trust(0, 1), trust(0, 2), trust(0, 3), trust(0, 4), trust(1, 5, T + 9),
            trust(5, 6, T + 20)]

    def setUp(self):
        self.path = tempfile.TemporaryDirectory()
        self.addCleanup(self.path.cleanup)
        self.number = 0

    def members(self, *texts, first=(0,)):
        """As one place sees it that has heard this in some order, and some of it twice."""
        self.number += 1
        here = folder(self.path.name, str(self.number), SEEDS[first[0]],
                      {KEYS[each]: f"h{each}:1" for each in first})
        members = Members(here)
        self.addCleanup(members.db.close)
        texts = random.sample(texts, len(texts))
        members.hear(texts)
        self.assertEqual(members.hear(texts[:3]), [])
        return members

    def out(self, *texts, **how):
        members = self.members(*texts, **how)
        return {KEYS.index(key): members.until[key] - T for key, address in members.places.items()
                if address == "-"}

    def test_a_chain_leads_to_everyone(self):
        members = self.members(*self.tree)
        self.assertEqual({KEYS.index(key): address for key, address in members.places.items()},
                         {number: f"h{number}:1" for number in range(7)})
        members.hear([said(6, 6, "address new.example:2", T + 30)])
        self.assertEqual(members.places[KEYS[6]], "new.example:2")
        for wrong in (said(5, 6, "address x:1", T), said(0, 1, "trust x", T),
                      said(0, 1, "grant-tp 9", T), trust(0, 1, T + 1)[:-9] + "00000000\n"):
            with self.assertRaises(ValueError):
                members.hear([wrong])
        self.assertEqual(members.hear([trust(20, 21), trust(21, 22)]), [])      # strangers
        self.assertEqual(members.hear([trust(21, 22), trust(20, 21), trust(6, 20)]).__len__(), 3)

    def test_who_is_above_may_throw_out(self):
        doubt = f"doubt {T + 50}"
        self.assertEqual(self.out(*self.tree, said(0, 1, doubt, T + 60)), {1: 50, 5: 50, 6: 50})
        self.assertEqual(self.out(*self.tree, said(1, 6, doubt, T + 60)), {6: 50})
        self.assertEqual(self.out(*self.tree, said(5, 6, f"doubt {T + 999}", T + 60)), {6: 60})
        # Not below, not beside alone, and not in answer, whatever time it writes.
        for by, about in (5, 1), (6, 0), (1, 0), (2, 1), (4, 6):
            self.assertEqual(self.out(*self.tree, said(by, about, doubt, T + 60)), {})
        self.assertEqual(self.out(*self.tree, said(0, 1, doubt, T + 60), said(1, 0, "doubt 1", 2),
                                  said(1, 2, "doubt 1", 2)), {1: 50, 5: 50, 6: 50})
        # And it may come again; its guests too, by another way.
        self.assertEqual(self.out(*self.tree, said(0, 1, doubt, T + 60), trust(0, 1, T + 70)), {})
        self.assertEqual(self.out(*self.tree, said(0, 1, doubt, T + 60), trust(0, 5, T + 70)),
                         {1: 50})

    def test_when_the_first_is_gone_most_of_the_rest_decide(self):
        against = [said(by, 4, f"doubt {T + by}", T + 60) for by in (1, 2, 3)]
        self.assertEqual(self.out(*self.tree, against[0]), {})
        self.assertEqual(self.out(*self.tree, *against[:2]), {4: 2})
        self.assertEqual(self.out(*self.tree, *against), {4: 2})

    def test_a_crowd_of_guests_has_no_voice(self):
        """4 lets in thirty of its own, and says that they have been there for ever."""
        crowd = [trust(4, guest, 5) for guest in range(10, 40)]
        votes = [said(guest, about, "doubt 1", 9) for guest in range(10, 40) for about in (0, 1, 3)]
        self.assertEqual(self.out(*self.tree, *crowd, *votes), {})
        out = self.out(*self.tree, *crowd, *votes, said(0, 4, f"doubt {T}", T + 60))
        self.assertEqual(out, {number: 0 for number in (4, *range(10, 40))})

    def test_those_who_knew_each_other_before(self):
        self.assertEqual(self.out(trust(1, 5), said(0, 1, f"doubt {T}", T), first=(0, 1)), {})
        self.assertEqual(self.out(trust(1, 5), said(0, 1, f"doubt {T}", T),
                                  said(2, 1, f"doubt {T}", T), first=(0, 1, 2)), {1: 0, 5: 0})

    def test_what_who_is_out_has_sealed(self):
        here = folder(self.path.name, "place", SEEDS[0], {KEYS[0]: "h0:1"})
        place = Place(here)
        self.addCleanup(place.db.close)
        place.change(lambda: place.members.hear([trust(0, 1)]))
        for number in range(2):
            place.deed(PLAYERS[number], f"name p{number}", T)
        for time in T + 10, T + 20:
            record = game(time, 0, 1)
            record.judge = KEYS[1]
            place.add(record.write(SEEDS[1]))
        self.assertEqual(place.player(PLAYERS[0]).profile.record.wins, 2)
        place.change(lambda: place.members.hear([said(0, 1, f"doubt {T + 15}", T + 30)]))
        self.assertEqual(place.player(PLAYERS[0]).profile.record.wins, 1)
        late = game(T + 40, 0, 1)
        late.judge = KEYS[1]
        place.add(late.write(SEEDS[1]))
        self.assertEqual(place.player(PLAYERS[0]).profile.record.wins, 1)


class Chain(Places):
    """Places that come one after the other, each by an invitation."""
    async def asyncSetUp(self):
        await super().asyncSetUp()
        for each in self.folders:
            (each / "places").unlink()
        found(self.folders[0], f"127.0.0.1:{self.ports[0]}")

    async def enter(self, host, guest):
        """By the line that the host gives, while it runs."""
        members = Members(self.folders[host])
        line = members.invite()
        members.db.close()
        await join(self.folders[guest], line, f"127.0.0.1:{self.ports[guest]}")
        return line

    async def linked(self, *numbers):
        await self.until(lambda: all(
            len(self.nets[number].even) == len(numbers) - 1 for number in numbers))

    async def test_invited_one_after_the_other(self):
        await self.start(0)
        a = self.nets[0]
        self.assertTrue(await a.name(PLAYERS[0], "alice", "name alice"))
        with self.assertRaisesRegex(ValueError, "nobody has let"):
            found(self.folders[2], "x:1")
            (self.folders[2] / "places").write_text((self.folders[0] / "places").read_text())
            Members(self.folders[2])
        (self.folders[2] / "places").unlink()
        line = await self.enter(0, 1)
        with self.assertRaisesRegex(ValueError, "not good"):        # it was good once
            await join(self.folders[2], line, "x:1")
        await self.start(1)
        await self.linked(0, 1)
        await self.enter(1, 2)                                      # the first has not seen 2
        await self.start(2)
        await self.linked(0, 1, 2)
        self.assertTrue(self.same(0, 1, 2))
        self.nets[2].place.seal(game(T, 0, 1, 2))
        await self.until(lambda: self.same(0, 1, 2))

        await self.stop(0)                                          # the first is gone for good
        b, c = self.nets[1:]
        await self.until(lambda: len(b.links) == len(c.links) == 1 and b.ready and c.ready)
        self.assertTrue(await c.name(PLAYERS[1], "bobby", "name bobby"))
        await self.until(lambda: self.same(1, 2))
        await self.stop(1)                                          # and one is left
        await self.until(lambda: not c.links and c.ready)
        self.assertTrue(await c.name(PLAYERS[2], "carol", "name carol"))
        self.assertTrue(await c.come(PLAYERS[2]))
        for path in self.folders[0].glob("*"):                      # it lets in a new one
            path.unlink() if path.name != "key" else path.write_text("7" * 64)
        await self.enter(2, 0)
        await self.start(0)
        await self.linked(0, 2)
        self.assertTrue(self.same(0, 2))
        await self.start(1)                                         # and who was away is back
        await self.linked(0, 1, 2)
        self.assertTrue(self.same(0, 1, 2))

    async def test_out_and_moved(self):
        await self.start(0)
        await self.enter(0, 1)
        await self.start(1)
        await self.enter(1, 2)
        await self.start(2)
        await self.linked(0, 1, 2)
        a, b, _ = self.nets
        await self.stop(2)
        self.ports[2] += 1000
        members = Members(self.folders[2])
        members.say(members.key, f"address 127.0.0.1:{self.ports[2]}")
        members.db.close()
        await self.start(2)                                         # it calls, and says where it is
        c = self.nets[2]
        await self.linked(0, 1, 2)
        await self.until(lambda: a.place.places[c.place.key].endswith(str(self.ports[2])))
        members = Members(self.folders[0])
        doubt(members, c.place.key[:8], T)
        members.db.close()
        await self.until(lambda: not c.links and not c.belongs)
        self.assertFalse(c.ready)
        self.assertEqual((set(a.links), set(b.links)), ({b.place.key}, {a.place.key}))
        members = Members(self.folders[0])                          # and in again
        members.say(key_of(members, c.place.key[:9]), f"trust {members.address[c.place.key]}")
        members.db.close()
        await self.linked(0, 1, 2)
        self.assertTrue(c.ready)


if __name__ == "__main__":
    unittest.main()
