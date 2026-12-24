"""Arduino seri haberleşme thread'i."""
import time
import serial
import serial.tools.list_ports
from PyQt6.QtCore import QThread, pyqtSignal


class ArduinoThread(QThread):
    log_sinyali = pyqtSignal(str); fotograf_cekim_istegi = pyqtSignal(int, int); grid_bilgisi = pyqtSignal(int, int)
    islem_tamamlandi = pyqtSignal(bool, str); baglanti_durumu = pyqtSignal(bool); baglanti_koptu = pyqtSignal(str)
    def __init__(self): super().__init__(); self.ser = None; self.dinliyor = False
    def baglan(self, port, baud=115200):
        try:
            self.ser = serial.Serial(port, baud, timeout=0.05); time.sleep(2.0); self.ser.reset_input_buffer()
            self.dinliyor = True; self.baglanti_durumu.emit(True); self.log_sinyali.emit(f"[System] Connected to serial port {port}."); self.start(); return True
        except Exception as e:
            self.log_sinyali.emit(f"[Serial Error] {port} açılamadı: {e}")
            self.baglanti_durumu.emit(False); return False
    def run(self):
        while self.dinliyor and self.ser and self.ser.is_open:
            try:
                if self.ser.in_waiting > 0:
                    satir = self.ser.readline().decode('utf-8', errors='ignore').strip()
                    if not satir: continue
                    try:
                        if satir.startswith("GRID_INFO:"): p = satir.replace("GRID_INFO:", "").split(","); self.grid_bilgisi.emit(int(p[0]), int(p[1]))
                        elif satir.startswith("CAPTURE:"): p = satir.replace("CAPTURE:", "").split(","); self.fotograf_cekim_istegi.emit(int(p[0]), int(p[1]))
                        elif satir.startswith("HOME_DONE"): self.islem_tamamlandi.emit(True, satir)
                        elif satir.startswith("HOME_ABORTED") or satir.startswith("HATA"):
                            self.log_sinyali.emit(f"[Arduino Error] {satir}"); self.islem_tamamlandi.emit(False, satir)
                        else: self.log_sinyali.emit(f"[Arduino] {satir}")
                    except (ValueError, IndexError):
                        # Bozuk/yarım satır bağlantıyı koparmasın; sadece raporla
                        self.log_sinyali.emit(f"[Serial Warning] Bozuk veri yok sayıldı: {satir[:60]}")
                else: time.sleep(0.005)
            except Exception as e:
                if self.dinliyor: self.dinliyor = False; self.baglanti_koptu.emit(f"Connection lost: {e}")
                break
    def komut_gonder(self, metin):
        if self.ser and self.ser.is_open:
            try: self.ser.write(f"{metin}\n".encode('utf-8')); self.ser.flush()
            except Exception as e:
                if self.dinliyor: self.dinliyor = False; self.baglanti_koptu.emit(f"Komut gönderilemedi ({metin}): {e}")
    def next_gonder(self): self.komut_gonder("NEXT")
    def ping_gonder(self): self.komut_gonder("PING")
    def tarama_gonder(self, x_cm, y_cm, x_adim_mm, y_adim_mm):
        if self.ser and self.ser.is_open:
            try: self.ser.reset_input_buffer()
            except Exception: pass
            self.komut_gonder(f"{x_cm:.2f},{y_cm:.2f},{x_adim_mm:.2f},{y_adim_mm:.2f}")

    def stop_gonder(self, sebep="User STOP"): self.komut_gonder("STOP")
    def duraklat_gonder(self): self.komut_gonder("PAUSE")
    def devam_gonder(self): self.komut_gonder("RESUME")
    def acil_stop_gonder(self): self.komut_gonder("ESTOP")

    def baglantiyi_kes(self):
        self.dinliyor = False
        try:
            if self.ser and self.ser.is_open: self.komut_gonder("STOP"); time.sleep(0.2); self.ser.close()
        except Exception as e: self.log_sinyali.emit(f"[Serial Warning] Port kapatılırken sorun: {e}")
        self.dinliyor = False; self.baglanti_durumu.emit(False)
