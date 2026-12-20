"""Optional local image measurements in detector coordinates."""
import cv2
import numpy as np


def backboard(gray, hoop):
    if not hoop or hoop[2] < .55:
        return None
    h,w = gray.shape
    u,v = hoop[0]*w,hoop[1]*h
    contours,_ = cv2.findContours(cv2.Canny(gray,60,150),cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        quad = cv2.approxPolyDP(contour,.03*cv2.arcLength(contour,True),True)
        if len(quad)!=4 or not cv2.isContourConvex(quad):
            continue
        x,y,a,b = cv2.boundingRect(quad)
        if (.045*w<a<.38*w and 1.1<a/b<2.2 and abs(x+a/2-u)<.32*a
                and abs(y+b-v)<.4*b and cv2.contourArea(quad)>.65*a*b):
            candidates.append((a,[x/w,y/h,(x+a)/w,(y+b)/h]))
    return max(candidates)[1] if candidates else None


class JointFlow:
    """First-frame named points, dropped on failed forward/backward check."""
    def __init__(self,seeds):
        if not isinstance(seeds,dict) or any(
                not isinstance(p,list) or len(p)!=2 or
                not all(isinstance(v,(int,float)) and 0<=v<1 for v in p)
                for p in seeds.values()):
            raise ValueError("BT_COURT_JOINTS expects named normalized [x,y] pairs")
        self.previous = None
        self.points = seeds

    def update(self,gray):
        scale = np.array(gray.shape[::-1],np.float32)
        if self.previous is not None and self.previous.shape!=gray.shape:
            self.points = {}
        if self.previous is not None and self.points:
            p = np.array(list(self.points.values()),np.float32)*scale
            q,ok,_ = cv2.calcOpticalFlowPyrLK(self.previous,gray,p,None)
            r,back,_ = cv2.calcOpticalFlowPyrLK(gray,self.previous,q,None)
            self.points = {name:(q[i]/scale).tolist() for i,name in enumerate(self.points)
                           if ok[i,0] and back[i,0] and np.linalg.norm(r[i]-p[i])<1.5
                           and np.all((q[i]>=0)&(q[i]<scale))}
        self.previous = gray
        return self.points
