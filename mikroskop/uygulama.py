"""Programın giriş noktası."""
import os
import sys
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication
from .ana_pencere import MikroskopTarayiciApp
from .bildirim import hata_yakalayicilarini_kur


def _ikon_yolu():
    """Pencere ikonunu bul: derlenmiş pakette _MEIPASS içinde, kaynakta derleme/ klasöründe."""
    adaylar = []
    if getattr(sys, "frozen", False):
        taban = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        adaylar += [os.path.join(taban, "OptiScan.ico"), os.path.join(taban, "OptiScan.png")]
    kok = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    adaylar += [os.path.join(kok, "derleme", "OptiScan.ico"), os.path.join(kok, "derleme", "OptiScan.png")]
    if os.name != "nt":  # Linux'ta png daha temiz görünür
        adaylar.sort(key=lambda y: not y.endswith(".png"))
    return next((y for y in adaylar if os.path.exists(y)), None)


def main():
    if os.name == "nt":
        # Windows görev çubuğunun python.exe yerine OptiScan ikonunu göstermesi için
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OptiScan.Mikroskop")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("OptiScan")
    # Wayland'de (KDE/GNOME) başlık çubuğu ikonu .desktop dosyasıyla eşleştirilir
    app.setDesktopFileName("OptiScan")
    ikon = _ikon_yolu()
    if ikon:
        app.setWindowIcon(QIcon(ikon))
    hata_yakalayicilarini_kur()
    pencere = MikroskopTarayiciApp()
    if ikon:
        pencere.setWindowIcon(QIcon(ikon))
    pencere.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
