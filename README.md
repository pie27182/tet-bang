# tet-bang

방: a place to play, one of many. All places are equal and there is no main one. They are always connected,
and each has everything: players, nicknames, 내공, TP and things. If only one is left, everything works there.

**Here:** records, kept and passed on, and what places have to agree on: who has a name, and who is where. **Not here:**
what a record is worth ([naegong]), what clients say ([gate]), passwords.

    mkdir place
    gibo key place/key
    bang found place play.example.org:15010     the first place; or, with an invitation from any other,
    bang join place INVITATION play.example.org:15010
    bang place 0.0.0.0:15010

## Who belongs together

There is no list. `bang invite place` gives one line for one new place, good once and for a week. Who comes with it is
let in, and all others hear so. So each place was let in by another, back to the first, and a chain of signatures leads
to everyone. It holds when the first is gone, and each place may let in others. `bang places place` shows it.

Whoever belongs here is believed: it says who won the games there. So invite only people whom you trust.

`bang doubt place PLACE` takes that back: it is out, and whom it let in. Who may do it:

| | |
|---|---|
| who let it in, or is further up in its chain | at once |
| those whom the same place let in | once most of them say so, two at least |
| anybody else | no, it changes nothing |

Why not a vote of all: there is no clock and no judge above the places, so a place can let in a hundred of its own and
write that they were there long ago. Here they can only vote on each other, and who is thrown out cannot answer by
throwing out the one who did it. [Backdating and crowds like that][attacks] are what such systems fail by.
`bang doubt place PLACE 2027-02-01` also undoes what it has sealed since that day. `bang trust` lets it in again.

What this cannot do: nobody is above the first place, so keep a copy of its key, where nobody else gets it. With that
and an invitation from any other it comes back as what it was, by `bang join`; not by `bang found`, which begins on its
own. If the key is gone, too, and had let in only one or two, nobody can throw those out.

Places from before there were invitations have the same lines `KEY HOST:PORT` in the file `places`. They go on so, as if
all of them had been the first; `-` in place of an address is one that is gone. Who comes later needs no line there.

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
| `bang/members.py` | who belongs to us, and who is out |
| `bang/net.py` | the links between places, and the questions that all of them answer |
| `test.py` | `python3 -m unittest`, with three places on this computer |

A part of [tet-pcbang](https://github.com/pie27182/tet-pcbang), which has the map and [the rules for changes][rules].

[attacks]: https://arxiv.org/html/2601.22963v1
[gate]: https://github.com/pie27182/tet-gate
[naegong]: https://github.com/pie27182/tet-naegong
[rules]: https://github.com/pie27182/tet-pcbang/blob/main/CONTRIBUTING.md
