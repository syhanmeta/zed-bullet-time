"""Offline chessboard calibration for one fixed FreeD zoom/focus setting."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np


def measure(folder,cols,rows):
    grid = np.zeros((cols*rows,3),np.float32)
    grid[:,:2] = np.mgrid[:cols,:rows].T.reshape(-1,2)
    views = []
    size = None
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() not in (".jpg",".jpeg",".png"):
            continue
        image = cv2.imdecode(np.fromfile(path,np.uint8),cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise ValueError(f"Cannot read {path.name}")
        size = size or image.shape[::-1]
        if image.shape[::-1]!=size:
            raise ValueError("Mixed resolutions")
        ok,pts = cv2.findChessboardCornersSB(image,(cols,rows))
        if not ok:
            continue
        pts = pts.reshape(-1,2)
        if all(np.linalg.norm(pts-v,axis=1).mean()>size[0]*.015 for v in views):
            views.append(pts)
    if len(views)<10:
        raise ValueError("Need 10+ different chessboard views")
    pts = np.vstack(views).reshape(-1,2)
    if (np.ptp(pts,axis=0)/size<.70).any():
        raise ValueError("Cover more of the image including edges")
    rms,K,d,rot,t = cv2.calibrateCamera([grid]*len(views),views,size,None,None,flags=cv2.CALIB_FIX_K3)
    normals = np.array([cv2.Rodrigues(r)[0][:,2] for r in rot])
    if np.ptp(normals[:,:2],axis=0).min()<.2:
        raise ValueError("Vary board tilt in both axes")
    errors = [np.sqrt(np.mean(np.sum((cv2.projectPoints(grid,r,a,K,d)[0].reshape(-1,2)-v)**2,axis=1)))
              for r,a,v in zip(rot,t,views)]
    if not (0<=rms<=1.5 and max(errors)<=2.5 and np.isfinite(d).all()):
        raise ValueError("Unreliable reprojection. Recapture at fixed zoom/focus")
    return dict(size=size,f=[K[0,0],K[1,1]],c=K[:2,2].tolist(),coeff=d.ravel().tolist(),
                rms=rms,views=len(views),worst_view_px=float(max(errors)))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    for key in ("cols","rows","camera_id","zoom","focus"):
        parser.add_argument("--"+key.replace("_","-"),type=int,required=True)
    parser.add_argument("--nodal-mm",nargs=3,type=float,default=[0,0,0],
                        help="Measured pivot to optical centre, right/down/forward in mm")
    args = parser.parse_args()
    result = measure(args.images,args.cols,args.rows)
    result.update(nodal_mm=args.nodal_mm,camera_id=args.camera_id,zoom=args.zoom,focus=args.focus)
    with args.out.open("x",encoding="utf8") as f:
        json.dump(result,f,indent=2,allow_nan=False)
    print(result)
