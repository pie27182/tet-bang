"""bang FOLDER HOST:PORT       keep the records of the other places, without players of its own
bang export FOLDER         all records, as text"""
import asyncio
import logging
import sys

from . import Place
from .net import Net


def main() -> None:
    logging.basicConfig(level="INFO", format="%(asctime)s %(message)s")
    try:
        match sys.argv[1:]:
            case ["export", folder]:
                for text, in Place(folder).db.execute("SELECT text FROM records ORDER BY time, id"):
                    print(text)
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
