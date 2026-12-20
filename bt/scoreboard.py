"""Optional fixed seven-segment display. Records context only, never triggers a clip."""
import json
from collections import deque

import numpy as np

# top, upper right, lower right, bottom, lower left, upper left, middle
SEGMENTS = ("1111110","0110000","1101101","1111001","0110011",
            "1011011","1011111","1110000","1111111","1111011")
POINTS = ((.5,.06),(.92,.25),(.92,.75),(.5,.94),(.08,.75),(.08,.25),(.5,.5))


class Scoreboard:
    def __init__(self, path):
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        self.cells = config["digits"]
        self.threshold = config.get("threshold",160)
        if not isinstance(self.cells,dict) or not self.cells or not 0<self.threshold<255:
            raise ValueError("invalid scoreboard configuration")
        for field,boxes in self.cells.items():
            if field not in ("home","away","clock") or not 1<=len(boxes)<=4:
                raise ValueError("expected 1-4 cells per field")
            if field=="clock" and len(boxes)!=4:
                raise ValueError("clock needs MMSS")
            for x,y,r,b in boxes:
                if not (0<=x<r<=1 and 0<=y<b<=1):
                    raise ValueError("invalid digit rectangle")
        self.history = deque(maxlen=90)
        self.previous = {}

    def digit(self,image,box):
        x,y,r,b = box
        cell = image.crop((round(x*image.width),round(y*image.height),
                           round(r*image.width),round(b*image.height)))
        if cell.width<8 or cell.height<14:
            return None
        values = np.asarray(cell.convert("RGB").resize((24,40))).max(axis=2)
        bits = ""
        for u,v in POINTS:
            i,j = int(u*24),int(v*40)
            level = np.median(values[j-1:j+2,i-1:i+2])
            if abs(float(level)-self.threshold)<10:
                return None
            bits += "1" if level>=self.threshold else "0"
        return str(SEGMENTS.index(bits)) if bits in SEGMENTS else None

    def observe(self,image,now):
        row = {}
        for name,boxes in self.cells.items():
            digits = [self.digit(image,box) for box in boxes]
            if None in digits:
                continue
            value = "".join(digits)
            if name=="clock":
                if int(value[2:])>=60:
                    continue
                value = value[:2]+":"+value[2:]
            row[name] = value
        stable = {k:v for k,v in row.items() if self.previous.get(k)==v}
        self.previous = row
        self.history.append((now,stable))

    def at(self,when):
        return next((row for t,row in reversed(self.history) if 0<=when-t<=.35 and row),{})
