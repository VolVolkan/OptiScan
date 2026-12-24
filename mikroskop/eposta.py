"""SMTP ile rapor maili gönderen thread."""
import os
import smtplib
import mimetypes
from email.message import EmailMessage
from PyQt6.QtCore import QThread, pyqtSignal


class EmailRaporThread(QThread):
    log_sinyali = pyqtSignal(str)
    sonuc_sinyali = pyqtSignal(str, bool, str)  # kaynak, başarılı mı, mesaj
    MAX_EK_MB = 20.0

    def __init__(self, smtp_ayar, alici, konu, icerik, ek_dosya=None, html=None, kaynak=""):
        super().__init__(); self.smtp_ayar = smtp_ayar; self.alici = alici; self.konu = konu; self.icerik = icerik; self.html = html; self.kaynak = kaynak
        if ek_dosya is None: self.ekler = []
        elif isinstance(ek_dosya, (list, tuple)): self.ekler = [e for e in ek_dosya if e]
        else: self.ekler = [ek_dosya]

    def run(self):
        gonderici = self.smtp_ayar.get("gonderici", "").strip(); sifre = self.smtp_ayar.get("sifre", "").replace(" ", "").strip()  # Google şifreyi "abcd efgh ..." diye gösteriyor
        sunucu = self.smtp_ayar.get("sunucu", "smtp.gmail.com").strip() or "smtp.gmail.com"; port = self.smtp_ayar.get("port", 465)
        if not gonderici or not sifre:
            self.log_sinyali.emit("[Mail Warning] Sender email or App Password is empty! Check Configuration.")
            self.sonuc_sinyali.emit(self.kaynak, False, "Gönderen hesap ayarlı değil"); return
        try:
            msg = EmailMessage(); msg["Subject"] = self.konu; msg["From"] = gonderici; msg["To"] = self.alici; msg.set_content(self.icerik)
            if self.html: msg.add_alternative(self.html, subtype="html")
            toplam_mb = 0.0
            for ek in self.ekler:
                if not os.path.exists(ek): continue
                boyut_mb = os.path.getsize(ek) / (1024 * 1024)
                if toplam_mb + boyut_mb > self.MAX_EK_MB:
                    self.log_sinyali.emit(f"[Mail Warning] Attachment skipped (too large, {boyut_mb:.1f} MB): {os.path.basename(ek)}"); continue
                tur, _ = mimetypes.guess_type(ek); tur = tur or "application/octet-stream"; ana, alt = tur.split("/", 1)
                with open(ek, "rb") as f: msg.add_attachment(f.read(), maintype=ana, subtype=alt, filename=os.path.basename(ek))
                toplam_mb += boyut_mb
            if int(port) == 465:
                with smtplib.SMTP_SSL(sunucu, port, timeout=20) as smtp: smtp.login(gonderici, sifre); smtp.send_message(msg)
            else:
                with smtplib.SMTP(sunucu, port, timeout=20) as smtp: smtp.starttls(); smtp.login(gonderici, sifre); smtp.send_message(msg)
            self.log_sinyali.emit(f"[Mail Success] Report sent to -> {self.alici}")
            self.sonuc_sinyali.emit(self.kaynak, True, self.alici)
        except Exception as e:
            self.log_sinyali.emit(f"[Mail Error] Failed to send report: {e}")
            self.sonuc_sinyali.emit(self.kaynak, False, str(e))
