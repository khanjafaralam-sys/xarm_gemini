#!/bin/bash
# Runs ON THE PI: lists cameras and tests which /dev/video* OpenCV can read.
echo "== USB devices =="; lsusb
echo; echo "== V4L2 devices =="; v4l2-ctl --list-devices 2>&1
echo; echo "== /dev/video* =="; ls -l /dev/video* 2>&1
echo; echo "== Processes holding a video device =="
sudo fuser -v /dev/video* 2>&1 | grep -v "^$" || echo "none"
echo; echo "== OpenCV read test =="
sudo python3 - <<'EOF'
import glob, re, cv2
cv2.setLogLevel(0) if hasattr(cv2, "setLogLevel") else None
for dev in sorted(glob.glob("/dev/video*"), key=lambda d: int(re.sub(r"\D", "", d))):
    cap = cv2.VideoCapture(dev, cv2.CAP_V4L2)
    ok, frame = cap.read() if cap.isOpened() else (False, None)
    shape = frame.shape if ok else None
    cap.release()
    print("CAMTEST %-14s opened=%-5s frame=%s" % (dev, ok or cap.isOpened(), shape))
EOF
echo "CAMCHECK_DONE"
