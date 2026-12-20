"""Fixed-camera court boundary. The bottom centre of each detection is the foot proxy."""
import math


def cross(a,b,p):
    return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])


def polygon(coords):
    if len(coords)!=8 or not all(math.isfinite(n) and 0<=n<=1 for n in coords):
        raise ValueError("court zone expects four normalized x,y pairs")
    points = list(zip(coords[::2],coords[1::2]))
    turns = [cross(points[i-2],points[i-1],points[i]) for i in range(4)]
    if not (min(turns)>1e-6 or max(turns)<-1e-6):
        raise ValueError("specify a convex court perimeter in order")
    return points if turns[0]>0 else points[::-1]


def inside(zone,box):
    x,y,r,b = box[:4]
    foot = ((x+r)/2,b)
    return all(cross(zone[i-1],zone[i],foot)>=-1e-9 for i in range(4))


class ZonePicker:
    def __init__(self,canvas,hint):
        self.canvas,self.hint = canvas,hint
        self.coords = []
        self.active = False

    def start(self):
        self.clear()
        self.active = True
        self.hint.configure(text="코트 외곽 네 모서리를 순서대로 클릭하세요. 점프 여유를 두세요.")

    def clear(self):
        self.coords.clear()
        self.active = False
        self.canvas.delete("court-zone")
        self.hint.configure(text="영역 해제 · 전체 화면을 분석합니다.")

    def add(self,x,y,w,h):
        if not self.active or not (0<=x<=w and 0<=y<=h):
            return
        self.coords.extend([x/w,y/h])
        points = [v*(h if i%2 else w) for i,v in enumerate(self.coords)]
        if len(points)==8:
            try:
                polygon(self.coords)
            except ValueError:
                self.clear()
                self.active = True
                self.hint.configure(text="모서리가 겹치거나 교차합니다. 네 점을 다시 찍으세요.")
                return
            self.active = False
            points += points[:2]
            self.hint.configure(text="코트 영역 지정 완료 · 필요한 경우 림 양 끝을 드래그하세요.")
        self.canvas.create_oval(x-4,y-4,x+4,y+4,fill="#74e7bb",tags="court-zone")
        if len(points)>=4:
            self.canvas.create_line(*points,width=2,fill="#74e7bb",tags="court-zone")
