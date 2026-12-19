"""Stage geometry in UE centimetres, centred at performer waist height."""
import math
import random
import struct

VIEWS = {
    "front": (0, 340, 22),
    "wing": (280, 210, 55),
    "balcony": (-145, 470, 170),
    "back": (0, -370, 60),
}


def performers(raw, radius):
    limit = (radius*1000)**2
    for x,y,z,r,g,b,_ in struct.iter_unpack("<hhhBBBB",raw):
        if -945 < y < 2500 and x*x+z*z <= limit:
            yield x*.1,z*.1,y*.1,r,g,b


def venue():
    """A round LED stage with concentric catwalks and tiered audience lights."""
    rng = random.Random(77)
    pink,ice = (255,46,143),(54,196,255)
    for radius in range(4,325,4):
        count = round(math.tau*radius/4)
        for i in range(count):
            a = math.tau*i/count
            c = (37,24,60) if radius<206 else (22,15,46)
            if radius in (124,204,216,320):
                c = pink if radius in (124,216) else ice
            elif radius>212 and i%max(1,count//24)==0:
                c = (58,32,90)
            yield radius*math.sin(a),radius*math.cos(a),-100,*c
    for row in range(15):
        radius = 740+row*37
        for i in range(320):
            if i%40<4:
                continue
            a = math.tau*(i+rng.random()*.7)/320
            h = -85+row*16+rng.uniform(-7,7)
            c = rng.choice((pink,ice,(123,68,255),(255,193,240)))
            for j in range(3):
                yield radius*math.sin(a)+j,radius*math.cos(a),h+j*3,*c
    for k in range(16):
        a = math.tau*(k+.5)/16
        for i in range(90):
            for j in (-1,1):
                radius = 660+j*6
                yield radius*math.sin(a),radius*math.cos(a),-100+4*i,*(pink if k%2 else ice)
    for i in range(1000):
        a = math.tau*i/1000
        for h in (256,268):
            yield 660*math.sin(a),660*math.cos(a),h,*(pink if h==256 else ice)
