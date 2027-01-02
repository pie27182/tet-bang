import asyncio
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import gibo
import naegong

from bang import Ledger, Place, net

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
        self.assertEqual([again.player(key, paid + 2).profile.points for key in PLAYERS[:3]], [1300, 1230, 1100])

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


class ManyPlaces(unittest.IsolatedAsyncioTestCase):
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
            self.nets[number] = net.Net(Place(self.folders[number]))
            self.tasks[number] = asyncio.create_task(
                self.nets[number].run("127.0.0.1", self.ports[number]))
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


if __name__ == "__main__":
    unittest.main()
