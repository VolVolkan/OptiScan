"""Sağ alt bildirim kutusu (toast) ve global hata yakalama."""
import re
import sys
import time
import traceback
import threading
from datetime import datetime
from PyQt6.QtCore import Qt, pyqtSignal, QTimer, QObject, QPropertyAnimation, QEasingCurve
from PyQt6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QProgressBar, QFrame,
    QGraphicsOpacityEffect
)


class BildirimToast(QFrame):
    """Sağ altta beliren, birkaç saniye sonra kendiliğinden kaybolan bildirim kutusu."""
    kapandi = pyqtSignal(object)
    TURLER = {"hata": ("#c62828", "⛔"), "uyari": ("#e65100", "⚠"), "basari": ("#2e7d32", "✅"), "bilgi": ("#1565c0", "ℹ")}
    ADIM_MS = 40

    def __init__(self, parent, baslik, mesaj, tur="hata", sure_ms=5000):
        super().__init__(parent)
        renk, ikon = self.TURLER.get(tur, self.TURLER["hata"])
        self.setObjectName("Toast"); self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True); self.setFixedWidth(370)
        self.setStyleSheet(f"""
            QFrame#Toast {{ background-color: {renk}; border-radius: 10px; border: 1px solid rgba(255,255,255,60); }}
            QLabel {{ color: #ffffff; background: transparent; border: none; }}
            QLabel#ToastBaslik {{ font-weight: bold; }}
            QPushButton#ToastKapat {{ background: transparent; color: #ffffff; border: none; font-weight: bold; padding: 0px 6px; min-width: 0px; }}
            QPushButton#ToastKapat:hover {{ background: rgba(255,255,255,50); border-radius: 4px; }}
            QProgressBar {{ background: rgba(0,0,0,60); border: none; border-radius: 2px; }}
            QProgressBar::chunk {{ background: rgba(255,255,255,200); border-radius: 2px; }}""")
        duzen = QVBoxLayout(self); duzen.setContentsMargins(14, 10, 8, 8); duzen.setSpacing(4)
        ust = QHBoxLayout(); ust.setSpacing(8)
        lbl_ikon = QLabel(ikon); lbl_baslik = QLabel(baslik); lbl_baslik.setObjectName("ToastBaslik")
        btn_kapat = QPushButton("✕"); btn_kapat.setObjectName("ToastKapat"); btn_kapat.setCursor(Qt.CursorShape.PointingHandCursor); btn_kapat.setToolTip("Kapat"); btn_kapat.clicked.connect(self.kapat)
        ust.addWidget(lbl_ikon); ust.addWidget(lbl_baslik, stretch=1); ust.addWidget(btn_kapat, alignment=Qt.AlignmentFlag.AlignTop)
        lbl_mesaj = QLabel(mesaj); lbl_mesaj.setWordWrap(True); lbl_mesaj.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.pbar = QProgressBar(); self.pbar.setFixedHeight(3); self.pbar.setTextVisible(False); self.pbar.setRange(0, max(1, sure_ms)); self.pbar.setValue(sure_ms)
        duzen.addLayout(ust); duzen.addWidget(lbl_mesaj); duzen.addWidget(self.pbar)
        self.mesaj = mesaj; self._kalan = sure_ms; self._uzerinde = False; self._kapaniyor = False
        self._efekt = QGraphicsOpacityEffect(self); self._efekt.setOpacity(0.0); self.setGraphicsEffect(self._efekt)
        self._anim = QPropertyAnimation(self._efekt, b"opacity", self); self._anim.setDuration(180); self._anim.setStartValue(0.0); self._anim.setEndValue(0.97); self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._sayac = QTimer(self); self._sayac.setInterval(self.ADIM_MS); self._sayac.timeout.connect(self._tik)

    def goster(self):
        self.show(); self.raise_(); self._anim.start(); self._sayac.start()

    def _tik(self):
        if self._uzerinde: return  # fare üstündeyken süre durur
        self._kalan -= self.ADIM_MS; self.pbar.setValue(max(0, self._kalan))
        if self._kalan <= 0: self.kapat()

    def enterEvent(self, e): self._uzerinde = True; super().enterEvent(e)
    def leaveEvent(self, e): self._uzerinde = False; super().leaveEvent(e)

    def kapat(self):
        if self._kapaniyor: return
        self._kapaniyor = True; self._sayac.stop()
        self._anim.stop(); self._anim.setStartValue(self._efekt.opacity()); self._anim.setEndValue(0.0); self._anim.setDuration(220)
        self._anim.finished.connect(self._bitti); self._anim.start()

    def _bitti(self):
        self.hide(); self.kapandi.emit(self); self.deleteLater()


class _HataKoprusu(QObject):
    """Herhangi bir thread'den gelen yakalanmamış hatayı GUI thread'ine taşır."""
    hata = pyqtSignal(str, str)

_HATA_KOPRUSU = None

def hata_koprusu():
    """Tekil hata köprüsü (QApplication oluşturulduktan sonra çağrılmalı)."""
    global _HATA_KOPRUSU
    if _HATA_KOPRUSU is None: _HATA_KOPRUSU = _HataKoprusu()
    return _HATA_KOPRUSU

def _yakalanmamis_hata(tip, deger, iz):
    if issubclass(tip, KeyboardInterrupt): sys.__excepthook__(tip, deger, iz); return
    detay = "".join(traceback.format_exception(tip, deger, iz))
    try: sys.__stderr__.write(detay)
    except Exception: pass
    if _HATA_KOPRUSU is not None:
        try: _HATA_KOPRUSU.hata.emit(f"{tip.__name__}: {deger}", detay)
        except Exception: pass

def _thread_hatasi(args): _yakalanmamis_hata(args.exc_type, args.exc_value, args.exc_traceback)


def hata_yakalayicilarini_kur():
    """Yakalanmamış hataların programı kapatması yerine bildirim olarak gösterilmesini sağlar."""
    hata_koprusu(); sys.excepthook = _yakalanmamis_hata; threading.excepthook = _thread_hatasi


class BildirimMixin:
    """Ana pencereye sağ-alt bildirim (toast) ve hata yönetimi ekler."""

    # =========================================================
    # BİLDİRİMLER (sağ alt toast) & HATA YÖNETİMİ
    # =========================================================
    def bildirim(self, mesaj, tur="hata", baslik=None, sure_ms=None):
        mesaj = str(mesaj).strip()
        if not mesaj: return
        simdi = time.monotonic(); anahtar = (tur, mesaj)
        if simdi - self._son_toastlar.get(anahtar, -99) < 2.5: return  # aynı mesajı art arda yığma
        self._son_toastlar[anahtar] = simdi
        if len(mesaj) > 400: mesaj = mesaj[:400] + "…"
        sure = sure_ms or {"hata": 6000, "uyari": 5000}.get(tur, 4000)
        toast = BildirimToast(self, baslik or self.t(f"toast_{tur}"), mesaj, tur, sure); toast.kapandi.connect(self._toast_kapandi)
        self._toastlar.append(toast)
        while len(self._toastlar) > 4: eski = self._toastlar.pop(0); eski.kapandi.disconnect(); eski.kapat()
        toast.adjustSize(); toast.goster(); self._toastlari_yerlestir()

    def _toast_kapandi(self, toast):
        if toast in self._toastlar: self._toastlar.remove(toast)
        self._toastlari_yerlestir()

    def _toastlari_yerlestir(self):
        bosluk = 16; y = self.height() - bosluk
        for toast in reversed(self._toastlar):
            toast.adjustSize(); y -= toast.height()
            toast.move(self.width() - toast.width() - bosluk, max(bosluk, y)); toast.raise_(); y -= 8

    _LOG_HATA_IPUCLARI = ("Error]", "ERROR]", "[FAILED]", "[SCAN FAILED]", "[CONNECTION LOST]", "[EMERGENCY STOP]")
    _LOG_UYARI_IPUCLARI = ("Warning]",)

    def _logdan_bildirim(self, mesaj):
        """Log satırlarındaki hata/uyarıları otomatik olarak toast'a çevirir."""
        tur = "hata" if any(k in mesaj for k in self._LOG_HATA_IPUCLARI) else ("uyari" if any(k in mesaj for k in self._LOG_UYARI_IPUCLARI) else None)
        if tur is None: return
        etiket = re.search(r"\[([^\]]+)\]", mesaj); baslik = etiket.group(1).title() if etiket else None
        temiz = re.sub(r"^(>>>\s*)?(\[[^\]]+\]\s*)+", "", mesaj).strip() or mesaj
        self.bildirim(temiz, tur, baslik=baslik)

    def _beklenmeyen_hata(self, kisa, detay):
        try:
            with open(self.oturum_log_dosyasi, "a", encoding="utf-8") as f: f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [UNEXPECTED ERROR]\n{detay}\n")
        except Exception: pass
        try: self.txt_log.append(f"[{datetime.now().strftime('%H:%M:%S')}] [Unexpected Error] {kisa}")
        except Exception: pass
        self.bildirim(f"{kisa}\n(Ayrıntı log dosyasında)" if self.dil == "TR" else f"{kisa}\n(Details in log file)", "hata", baslik=self.t("toast_unexpected"), sure_ms=9000)

    def _kisayol_tikla(self, btn, neden):
        """Kısayol pasif bir butona basarsa sessiz kalma, nedenini göster."""
        if btn.isEnabled(): btn.click(); return
        self.bildirim(neden() if callable(neden) else neden, "hata")

    def _neden_baslat(self):
        if not self.arduino_thread.dinliyor: return self.t("msg_connect_ard")
        if self.tarama_aktif: return self.t("toast_scan_running")
        return self.t("msg_connect_ard")

    def _neden_durdur(self):
        return self.t("msg_connect_ard") if not self.arduino_thread.dinliyor else self.t("toast_no_scan")
