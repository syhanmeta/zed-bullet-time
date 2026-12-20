"""Track editor acknowledgements separately from network connectivity."""
import struct

ACK = struct.Struct("!4sQB")


class Receipts:
    def __init__(self, delay):
        self.delay = delay
        self.sent = {}
        self.partial = bytearray()
        self.history = ()

    def record(self, seq, stamp, sent):
        self.sent[seq] = stamp,sent
        if len(self.sent)>256:
            del self.sent[next(iter(self.sent))]

    def accept(self, data, now):
        self.partial.extend(data)
        while len(self.partial)>=ACK.size:
            magic,seq,flags = ACK.unpack_from(self.partial)
            del self.partial[:ACK.size]
            if magic!=b"ORA1" or flags not in (0,1,3,7):
                raise ValueError("invalid editor acknowledgement")
            if seq not in self.sent or (self.history and seq<=self.history[-1][0]):
                continue
            stamp,sent = self.sent.pop(seq)
            if now<sent or now-sent>.75 or now-stamp>self.delay+1:
                continue
            self.history = (*self.history[-89:],(seq,now,stamp,sent,flags))

    def status(self, now):
        rows = self.history
        if not rows:
            return dict(state="waiting")
        seq,when,stamp,sent,flags = rows[-1]
        age = now-when
        period = rows[-1][1]-rows[0][1]
        return dict(state="stale" if age>.75 else "drawn",sequence=seq,
                    age_ms=round(age*1000,1),camera=bool(flags&4),rear=bool(flags&1),freed=bool(flags&2),
                    total_ms=round((when-stamp)*1000,1),ack_ms=round((when-sent)*1000,1),
                    fps=round((len(rows)-1)/period,1) if period>.1 else None,
                    skipped=seq-rows[0][0]+1-len(rows),samples=len(rows))
