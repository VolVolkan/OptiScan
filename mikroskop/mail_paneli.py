"""Sekmelerdeki mail paneli (ana pencere mixin'i)."""
import os
from datetime import datetime
from PyQt6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QGroupBox, QMessageBox,
    QLineEdit, QCheckBox
)
from .eposta import EmailRaporThread


class MailPaneliMixin:
    """Tarama / Birleştirme / Yapay Zeka sekmelerindeki mail paneli."""

    # =========================================================
    # MAIL PANELİ (Tarama / Birleştirme / Yapay Zeka sekmeleri)
    # =========================================================
    def _mail_paneli_olustur(self, kaynak):
        grp = QGroupBox(); grp.setObjectName("MailPanel"); duzen = QVBoxLayout(grp)
        chk = QCheckBox(); chk.toggled.connect(lambda isaretli, k=kaynak: self._mail_tik_degisti(k, isaretli))
        txt = QLineEdit(); txt.setClearButtonEnabled(True); txt.textChanged.connect(lambda metin, k=kaynak: self._alici_senkronla(k, metin))
        btn = QPushButton(); btn.setStyleSheet("background-color: #3949ab; color: white; font-weight: bold;"); btn.clicked.connect(lambda _=False, k=kaynak: self.mail_simdi_gonder(k))
        satir = QHBoxLayout(); satir.addWidget(txt, stretch=1); satir.addWidget(btn)
        lbl = QLabel(); lbl.setWordWrap(True)
        btn_ayar = QPushButton(); btn_ayar.clicked.connect(self.open_config_dialog)
        alt = QHBoxLayout(); alt.addWidget(lbl, stretch=1); alt.addWidget(btn_ayar)
        duzen.addWidget(chk); duzen.addLayout(satir); duzen.addLayout(alt)
        self.mail_panelleri[kaynak] = {"grp": grp, "chk": chk, "txt": txt, "btn": btn, "lbl": lbl, "btn_ayar": btn_ayar, "son_durum": ""}
        return grp

    def mail_panel_metinlerini_uygula(self):
        for kaynak, p in self.mail_panelleri.items():
            p["grp"].setTitle(self.t("mail_grp")); p["chk"].setText(self.t(f"mail_chk_{kaynak}"))
            p["txt"].setPlaceholderText(self.t("ph_mail")); p["btn"].setText(self.t("mail_btn_now")); p["btn_ayar"].setText(self.t("mail_btn_setup"))
        self.mail_durumlarini_guncelle()

    def _gonderen_ayarli_mi(self):
        return bool(self.txt_smtp_gonderici.text().strip() and self.txt_smtp_sifre.text().strip())

    def mail_durumlarini_guncelle(self):
        ayarli = self._gonderen_ayarli_mi()
        for p in self.mail_panelleri.values():
            p["btn_ayar"].setVisible(not ayarli)
            if p.get("son_durum"): p["lbl"].setText(p["son_durum"])
            elif ayarli: p["lbl"].setText(self.t("mail_sender_ok").format(s=self.txt_smtp_gonderici.text().strip()))
            else: p["lbl"].setText(self.t("mail_no_sender"))
            p["lbl"].setStyleSheet("" if ayarli else "color: #ffb74d;")

    def _alici_senkronla(self, kaynak, metin):
        if self._alici_senkron_kilidi: return
        self._alici_senkron_kilidi = True
        for k, p in self.mail_panelleri.items():
            if k != kaynak and p["txt"].text() != metin: p["txt"].setText(metin)
        self._alici_senkron_kilidi = False

    def _mail_tik_degisti(self, kaynak, isaretli):
        p = self.mail_panelleri[kaynak]
        if isaretli and "@" not in p["txt"].text(): p["txt"].setFocus()

    def mail_durumu_degisti(self, isaretli): pass  # eski arayüz uyumluluğu

    def mail_panellerini_yukle(self):
        alici = self.config_verisi.get("mail_to", ""); tikler = self.config_verisi.get("mail_tabs", {})
        if alici: self.mail_panelleri["tarama"]["txt"].setText(alici)
        for k, p in self.mail_panelleri.items(): p["chk"].setChecked(bool(tikler.get(k, False)))
        self.txt_smtp_gonderici.textChanged.connect(lambda _: self.mail_durumlarini_guncelle()); self.txt_smtp_sifre.textChanged.connect(lambda _: self.mail_durumlarini_guncelle())
        self.mail_panel_metinlerini_uygula()

    def mail_panellerini_kaydet(self):
        self.config_verisi["mail_to"] = self.txt_alici_mail.text().strip()
        self.config_verisi["mail_tabs"] = {k: p["chk"].isChecked() for k, p in self.mail_panelleri.items()}
        self.ayarlari_kaydet()

    def _mail_sonucu_geldi(self, kaynak, basarili, mesaj):
        paneller = list(self.mail_panelleri.values()) if kaynak == "oto" else [self.mail_panelleri.get(kaynak)]
        for p in paneller:
            if not p: continue
            if basarili: p["son_durum"] = self.t("mail_sent").format(a=mesaj, z=datetime.now().strftime("%H:%M"))
            else: p["son_durum"] = self.t("mail_failed").format(e=mesaj[:140])
            p["lbl"].setText(p["son_durum"]); p["lbl"].setStyleSheet("color: #66bb6a; font-weight: bold;" if basarili else "color: #ef5350; font-weight: bold;")
            p["btn"].setEnabled(True)

    def _mail_govdesi_olustur(self, kaynak, basarili_mi, baslik_ozeti, detay_metni, ek_dosyalar):
        tr = self.dil == "TR"
        kaynak_adi = {"tarama": "Tarama" if tr else "Scan", "birlestirme": "Görüntü Birleştirme" if tr else "Image Stitching", "ai": "Yapay Zeka Analizi" if tr else "AI Analysis", "oto": "Otomatik Tarama" if tr else "Auto Scan", "test": "Test"}.get(kaynak, kaynak)
        durum = ("BAŞARILI" if tr else "SUCCESS") if basarili_mi else ("BAŞARISIZ" if tr else "FAILED")
        zaman = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        konu = f"[{'Mikroskop' if tr else 'Microscope'} • {kaynak_adi}] {'✅' if basarili_mi else '❌'} {baslik_ozeti}"
        satirlar = [("Durum" if tr else "Status", durum), ("İşlem" if tr else "Process", kaynak_adi), ("Zaman" if tr else "Time", zaman)]
        klasor = self.aktif_klasor or self.txt_klasor_yolu.text()
        if klasor: satirlar.append(("Klasör" if tr else "Folder", klasor))
        ek_adlari = [os.path.basename(e) for e in ek_dosyalar if e and os.path.exists(e)]
        if ek_adlari: satirlar.append(("Ekler" if tr else "Attachments", ", ".join(ek_adlari)))
        metin = f"{'OptiScan — 2D Otonom Mikroskop Raporu' if tr else 'OptiScan — 2D Autonomous Microscope Report'}\n" + "=" * 50 + "\n"
        metin += "".join(f"{k:<12}: {v}\n" for k, v in satirlar) + "-" * 50 + f"\n{detay_metni}\n" + "=" * 50 + "\n"
        esc = lambda x: str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        renk = "#2e7d32" if basarili_mi else "#c62828"
        tablo = "".join(f'<tr><td style="padding:4px 12px 4px 0;color:#666">{esc(k)}</td><td style="padding:4px 0"><b>{esc(v)}</b></td></tr>' for k, v in satirlar)
        html = (f'<div style="font-family:Segoe UI,Arial,sans-serif;max-width:640px">'
                f'<div style="background:{renk};color:#fff;padding:14px 18px;border-radius:8px 8px 0 0;font-size:18px"><b>{esc(kaynak_adi)}</b> — {esc(baslik_ozeti)}</div>'
                f'<div style="border:1px solid #ddd;border-top:none;padding:14px 18px;border-radius:0 0 8px 8px">'
                f'<table style="font-size:14px;border-collapse:collapse">{tablo}</table>'
                f'<pre style="background:#f5f5f5;padding:10px;border-radius:6px;white-space:pre-wrap;font-size:13px">{esc(detay_metni)}</pre></div></div>')
        return konu, metin, html

    def rapor_maili_gonder(self, basarili_mi, baslik_ozeti, detay_metni, ek_dosya=None, kaynak="tarama", zorla=False):
        """kaynak: 'tarama' | 'birlestirme' | 'ai' veya bunların tuple'ı (herhangi biri tikliyse gönderilir)."""
        kaynaklar = kaynak if isinstance(kaynak, (list, tuple)) else (kaynak,)
        ekler = ek_dosya if isinstance(ek_dosya, (list, tuple)) else ([ek_dosya] if ek_dosya else [])
        # Otomatik devam zinciri sürüyorsa adımın sonucu ayrı mail olarak gitmez, zincire kaydedilir (oto_zincir.py)
        if not zorla and self.oto_aktif() and self.oto["asama"] in kaynaklar:
            asama = self.oto["asama"]; self.oto_adim_kaydet(asama, basarili_mi, baslik_ozeti, detay_metni, ekler)
            if basarili_mi and asama == "ai": self.oto_bitir(True)
            return
        if not zorla and not any(self.mail_panelleri.get(k, {}).get("chk") and self.mail_panelleri[k]["chk"].isChecked() for k in kaynaklar): return
        panel_kaynagi = next((k for k in kaynaklar if k in self.mail_panelleri and (zorla or self.mail_panelleri[k]["chk"].isChecked())), kaynaklar[0])
        alici = self.txt_alici_mail.text().strip()
        if not alici or "@" not in alici: self.log_ekle("[Mail Warning] Recipient email address is invalid; report skipped."); return
        konu, metin, html = self._mail_govdesi_olustur(panel_kaynagi, basarili_mi, baslik_ozeti, detay_metni, ekler)
        smtp_ayar = {"gonderici": self.txt_smtp_gonderici.text(), "sifre": self.txt_smtp_sifre.text(), "sunucu": self.txt_smtp_sunucu.text(), "port": self.spn_smtp_port.value()}
        for p in (self.mail_panelleri.values() if panel_kaynagi == "oto" else [self.mail_panelleri.get(panel_kaynagi)]):
            if p: p["son_durum"] = self.t("mail_sending"); p["lbl"].setText(p["son_durum"]); p["lbl"].setStyleSheet("color: #90caf9;"); p["btn"].setEnabled(False)
        th = EmailRaporThread(smtp_ayar, alici, konu, metin, ekler, html=html, kaynak=panel_kaynagi)
        th.log_sinyali.connect(self.log_ekle); th.sonuc_sinyali.connect(self._mail_sonucu_geldi)
        self._mail_threadleri = [t for t in self._mail_threadleri if t.isRunning()] + [th]; self.mail_thread = th; th.start()

    def mail_simdi_gonder(self, kaynak):
        p = self.mail_panelleri[kaynak]; alici = p["txt"].text().strip()
        if not alici or "@" not in alici or "." not in alici.split("@")[-1]:
            self.bildirim(self.t("mail_bad_to"), "hata"); p["txt"].setFocus(); return
        if not self._gonderen_ayarli_mi():
            if QMessageBox.question(self, self.t("dlg_warn"), self.t("mail_need_setup")) == QMessageBox.StandardButton.Yes: self.open_config_dialog()
            return
        tr = self.dil == "TR"
        if kaynak == "tarama" and self.aktif_klasor and os.path.isdir(self.aktif_klasor):
            kareler = [f for f in os.listdir(self.aktif_klasor) if f.lower().endswith((".png", ".jpg", ".jpeg"))]
            detay = (f"{'Başlangıç' if tr else 'Start'}   : {getattr(self, 'tarama_baslangic_zamani', '-')}\n{'Alan' if tr else 'Area'}        : {self.spn_x.value()} cm x {self.spn_y.value()} cm\n"
                     f"{'Adım' if tr else 'Step'}        : {self.spn_adim_x.value()} mm x {self.spn_adim_y.value()} mm\n{'Kare sayısı' if tr else 'Frames'} : {len(kareler)}")
            self.rapor_maili_gonder(True, "Tarama Özeti" if tr else "Scan Summary", detay, ek_dosya=self.oturum_log_dosyasi, kaynak="tarama", zorla=True)
        elif kaynak == "birlestirme" and self.son_birlesik_dosya and os.path.exists(self.son_birlesik_dosya):
            detay = f"{'Birleşik görsel' if tr else 'Stitched image'}: {self.son_birlesik_dosya}"
            self.rapor_maili_gonder(True, "Birleştirilmiş Görüntü" if tr else "Stitched Image", detay, ek_dosya=self.son_birlesik_dosya, kaynak="birlestirme", zorla=True)
        elif kaynak == "ai" and self.son_ai_analiz_dosya and os.path.exists(self.son_ai_analiz_dosya):
            detay = f"{self.lbl_board_sonuc.text()}\n\n{self.txt_ai_rapor.toPlainText()}"
            self.rapor_maili_gonder(True, "Yapay Zeka Analiz Raporu" if tr else "AI Analysis Report", detay, ek_dosya=[self.son_ai_analiz_dosya, self.son_ai_txt_dosya], kaynak="ai", zorla=True)
        else:
            if QMessageBox.question(self, self.t("dlg_warn"), self.t("mail_test_q")) != QMessageBox.StandardButton.Yes: return
            self.rapor_maili_gonder(True, "Test Maili" if tr else "Test Email", "Mail ayarlarınız çalışıyor. 👍" if tr else "Your email settings work. 👍", kaynak=kaynak, zorla=True)
