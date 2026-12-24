"""USB mikroskop kamera thread'i."""
import os
import time
import cv2
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage


class KameraThread(QThread):
    yeni_kare = pyqtSignal(QImage); kamera_ariza = pyqtSignal(str)
    def __init__(self, kamera_index=0, genislik=1280, yukseklik=720): super().__init__(); self.kamera_index = kamera_index; self.genislik = genislik; self.yukseklik = yukseklik; self.calisiyor = True; self.cap = None; self.son_bgr_kare = None
    def run(self):
        self.cap = cv2.VideoCapture(self.kamera_index, cv2.CAP_DSHOW if os.name == 'nt' else cv2.CAP_V4L2)
        if not self.cap.isOpened(): self.kamera_ariza.emit(f"Failed to open camera index {self.kamera_index}!"); return
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG')); self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.genislik); self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.yukseklik)
        hata_sayaci = 0
        while self.calisiyor:
            ret, frame = self.cap.read()
            if ret and frame is not None:
                hata_sayaci = 0; self.son_bgr_kare = frame.copy(); rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB); h, w, ch = rgb.shape
                self.yeni_kare.emit(QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy())
            else:
                hata_sayaci += 1
                if hata_sayaci >= 15: self.kamera_ariza.emit("USB Microscope disconnected!"); break
                time.sleep(0.03)
        if self.cap: self.cap.release()
    def fotograf_kaydet(self, dosya_yolu, kalite=95):
        if self.son_bgr_kare is not None:
            cv2.imwrite(dosya_yolu, self.son_bgr_kare, [cv2.IMWRITE_JPEG_QUALITY, kalite]) if dosya_yolu.lower().endswith(".jpg") else cv2.imwrite(dosya_yolu, self.son_bgr_kare)
            return True
        return False
    def ayar_guncelle(self, prop_id, deger):
        if self.cap and self.cap.isOpened(): self.cap.set(prop_id, deger)
    def durdur(self): self.calisiyor = False; self.wait()
