import json
import zlib
from pathlib import Path

from engine.common.marketdata.orderbook import BookResult, OrderBook

FIXTURE = Path(__file__).parent.parent / "fixtures" / "ob_updates_btcusd_testnet.json"


def load():
    return json.loads(FIXTURE.read_text())


def test_real_testnet_messages_pass_checksum():
    msgs = load()
    assert msgs[0]["action"] == "snapshot" and len(msgs) >= 20
    book = OrderBook("BTCUSD")
    for m in msgs:
        assert book.apply(m) is BookResult.OK
    assert book.seq == msgs[-1]["seq"]
    assert book.best_bid() < book.best_ask()


def test_seq_gap_requests_resync():
    msgs = load()
    book = OrderBook("BTCUSD")
    book.apply(msgs[0])
    assert book.apply(msgs[2]) is BookResult.RESYNC_SEQ_GAP
    assert not book.ready


def test_update_before_snapshot():
    msgs = load()
    assert OrderBook("BTCUSD").apply(msgs[1]) is BookResult.RESYNC_NOT_READY


def test_corrupted_update_fails_checksum():
    msgs = load()
    book = OrderBook("BTCUSD")
    book.apply(msgs[0])
    bad = dict(msgs[1])
    bad["a"] = [*bad.get("a", []), ["1.0", "999"]]  # a level the exchange never sent
    assert book.apply(bad) is BookResult.RESYNC_CHECKSUM


def test_docs_example():
    book = OrderBook("X", verify_checksum=False)
    book.apply(
        {
            "action": "snapshot",
            "seq": 1,
            "a": [["16919.0", "1087"], ["16919.5", "1193"], ["16920.0", "510"]],
            "b": [["16918.0", "602"], ["16917.5", "1792"], ["16917.0", "2039"]],
        }
    )
    assert (
        book.apply(
            {
                "action": "update",
                "seq": 2,
                "a": [["16919.0", "0"], ["16919.5", "710"]],
                "b": [["16918.5", "304"]],
            }
        )
        is BookResult.OK
    )
    assert book.asks(10) == [("16919.5", "710"), ("16920.0", "510")]
    assert book.bids(2) == [("16918.5", "304"), ("16918.0", "602")]
    expected = "16919.5:710,16920.0:510|16918.5:304,16918.0:602,16917.5:1792,16917.0:2039"
    assert book.checksum() == zlib.crc32(expected.encode())


def test_error_action():
    book = OrderBook("X")
    assert book.apply({"action": "error", "symbol": "X", "msg": "x"}) is BookResult.RESYNC_ERROR
    assert BookResult.RESYNC_ERROR.needs_resync and not BookResult.OK.needs_resync
