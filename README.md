# tet-bang

방: a place to play, one of many. All places are equal and there is no main one. They are always connected,
and each has everything: players, nicknames, 내공, TP and things. If only one is left, everything works there.

**Here:** records, kept and passed on, and what places have to agree on: who has a name, and who is where. **Not here:**
what a record is worth ([naegong]), what clients say ([gate]), passwords.

    mkdir place
    gibo key place/key                      shows the public half
    nano place/places                       a line for every place, this one too
    bang place 0.0.0.0:15010

`places` is the same everywhere, and can be changed while it runs:

    a09aa5f4... play.example.org:15010
    17cb79fb... friend.example:15010
    d04ab232... -                           it is gone for good, but its games count

Whoever is on that list is believed: it says who won the games there. So it should have only places of people
whom you trust.

[gate] has a place inside. This program alone is good for one more copy. `bang export place` prints all
records as text, for `gibo check`.

## What happens

| | |
|---|---|
| a game ends, somebody buys something | the record goes to every place at once |
| somebody is out of a game that goes on | what it has brought them is theirs in every place at once; the record comes when the game is over |
| a new nickname | every place that is there has to agree that nobody has it |
| a player comes in | every place that is there has to say that it is not there |
| a place does not answer | after 15 seconds at the most the others go on without it |
| it is back | it gets what it has missed first, and then lets players in |

Two places may live and not see each other. A third one that both see relays the finished records between them. If
there is none for long, two players may take the same nickname. Then the first has it, and the other
keeps all else and chooses another one. TP that were spent on both sides are spent once: what came second
does nothing if there are too few. A game that goes on in a place that falls is lost, with what it has
brought.

Records that come late go where they belong by their time, so all places count the same. They are text in
one SQLite file, `records.db`, which can be copied while nothing runs. At the start all are counted: 20,000
games take about four seconds.

Needs Python 3.10 or later and [tet-naegong][naegong] and nothing else:

    pip install git+https://github.com/pie27182/tet-bang

What goes between places is proven to be from them, but is not secret. There are no passwords in it.

| | |
|---|---|
| `bang/__init__.py` | a place: its records in SQLite, and the players as they make them, late ones too |
| `bang/net.py` | the links between places, and the questions that all of them answer |
| `test.py` | `python3 -m unittest`, with three places on this computer |

A part of [tet-pcbang](https://github.com/pie27182/tet-pcbang), which has the map and [the rules for changes][rules].

[gate]: https://github.com/pie27182/tet-gate
[naegong]: https://github.com/pie27182/tet-naegong
[rules]: https://github.com/pie27182/tet-pcbang/blob/main/CONTRIBUTING.md
