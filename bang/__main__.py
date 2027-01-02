"""bang FOLDER HOST:PORT                   keep the records of all places, without players here
bang export FOLDER                     all records, as text

Who belongs together (the first two are for a new place, which has nothing but a key yet):
bang found FOLDER HOST:PORT            it is the first
bang join FOLDER INVITATION HOST:PORT  it comes to the others; HOST:PORT is where they find it
bang invite FOLDER                     an invitation, good once and for a week
bang doubt FOLDER PLACE [YYYY-MM-DD]   it is out, and whom it let in; what it has sealed since that
                                       day (UTC) does not count; without a day: since now
bang trust FOLDER PLACE                it is in, or in again
bang move FOLDER HOST:PORT             this place has another address
bang places FOLDER                     who let in whom
PLACE is its host, or how its key begins."""
import asyncio
import logging
import sys
import time
from calendar import timegm
from math import inf
from pathlib import Path

import gibo

from . import Place
from .members import ADDRESS, Members, join, key_of, show
from .net import Net


def found(folder: str, address: str) -> None:
    here = Path(folder)
    if not ADDRESS.fullmatch(address):
        raise ValueError(f"this is no address: {address}")
    with open(here / "places", "x") as file:
        file.write(f"{gibo.public(gibo.read_key(here / 'key'))} {address}\n")


def doubt(members: Members, place: str, since: float) -> None:
    key = key_of(members, place)
    if key == members.key:
        raise ValueError("a place does not doubt itself")
    members.say(key, f"doubt {int(since)}")
    members.look()
    if members.until[key] == inf:
        print("Said. But this place has not let it in, nor anybody through whom it came. It is out "
              "once most of those say so whom the same place let in, or one above them.")


def main() -> None:
    logging.basicConfig(level="INFO", format="%(asctime)s %(message)s")
    try:
        match sys.argv[1:]:
            case ["export", folder]:
                for text, in Place(folder).db.execute("SELECT text FROM records ORDER BY time, id"):
                    print(text)
            case ["found", folder, address]:
                found(folder, address)
            case ["join", folder, invitation, address]:
                asyncio.run(join(folder, invitation, address))
            case ["invite", folder]:
                print(Members(folder).invite())
            case ["doubt", folder, place]:
                doubt(Members(folder), place, time.time())
            case ["doubt", folder, place, day]:
                doubt(Members(folder), place, timegm(time.strptime(day, "%Y-%m-%d")))
            case ["trust", folder, place]:
                members = Members(folder)
                key = key_of(members, place)
                members.say(key, f"trust {members.address[key]}")
            case ["move", folder, address]:
                members = Members(folder)
                members.say(members.key, f"address {address}")
            case ["places", folder]:
                print(show(Members(folder)))
            case [folder, address]:
                host, _, port = address.rpartition(":")
                asyncio.run(Net(Place(folder)).run(host, int(port)))
            case _:
                sys.exit(__doc__)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as wrong:
        sys.exit(f"bang: {wrong}")


if __name__ == "__main__":
    main()
