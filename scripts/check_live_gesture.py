"""Opt-in laptop camera rehearsal. No clicks, enrollment, display, network or recordings."""
import base64
import ctypes
from ctypes.wintypes import POINT
import time

from zeno.desktop import DesktopWindows
from zeno import hand_tracking,face_greeting


def main():
    import cv2
    import sys
    hand_only = "--hand-only" in sys.argv
    user = ctypes.windll.user32
    bridge = DesktopWindows(None, "")
    def cursor():
        p = POINT()
        if not user.GetCursorPos(ctypes.byref(p)):
            raise OSError("Desktop cursor unavailable")
        return p.x,p.y
    width,height = (user.GetSystemMetrics(i)-1 for i in (0,1))
    def held():
        return any(user.GetAsyncKeyState(k)&0x8000 for k in (1,2,4,0x77,27))
    def jpeg(image):
        return base64.b64encode(cv2.imencode(".jpg",image,[cv2.IMWRITE_JPEG_QUALITY,75])[1]).decode()
    print("hand detector",hand_tracking.status()["state"],flush=True)
    cam = cv2.VideoCapture(0,cv2.CAP_DSHOW)
    if not cam.isOpened():
        cam.release()
        cam=cv2.VideoCapture(0)
    counts=dict(frames=0,hands=0,pinches=0,moved=0,held=0)
    saved=None
    face=None
    match=False
    last=None
    try:
        if not cam.isOpened():
            raise RuntimeError("Webcam did not open")
        print("Camera opened",flush=True)
        start=time.monotonic()
        while time.monotonic()-start<30:
            if held():
                break
            ok,img=cam.read()
            if not ok: break
            counts["frames"]+=1
            if not hand_only and not match and counts["frames"] in (5,12,25,45,75,110):
                try:
                    data=face_greeting.feature(jpeg(cv2.resize(img,(640,480))))
                    if face is None:
                        face=data
                    else:
                        match=bool(float(face @ data)>=0.48)
                except ValueError:
                    pass
            frame=cv2.resize(img,(480,360))
            hand=hand_tracking.detect_preview(jpeg(frame))
            if counts["frames"]==1: print("Detector running",flush=True)
            if not hand["hand"]: continue
            counts["hands"]+=1
            if counts["hands"]<3: continue
            if saved is None:
                saved=last=cursor()
                if not (0<=saved[0]<=width and 0<=saved[1]<=height):
                    saved=None
                    break
                bridge.enable_cursor(True)
            if cursor()!=last or held(): break
            if hand.get("pinch"):
                counts["pinches"]+=1
                if cursor()==last: counts["held"]+=1
                continue
            x=min(width,max(0,saved[0]+round((.5-hand["x"])*60)))
            y=min(height,max(0,saved[1]+round((hand["y"]-.5)*44)))
            if not bridge.move_cursor(x/width,y/height): break
            new=cursor()
            if new!=last and abs(new[0]-x)<=1 and abs(new[1]-y)<=1: counts["moved"]+=1
            last=new
            time.sleep(.049)
    finally:
        bridge.enable_cursor(False)
        cam.release()
        if saved and last==cursor() and not held():
            user.SetCursorPos(*saved)
        print(counts,"face detected",face is not None,"same session match",match,
              "camera released",not cam.isOpened(),"cursor disabled",not bridge.move_cursor(0,0),flush=True)


if __name__=="__main__":
    main()
