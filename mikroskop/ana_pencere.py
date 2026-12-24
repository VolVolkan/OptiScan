"""Ana uygulama penceresi."""
import os
import re
import json
import math
import glob
import subprocess
import cv2
import serial
import serial.tools.list_ports
from datetime import datetime
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QPixmap, QFont, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QBoxLayout, QLabel, QPushButton, QComboBox, QDoubleSpinBox, QSpinBox,
    QSlider, QGroupBox, QFormLayout, QTextEdit, QTabWidget, QFileDialog,
    QLineEdit, QProgressBar, QCheckBox, QScrollArea, QSplitter, QSizePolicy
)
from .ai_analiz import AIAnalizThread
from .yollar import OPTISCANDOCS_DIR, API_KEYS_DOSYA_YOLU, CAPTURES_DIR, CONFIG_DOSYA_YOLU, LOGS_DIR, PROFILES_DOSYA_YOLU, RESULTS_DIR, STITCHED_DIR, SYSTEM_DIR, klasor_yapisini_hazirla
from .arduino import ArduinoThread
from .bildirim import BildirimMixin, hata_koprusu
from .ceviriler import CEVIRILER, HATA_KATEGORILERI
from .ayarlar_penceresi import ConfigDialog
from .stiller import DARK_STYLE, LIGHT_STYLE
from .kamera import KameraThread
from .mail_paneli import MailPaneliMixin
from .oto_zincir import OtoZincirMixin
from .birlestirme import OpenCVBirlestirmeThread
from .guvenlik import decrypt_data, dosya_korumasi_ayarla, encrypt_data


# =============================================================================
# ANA PENCERE (MAIN APP)
# =============================================================================
class MikroskopTarayiciApp(BildirimMixin, MailPaneliMixin, OtoZincirMixin, QMainWindow):
    def __init__(self):
        super().__init__()
        self.dil = "TR"; self.resize(1240, 770); self.setMinimumSize(640, 480)
        self.shortcut_objs = []; self.profiller = {}

        klasor_yapisini_hazirla()
        self.logs_klasoru = LOGS_DIR; self.oturum_log_dosyasi = os.path.join(self.logs_klasoru, f"system_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")

        self.config_verisi = self.ayarlari_yukle()
        self.tarama_aktif = False; self.tarama_duraklatildi = False; self.gelismis_mod = False; self.dar_ekran_aktif = False
        self.aktif_klasor = ""; self.son_birlesik_dosya = ""; self.son_ai_analiz_dosya = ""; self.son_ai_txt_dosya = ""
        self.mail_panelleri = {}; self._mail_threadleri = []; self._alici_senkron_kilidi = False
        self._toastlar = []; self._son_toastlar = {}
        self.son_kamera_qimage = None; self.son_birlesik_qimage = None; self.son_ai_qimage = None
        self.toplam_satir = 0; self.toplam_sutun = 0; self.cekilen_sayisi = 0
        self.son_durma_sebebi = ""
        self.tarama_baslangic_zamani = ""
        self.oto = None  # otomatik devam zinciri (oto_zincir.py)

        self.kamera_thread = None; self.birlestirme_thread = None; self.ai_thread = None; self.mail_thread = None

        self.arduino_thread = ArduinoThread()
        self.arduino_thread.log_sinyali.connect(self.log_ekle); self.arduino_thread.log_sinyali.connect(self._arduino_satiri)
        self.arduino_thread.grid_bilgisi.connect(self.grid_ayarla)
        self.arduino_thread.fotograf_cekim_istegi.connect(self.kare_yakala_ve_ilerle)
        self.arduino_thread.islem_tamamlandi.connect(self.tarama_tamamlandi_ui)
        self.arduino_thread.baglanti_durumu.connect(self.arduino_ui_guncelle)
        self.arduino_thread.baglanti_koptu.connect(self.baglanti_koptu_islemi)

        self.ping_timer = QTimer(); self.ping_timer.setInterval(300); self.ping_timer.timeout.connect(self.arduino_thread.ping_gonder)
        self.ai_timer = QTimer(); self.ai_timer.setInterval(1000); self.ai_timer.timeout.connect(self.ai_sure_guncelle)

        self.arayuz_kur(); self.apileri_dosyadan_yukle(); self.mail_ayarlarini_arayuze_yansit(); self.mail_panellerini_yukle(); self.ai_saglayici_degisti(); self.varsayilan_yollari_doldur()
        self.tema_ve_font_uygula(); self.kisayollari_ayarla(); self.profilleri_yukle_ve_doldur()
        self._dar_ekran_duzeni_guncelle(self.width()); self.dili_uygula(); self.portlari_tara(); self.kameralari_tara(); self.tahmini_kare_hesapla()
        self.log_ekle(f"[System] Session initialized. Workspace: {OPTISCANDOCS_DIR}")

        hata_koprusu().hata.connect(self._beklenmeyen_hata)
        if not self.config_verisi.get("smtp_sender") or not self.config_verisi.get("smtp_pass"):
            QTimer.singleShot(1200, self.mail_uyarisi_goster)

    def mail_uyarisi_goster(self): self.bildirim(self.t("toast_mail_cfg"), "bilgi", baslik=self.t("warn_mail_title"), sure_ms=7000)

    def ayarlari_yukle(self):
        varsayilan = {"theme": "dark", "font_family": "Segoe UI", "font_size": 10, "smtp_sender": "", "smtp_pass": "", "smtp_server": "smtp.gmail.com", "smtp_port": 465, "shortcuts": {"start": "F5", "stop": "Esc", "stitch": "F6", "ai": "F7", "jog_x_pos": "Ctrl+Shift+Alt+Right", "jog_x_neg": "Ctrl+Shift+Alt+Left", "jog_y_pos": "Ctrl+Shift+Alt+Up", "jog_y_neg": "Ctrl+Shift+Alt+Down"}}
        if os.path.exists(CONFIG_DOSYA_YOLU):
            try:
                dosya_korumasi_ayarla(CONFIG_DOSYA_YOLU, False)
                with open(CONFIG_DOSYA_YOLU, "r", encoding="utf-8") as f:
                    icerik = f.read()
                    try: varsayilan.update(json.loads(decrypt_data(icerik)))
                    except: varsayilan.update(json.loads(icerik))
                dosya_korumasi_ayarla(CONFIG_DOSYA_YOLU, True)
            except: pass
        return varsayilan

    def ayarlari_kaydet(self):
        try:
            dosya_korumasi_ayarla(CONFIG_DOSYA_YOLU, False)
            with open(CONFIG_DOSYA_YOLU, "w", encoding="utf-8") as f: f.write(encrypt_data(json.dumps(self.config_verisi)))
            dosya_korumasi_ayarla(CONFIG_DOSYA_YOLU, True)
        except Exception as e: self.log_ekle(f"[Config Save Error] {e}")

    def mail_ayarlarini_arayuze_yansit(self):
        self.txt_smtp_gonderici.setText(self.config_verisi.get("smtp_sender", "")); self.txt_smtp_sifre.setText(self.config_verisi.get("smtp_pass", ""))
        self.txt_smtp_sunucu.setText(self.config_verisi.get("smtp_server", "smtp.gmail.com")); self.spn_smtp_port.setValue(self.config_verisi.get("smtp_port", 465))

    def tema_ve_font_uygula(self):
        tema = self.config_verisi.get("theme", "dark")
        QApplication.instance().setFont(QFont(self.config_verisi.get("font_family", "Segoe UI"), self.config_verisi.get("font_size", 10)))
        self.setStyleSheet(LIGHT_STYLE if tema == "light" else DARK_STYLE)

    def kisayollari_ayarla(self):
        for sc in self.shortcut_objs: sc.deleteLater()
        self.shortcut_objs.clear()
        sh_cfg = self.config_verisi.get("shortcuts", {})
        s_start = QShortcut(QKeySequence(sh_cfg.get("start", "F5")), self); s_start.activated.connect(lambda: self._kisayol_tikla(self.btn_baslat, self._neden_baslat)); self.shortcut_objs.append(s_start)
        s_stop = QShortcut(QKeySequence(sh_cfg.get("stop", "Esc")), self); s_stop.activated.connect(lambda: self._kisayol_tikla(self.btn_stop, self._neden_durdur)); self.shortcut_objs.append(s_stop)
        s_stitch = QShortcut(QKeySequence(sh_cfg.get("stitch", "F6")), self); s_stitch.activated.connect(lambda: self._kisayol_tikla(self.btn_opencv_baslat, lambda: self.t("toast_stitch_running"))); self.shortcut_objs.append(s_stitch)
        s_ai = QShortcut(QKeySequence(sh_cfg.get("ai", "F7")), self); s_ai.activated.connect(lambda: self._kisayol_tikla(self.btn_ai_baslat, lambda: self.t("toast_ai_running"))); self.shortcut_objs.append(s_ai)
        s_jog_x_arti = QShortcut(QKeySequence(sh_cfg.get("jog_x_pos", "Ctrl+Shift+Alt+Right")), self); s_jog_x_arti.activated.connect(lambda: self.shortcut_jog('X', 1)); self.shortcut_objs.append(s_jog_x_arti)
        s_jog_x_eksi = QShortcut(QKeySequence(sh_cfg.get("jog_x_neg", "Ctrl+Shift+Alt+Left")), self); s_jog_x_eksi.activated.connect(lambda: self.shortcut_jog('X', -1)); self.shortcut_objs.append(s_jog_x_eksi)
        s_jog_y_arti = QShortcut(QKeySequence(sh_cfg.get("jog_y_pos", "Ctrl+Shift+Alt+Up")), self); s_jog_y_arti.activated.connect(lambda: self.shortcut_jog('Y', 1)); self.shortcut_objs.append(s_jog_y_arti)
        s_jog_y_eksi = QShortcut(QKeySequence(sh_cfg.get("jog_y_neg", "Ctrl+Shift+Alt+Down")), self); s_jog_y_eksi.activated.connect(lambda: self.shortcut_jog('Y', -1)); self.shortcut_objs.append(s_jog_y_eksi)
        self.dili_uygula()

    def profilleri_yukle_ve_doldur(self):
        self.profiller = {}
        if os.path.exists(PROFILES_DOSYA_YOLU):
            try:
                dosya_korumasi_ayarla(PROFILES_DOSYA_YOLU, False)
                with open(PROFILES_DOSYA_YOLU, "r", encoding="utf-8") as f:
                    icerik = f.read()
                    try: self.profiller = json.loads(decrypt_data(icerik))
                    except: self.profiller = json.loads(icerik)
                dosya_korumasi_ayarla(PROFILES_DOSYA_YOLU, True)
            except: pass
        self.cmb_profiller.blockSignals(True); self.cmb_profiller.clear(); self.cmb_profiller.addItem("--- Seç / Select ---", "")
        for p_adi in sorted(self.profiller.keys()): self.cmb_profiller.addItem(p_adi, p_adi)
        self.cmb_profiller.blockSignals(False)

    def profil_kaydet(self):
        adi = self.txt_profil_adi.text().strip()
        if not adi: self.bildirim(self.t("msg_prof_name_req"), "hata"); return
        self.profiller[adi] = {"area_x": self.spn_x.value(), "area_y": self.spn_y.value(), "step_x": self.spn_adim_x.value(), "step_y": self.spn_adim_y.value(), "mail_chk": self.chk_mail_al.isChecked(), "mail_to": self.txt_alici_mail.text(), "cam_res": self.cmb_cozunurluk.currentIndex(), "cam_sat": self.sld_doygunluk.value(), "cam_sharp": self.sld_keskinlik.value(), "cam_fmt": self.cmb_kayit_format.currentIndex(), "cam_qual": self.spn_jpg_kalite.value(), "motor_step": self.spn_adim_per_mm.value(), "microstep": self.cmb_mikro_adim.currentData(), "pulley_teeth": self.spn_kasnak_dis.value(), "motor_speed": self.spn_motor_hiz.value(), "motor_wait": self.spn_titresim_ms.value(), "motor_max_x": self.spn_max_x.value(), "motor_max_y": self.spn_max_y.value(), "jog_x": self.spn_jog_x.value(), "jog_y": self.spn_jog_y.value()}
        dosya_korumasi_ayarla(PROFILES_DOSYA_YOLU, False)
        with open(PROFILES_DOSYA_YOLU, "w", encoding="utf-8") as f: f.write(encrypt_data(json.dumps(self.profiller)))
        dosya_korumasi_ayarla(PROFILES_DOSYA_YOLU, True)
        self.profilleri_yukle_ve_doldur(); self.cmb_profiller.setCurrentText(adi); self.txt_profil_adi.clear(); self.log_ekle(f"[Profiles] Saved encrypted profile: {adi}")

    def profil_sil(self):
        adi = self.cmb_profiller.currentData()
        if adi and adi in self.profiller:
            del self.profiller[adi]; dosya_korumasi_ayarla(PROFILES_DOSYA_YOLU, False)
            with open(PROFILES_DOSYA_YOLU, "w", encoding="utf-8") as f: f.write(encrypt_data(json.dumps(self.profiller)))
            dosya_korumasi_ayarla(PROFILES_DOSYA_YOLU, True)
            self.profilleri_yukle_ve_doldur(); self.log_ekle(f"[Profiles] Deleted profile: {adi}")

    def profil_secildi(self):
        adi = self.cmb_profiller.currentData()
        if not adi or adi not in self.profiller: return
        p = self.profiller[adi]
        self.spn_x.setValue(p.get("area_x", 5.0)); self.spn_y.setValue(p.get("area_y", 5.0)); self.spn_adim_x.setValue(p.get("step_x", 6.0)); self.spn_adim_y.setValue(p.get("step_y", 6.0))
        self.chk_mail_al.setChecked(p.get("mail_chk", False)); self.txt_alici_mail.setText(p.get("mail_to", ""))
        if p.get("cam_res", 0) < self.cmb_cozunurluk.count(): self.cmb_cozunurluk.setCurrentIndex(p.get("cam_res", 0))
        self.sld_doygunluk.setValue(p.get("cam_sat", 128)); self.sld_keskinlik.setValue(p.get("cam_sharp", 128))
        if p.get("cam_fmt", 0) < self.cmb_kayit_format.count(): self.cmb_kayit_format.setCurrentIndex(p.get("cam_fmt", 0))
        self.spn_jpg_kalite.setValue(p.get("cam_qual", 95)); i_mikro = self.cmb_mikro_adim.findData(p.get("microstep", 1)); self.cmb_mikro_adim.setCurrentIndex(i_mikro if i_mikro >= 0 else 0); self.spn_kasnak_dis.setValue(p.get("pulley_teeth", 20)); self.adim_per_mm_hesapla(); self.spn_motor_hiz.setValue(p.get("motor_speed", 1200)); self.spn_titresim_ms.setValue(p.get("motor_wait", 1000))
        self.spn_max_x.setValue(p.get("motor_max_x", 40.0)); self.spn_max_y.setValue(p.get("motor_max_y", 40.0)); self.spn_jog_x.setValue(p.get("jog_x", 5.0)); self.spn_jog_y.setValue(p.get("jog_y", 5.0))
        self.log_ekle(f"[Profiles] Applied profile: {adi}")

    def open_config_dialog(self): ConfigDialog(self).exec()
    def t(self, anahtar): return CEVIRILER[self.dil].get(anahtar, anahtar)
    def _esnek_ekran_olustur(self, metin=""):
        lbl = QLabel(metin); lbl.setObjectName("ScreenLabel"); lbl.setAlignment(Qt.AlignmentFlag.AlignCenter); lbl.setMinimumSize(100, 80); lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored); return lbl
    def _pixmap_ekrana_sigdir(self, qimg, hedef_label):
        if qimg is None or qimg.isNull(): return
        hedef_label.setPixmap(QPixmap.fromImage(qimg).scaled(max(1, hedef_label.width() - 4), max(1, hedef_label.height() - 4), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    def _tum_onizlemeleri_yenile(self):
        self._pixmap_ekrana_sigdir(self.son_kamera_qimage, self.kamera_ekrani); self._pixmap_ekrana_sigdir(self.son_birlesik_qimage, self.birlesik_ekran); self._pixmap_ekrana_sigdir(self.son_ai_qimage, self.ai_ekran)

    def _dar_ekran_duzeni_guncelle(self, genislik):
        dar = genislik < 960; degisti = (dar != self.dar_ekran_aktif); self.dar_ekran_aktif = dar
        if hasattr(self, "aksiyon_satir"):
            if dar:
                self.aksiyon_satir.setDirection(QBoxLayout.Direction.TopToBottom)
                self.btn_baslat.setFixedHeight(32); self.btn_duraklat.setFixedHeight(32); self.btn_stop.setFixedHeight(32); self.btn_acil_stop.setFixedHeight(35)
            else:
                self.aksiyon_satir.setDirection(QBoxLayout.Direction.LeftToRight)
                self.btn_baslat.setFixedHeight(38); self.btn_duraklat.setFixedHeight(38); self.btn_stop.setFixedHeight(38); self.btn_acil_stop.setFixedHeight(40)
        if degisti: self.dili_uygula()

    def varsayilan_yollari_doldur(self):
        try:
            alt_klasorler = sorted([os.path.join(CAPTURES_DIR, d) for d in os.listdir(CAPTURES_DIR) if os.path.isdir(os.path.join(CAPTURES_DIR, d))], key=os.path.getmtime, reverse=True)
            if alt_klasorler: self.klasor_bilgisini_guncelle(alt_klasorler[0])
        except: pass
        try:
            birlesik_dosyalar = sorted([os.path.join(STITCHED_DIR, f) for f in os.listdir(STITCHED_DIR) if f.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp'))], key=os.path.getmtime, reverse=True)
            if birlesik_dosyalar: self.txt_ai_gorsel_yol.setText(birlesik_dosyalar[0])
        except: pass

    def apileri_dosyadan_yukle(self):
        oai_key = ant_key = gr_key = or_key = gem_key = ""
        if os.path.exists(API_KEYS_DOSYA_YOLU):
            try:
                dosya_korumasi_ayarla(API_KEYS_DOSYA_YOLU, False)
                with open(API_KEYS_DOSYA_YOLU, "r", encoding="utf-8") as f:
                    icerik = f.read(); cozulmus = decrypt_data(icerik)
                    if "=" not in cozulmus and "=" in icerik: cozulmus = icerik
                    for satir in cozulmus.splitlines():
                        satir = satir.strip()
                        if not satir or satir.startswith("#"): continue
                        ayirici = "=" if "=" in satir else (":" if ":" in satir else None)
                        if ayirici:
                            ad, deger = satir.split(ayirici, 1); ad = ad.strip().upper(); deger = deger.strip().strip('"').strip("'")
                            if ad in ("OPENAI_API_KEY", "OPENAI", "OPENAI_KEY") and not oai_key: oai_key = deger
                            elif ad in ("ANTHROPIC_API_KEY", "ANTHROPIC") and not ant_key: ant_key = deger
                            elif ad in ("GROQ_API_KEY", "GROQ", "GROQ_KEY") and not gr_key: gr_key = deger
                            elif ad in ("OPENROUTER_API_KEY", "OPENROUTER", "OPENROUTER_KEY") and not or_key: or_key = deger
                            elif ad in ("GEMINI_API_KEY", "GEMINI", "GOOGLE_API_KEY") and not gem_key: gem_key = deger
                dosya_korumasi_ayarla(API_KEYS_DOSYA_YOLU, True)
            except: pass
        self.txt_openai_key.setText(oai_key or os.environ.get("OPENAI_API_KEY", "").strip()); self.txt_anthropic_key.setText(ant_key or os.environ.get("ANTHROPIC_API_KEY", "").strip())
        self.txt_groq_key.setText(gr_key or os.environ.get("GROQ_API_KEY", "").strip()); self.txt_openrouter_key.setText(or_key or os.environ.get("OPENROUTER_API_KEY", "").strip()); self.txt_gemini_key.setText(gem_key or os.environ.get("GEMINI_API_KEY", "").strip())

    def apileri_dosyaya_kaydet(self, sessiz=False):
        oai_key = self.txt_openai_key.text().strip(); ant_key = self.txt_anthropic_key.text().strip(); gr_key = self.txt_groq_key.text().strip(); or_key = self.txt_openrouter_key.text().strip(); gem_key = self.txt_gemini_key.text().strip()
        try:
            os.makedirs(SYSTEM_DIR, exist_ok=True); ham_metin = f"# OptiScanDocs/System/api_keys.txt\nOPENAI_API_KEY={oai_key}\nANTHROPIC_API_KEY={ant_key}\nGROQ_API_KEY={gr_key}\nOPENROUTER_API_KEY={or_key}\nGEMINI_API_KEY={gem_key}\n"
            dosya_korumasi_ayarla(API_KEYS_DOSYA_YOLU, False)
            with open(API_KEYS_DOSYA_YOLU, "w", encoding="utf-8") as f: f.write(encrypt_data(ham_metin))
            dosya_korumasi_ayarla(API_KEYS_DOSYA_YOLU, True)
            self.ai_saglayici_degisti(); self.dili_uygula(); self.log_ekle(f"[System] API keys encrypted & saved to {API_KEYS_DOSYA_YOLU}.")
            if not sessiz: self.bildirim(self.t("msg_key_saved").format(file=API_KEYS_DOSYA_YOLU), "basari", baslik=self.t("dlg_saved"))
        except Exception as e:
            self.log_ekle(f"[Config Save Error] {e}")

    def arayuz_kur(self):
        ana_kapsayici = QWidget(); ana_dikey = QVBoxLayout(ana_kapsayici); ana_dikey.setContentsMargins(6, 6, 6, 6); ana_dikey.setSpacing(6)
        ust_bar = QHBoxLayout(); ust_bar.setSpacing(6)
        self.lbl_baslik = QLabel(); self.lbl_baslik.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred); self.lbl_baslik.setStyleSheet("font-weight: bold; font-size: 13px; color: #ffb74d;"); ust_bar.addWidget(self.lbl_baslik)
        self.cmb_dil = QComboBox(); self.cmb_dil.addItem("🌐 TR", "TR"); self.cmb_dil.addItem("🌐 EN", "EN"); self.cmb_dil.setFixedHeight(28); self.cmb_dil.setMinimumWidth(78); self.cmb_dil.currentIndexChanged.connect(self.dil_secildi); ust_bar.addWidget(self.cmb_dil)
        self.btn_config = QPushButton(); self.btn_config.setFixedHeight(28); self.btn_config.clicked.connect(self.open_config_dialog); ust_bar.addWidget(self.btn_config)
        self.btn_gelismis = QPushButton(); self.btn_gelismis.setCheckable(True); self.btn_gelismis.setFixedHeight(28); self.btn_gelismis.clicked.connect(self.gelismis_mod_degistir); ust_bar.addWidget(self.btn_gelismis); ana_dikey.addLayout(ust_bar)
        self.sekmeler = QTabWidget(); self.sekmeler.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding); ana_dikey.addWidget(self.sekmeler); self.setCentralWidget(ana_kapsayici)
        self.sekme_tarama = QWidget(); self.tarama_sekmesi_kur(); self.sekmeler.addTab(self.sekme_tarama, "")
        self.sekme_birlestirme = QWidget(); self.birlestirme_sekmesi_kur(); self.sekmeler.addTab(self.sekme_birlestirme, "")
        self.sekme_ai = QWidget(); self.ai_sekmesi_kur(); self.sekmeler.addTab(self.sekme_ai, "")

    def tarama_sekmesi_kur(self):
        ana_duzen = QHBoxLayout(self.sekme_tarama); ana_duzen.setContentsMargins(4, 4, 4, 4)
        self.splitter_1 = QSplitter(Qt.Orientation.Horizontal); self.splitter_1.setChildrenCollapsible(False); self.splitter_1.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding); ana_duzen.addWidget(self.splitter_1)
        self.kamera_ekrani = self._esnek_ekran_olustur(); self.splitter_1.addWidget(self.kamera_ekrani)
        sag_kapsayici = QWidget(); sag_kapsayici.setMinimumWidth(220); sag_kapsayici.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        sag_ana_duzen = QVBoxLayout(sag_kapsayici); sag_ana_duzen.setContentsMargins(4, 0, 0, 0)
        v_splitter = QSplitter(Qt.Orientation.Vertical); v_splitter.setChildrenCollapsible(False)
        ust_kisim = QWidget(); ust_duzen = QVBoxLayout(ust_kisim); ust_duzen.setContentsMargins(0, 0, 0, 0)
        self.grp_profiller = QGroupBox(); prof_layout = QHBoxLayout()
        self.cmb_profiller = QComboBox(); self.cmb_profiller.currentIndexChanged.connect(self.profil_secildi)
        self.txt_profil_adi = QLineEdit(); self.btn_profil_kaydet = QPushButton(); self.btn_profil_kaydet.clicked.connect(self.profil_kaydet); self.btn_profil_sil = QPushButton(); self.btn_profil_sil.clicked.connect(self.profil_sil)
        prof_layout.addWidget(self.cmb_profiller, stretch=2); prof_layout.addWidget(self.txt_profil_adi, stretch=2); prof_layout.addWidget(self.btn_profil_kaydet, stretch=1); prof_layout.addWidget(self.btn_profil_sil, stretch=1)
        self.grp_profiller.setLayout(prof_layout); ust_duzen.addWidget(self.grp_profiller)
        self.sag_alt_sekmeler_1 = QTabWidget(); self.sag_alt_sekmeler_1.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding); ust_duzen.addWidget(self.sag_alt_sekmeler_1, stretch=1)
        scroll_temel = QScrollArea(); scroll_temel.setWidgetResizable(True); w_temel = QWidget(); l_temel = QVBoxLayout(w_temel)
        self.kam_grup = QGroupBox(); kam_grid = QGridLayout()
        self.cmb_kamera = QComboBox(); self.btn_kam_yenile = QPushButton(); self.btn_kam_yenile.clicked.connect(self.kameralari_tara); self.btn_kam_ac = QPushButton(); self.btn_kam_ac.clicked.connect(self.kamera_baslat_durdur)
        kam_grid.addWidget(self.cmb_kamera, 0, 0, 1, 2); kam_grid.addWidget(self.btn_kam_yenile, 1, 0); kam_grid.addWidget(self.btn_kam_ac, 1, 1)
        self.sld_parlaklik = QSlider(Qt.Orientation.Horizontal); self.sld_parlaklik.setRange(0, 255); self.sld_parlaklik.setValue(128); self.sld_parlaklik.valueChanged.connect(lambda v: self.kamera_ayar_degisti(cv2.CAP_PROP_BRIGHTNESS, v))
        self.sld_kontrast = QSlider(Qt.Orientation.Horizontal); self.sld_kontrast.setRange(0, 255); self.sld_kontrast.setValue(128); self.sld_kontrast.valueChanged.connect(lambda v: self.kamera_ayar_degisti(cv2.CAP_PROP_CONTRAST, v))
        self.sld_pozlama = QSlider(Qt.Orientation.Horizontal); self.sld_pozlama.setRange(-13, -1); self.sld_pozlama.setValue(-6); self.sld_pozlama.valueChanged.connect(lambda v: self.kamera_ayar_degisti(cv2.CAP_PROP_EXPOSURE, v))
        self.lbl_bright = QLabel(); self.lbl_contrast = QLabel(); self.lbl_exposure = QLabel()
        kam_grid.addWidget(self.lbl_bright, 2, 0); kam_grid.addWidget(self.sld_parlaklik, 2, 1); kam_grid.addWidget(self.lbl_contrast, 3, 0); kam_grid.addWidget(self.sld_kontrast, 3, 1); kam_grid.addWidget(self.lbl_exposure, 4, 0); kam_grid.addWidget(self.sld_pozlama, 4, 1); self.kam_grup.setLayout(kam_grid); l_temel.addWidget(self.kam_grup)
        self.ard_grup = QGroupBox(); ard_grid = QGridLayout()
        self.cmb_port = QComboBox(); self.btn_yenile = QPushButton(); self.btn_yenile.clicked.connect(self.portlari_tara); self.btn_baglan = QPushButton(); self.btn_baglan.clicked.connect(self.arduino_baglan_kes)
        ard_grid.addWidget(self.cmb_port, 0, 0, 1, 2); ard_grid.addWidget(self.btn_yenile, 1, 0); ard_grid.addWidget(self.btn_baglan, 1, 1); self.ard_grup.setLayout(ard_grid); l_temel.addWidget(self.ard_grup)
        self.tar_grup = QGroupBox(); tar_grid = QGridLayout()
        self.spn_x = QDoubleSpinBox(); self.spn_x.setRange(0.5, 200.0); self.spn_x.setValue(5.0); self.spn_x.setSuffix(" cm"); self.spn_x.valueChanged.connect(self.tahmini_kare_hesapla)
        self.spn_y = QDoubleSpinBox(); self.spn_y.setRange(0.5, 200.0); self.spn_y.setValue(5.0); self.spn_y.setSuffix(" cm"); self.spn_y.valueChanged.connect(self.tahmini_kare_hesapla)
        self.spn_adim_x = QDoubleSpinBox(); self.spn_adim_x.setRange(0.2, 50.0); self.spn_adim_x.setValue(6.0); self.spn_adim_x.setSuffix(" mm"); self.spn_adim_x.valueChanged.connect(self.tahmini_kare_hesapla)
        self.spn_adim_y = QDoubleSpinBox(); self.spn_adim_y.setRange(0.2, 50.0); self.spn_adim_y.setValue(6.0); self.spn_adim_y.setSuffix(" mm"); self.spn_adim_y.valueChanged.connect(self.tahmini_kare_hesapla)
        self.lbl_area_x = QLabel(); self.lbl_area_y = QLabel(); self.lbl_step_x = QLabel(); self.lbl_step_y = QLabel(); self.lbl_plan = QLabel(); self.lbl_folder = QLabel()
        tar_grid.addWidget(self.lbl_area_x, 0, 0); tar_grid.addWidget(self.spn_x, 0, 1); tar_grid.addWidget(self.lbl_area_y, 1, 0); tar_grid.addWidget(self.spn_y, 1, 1); tar_grid.addWidget(self.lbl_step_x, 2, 0); tar_grid.addWidget(self.spn_adim_x, 2, 1); tar_grid.addWidget(self.lbl_step_y, 3, 0); tar_grid.addWidget(self.spn_adim_y, 3, 1)
        self.lbl_tahmini_kare = QLabel(); tar_grid.addWidget(self.lbl_plan, 4, 0); tar_grid.addWidget(self.lbl_tahmini_kare, 4, 1); self.txt_ozel_klasor = QLineEdit(); tar_grid.addWidget(self.lbl_folder, 5, 0); tar_grid.addWidget(self.txt_ozel_klasor, 5, 1)
        self.tar_grup.setLayout(tar_grid); l_temel.addWidget(self.tar_grup)
        l_temel.addWidget(self._mail_paneli_olustur("tarama")); self.chk_mail_al = self.mail_panelleri["tarama"]["chk"]; self.txt_alici_mail = self.mail_panelleri["tarama"]["txt"]
        l_temel.addStretch(); scroll_temel.setWidget(w_temel); self.sag_alt_sekmeler_1.addTab(scroll_temel, "")

        self.scroll_gelismis_1 = QScrollArea(); self.scroll_gelismis_1.setWidgetResizable(True); w_gel1 = QWidget(); l_gel1 = QVBoxLayout(w_gel1)
        self.smtp_grup = QGroupBox(); smtp_form = QFormLayout()
        self.txt_smtp_gonderici = QLineEdit(); self.txt_smtp_sifre = QLineEdit(); self.txt_smtp_sifre.setEchoMode(QLineEdit.EchoMode.Password); self.txt_smtp_sunucu = QLineEdit(); self.spn_smtp_port = QSpinBox(); self.spn_smtp_port.setRange(1, 65535)
        self.lbl_sender = QLabel(); self.lbl_pass = QLabel(); self.lbl_server = QLabel(); self.lbl_port = QLabel()
        smtp_form.addRow(self.lbl_sender, self.txt_smtp_gonderici); smtp_form.addRow(self.lbl_pass, self.txt_smtp_sifre); smtp_form.addRow(self.lbl_server, self.txt_smtp_sunucu); smtp_form.addRow(self.lbl_port, self.spn_smtp_port); self.smtp_grup.setLayout(smtp_form); l_gel1.addWidget(self.smtp_grup)

        self.g_kam_grup = QGroupBox(); g_kam_form = QFormLayout()
        self.cmb_cozunurluk = QComboBox(); self.cmb_cozunurluk.addItem("1280 x 720 (HD)", (1280, 720)); self.cmb_cozunurluk.addItem("1920 x 1080 (FHD)", (1920, 1080)); self.cmb_cozunurluk.addItem("640 x 480 (Fast)", (640, 480))
        self.sld_doygunluk = QSlider(Qt.Orientation.Horizontal); self.sld_doygunluk.setRange(0, 255); self.sld_doygunluk.setValue(128); self.sld_doygunluk.valueChanged.connect(lambda v: self.kamera_ayar_degisti(cv2.CAP_PROP_SATURATION, v))
        self.sld_keskinlik = QSlider(Qt.Orientation.Horizontal); self.sld_keskinlik.setRange(0, 255); self.sld_keskinlik.setValue(128); self.sld_keskinlik.valueChanged.connect(lambda v: self.kamera_ayar_degisti(cv2.CAP_PROP_SHARPNESS, v))
        self.cmb_kayit_format = QComboBox(); self.cmb_kayit_format.addItem("PNG", "png"); self.cmb_kayit_format.addItem("JPG", "jpg")
        self.spn_jpg_kalite = QSpinBox(); self.spn_jpg_kalite.setRange(50, 100); self.spn_jpg_kalite.setValue(95)
        self.lbl_res = QLabel(); self.lbl_sat = QLabel(); self.lbl_sharp = QLabel(); self.lbl_fmt = QLabel(); self.lbl_qual = QLabel()
        g_kam_form.addRow(self.lbl_res, self.cmb_cozunurluk); g_kam_form.addRow(self.lbl_sat, self.sld_doygunluk); g_kam_form.addRow(self.lbl_sharp, self.sld_keskinlik); g_kam_form.addRow(self.lbl_fmt, self.cmb_kayit_format); g_kam_form.addRow(self.lbl_qual, self.spn_jpg_kalite); self.g_kam_grup.setLayout(g_kam_form); l_gel1.addWidget(self.g_kam_grup)

        self.grp_gelismis_motor = QGroupBox(); g_mot_duzen = QVBoxLayout(); g_mot_form = QFormLayout()
        # GT2 kayış: adım/mm = (motor tam adım/tur * mikroadım) / (kasnak dişi * 2 mm hatve)
        # DRV8825 + CNC Shield, jumper yok -> tam adım (1) -> 200*1/(20*2) = 5.0 adım/mm
        self.cmb_mikro_adim = QComboBox()
        for etiket, deger in [("1/1 (jumper yok)", 1), ("1/2", 2), ("1/4", 4), ("1/8", 8), ("1/16", 16), ("1/32 (DRV8825, 3 jumper)", 32)]:
            self.cmb_mikro_adim.addItem(etiket, deger)
        self.spn_kasnak_dis = QSpinBox(); self.spn_kasnak_dis.setRange(10, 80); self.spn_kasnak_dis.setValue(20); self.spn_kasnak_dis.setSuffix(" diş (GT2)")
        self.spn_adim_per_mm = QDoubleSpinBox(); self.spn_adim_per_mm.setRange(0.1, 2000.0); self.spn_adim_per_mm.setDecimals(3)
        self.spn_adim_per_mm.setReadOnly(True); self.spn_adim_per_mm.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.cmb_mikro_adim.currentIndexChanged.connect(self.adim_per_mm_hesapla); self.spn_kasnak_dis.valueChanged.connect(self.adim_per_mm_hesapla)
        self.adim_per_mm_hesapla()
        self.spn_motor_hiz = QSpinBox(); self.spn_motor_hiz.setRange(30, 16000); self.spn_motor_hiz.setValue(1200); self.spn_motor_hiz.setSuffix(" µs")
        self.spn_titresim_ms = QSpinBox(); self.spn_titresim_ms.setRange(0, 10000); self.spn_titresim_ms.setValue(1000); self.spn_titresim_ms.setSuffix(" ms")
        self.spn_max_x = QDoubleSpinBox(); self.spn_max_x.setRange(5.0, 200.0); self.spn_max_x.setValue(40.0); self.spn_max_x.setSuffix(" cm")
        self.spn_max_y = QDoubleSpinBox(); self.spn_max_y.setRange(5.0, 200.0); self.spn_max_y.setValue(40.0); self.spn_max_y.setSuffix(" cm")
        self.lbl_coeff = QLabel(); self.lbl_delay = QLabel(); self.lbl_wait = QLabel()
        g_mot_form.addRow("Mikro adım:", self.cmb_mikro_adim); g_mot_form.addRow("Kasnak:", self.spn_kasnak_dis)
        self.chk_bosta_birak = QCheckBox("Boştayken motorları serbest bırak (sessiz, elle itilebilir)")
        self.chk_bosta_birak.setToolTip("Açık: motor durunca 1 sn sonra akımı keser, ses biter, kızak elle itilebilir.\nElle ittikten sonra mutlaka 'Burayı Sıfırla'ya basın.\nKapalı: motorlar hep kilitli kalır, konum elle bozulamaz (ama vızıltı devam eder).")
        self.chk_bosta_birak.setChecked(bool(getattr(self, "config_verisi", {}).get("motor_idle_release", True)))
        self.chk_bosta_birak.toggled.connect(self.bosta_birak_degisti)
        g_mot_form.addRow(self.chk_bosta_birak)
        g_mot_form.addRow(self.lbl_coeff, self.spn_adim_per_mm); g_mot_form.addRow(self.lbl_delay, self.spn_motor_hiz); g_mot_form.addRow(self.lbl_wait, self.spn_titresim_ms); g_mot_form.addRow("Max X:", self.spn_max_x); g_mot_form.addRow("Max Y:", self.spn_max_y)
        self.btn_ayar_gonder = QPushButton(); self.btn_ayar_gonder.clicked.connect(self.gelismis_motor_ayarlarini_gonder); g_mot_form.addRow(self.btn_ayar_gonder); g_mot_duzen.addLayout(g_mot_form)

        jog_grid = QGridLayout()
        self.spn_jog_x = QDoubleSpinBox(); self.spn_jog_x.setRange(0.5, 50.0); self.spn_jog_x.setValue(5.0); self.spn_jog_x.setSuffix(" mm")
        self.spn_jog_y = QDoubleSpinBox(); self.spn_jog_y.setRange(0.5, 50.0); self.spn_jog_y.setValue(5.0); self.spn_jog_y.setSuffix(" mm")
        btn_x_eksi = QPushButton("◄ X-"); btn_x_arti = QPushButton("X+ ►"); btn_y_eksi = QPushButton("▼ Y-"); btn_y_arti = QPushButton("▲ Y+")

        btn_eve_don = QPushButton("🏠 Eve Dön (0,0)")
        btn_eve_don.setStyleSheet("background-color: #5c007a; color: white; font-weight: bold;")
        btn_eve_don.clicked.connect(lambda: self.arduino_thread.komut_gonder("STOP"))

        btn_sifirla = QPushButton("📍 Burayı Sıfırla")
        btn_sifirla.setStyleSheet("font-weight: bold;")
        btn_sifirla.setToolTip("Kızağın şu anki yerini (0,0) kabul eder.\nMotorlar önce kilitlenir ve oturur, sıfır ondan sonra alınır.")
        btn_sifirla.clicked.connect(self.burayi_sifirla)

        btn_x_eksi.clicked.connect(lambda: self.manuel_jog('X', -1)); btn_x_arti.clicked.connect(lambda: self.manuel_jog('X', 1))
        btn_y_eksi.clicked.connect(lambda: self.manuel_jog('Y', -1)); btn_y_arti.clicked.connect(lambda: self.manuel_jog('Y', 1))

        jog_grid.addWidget(QLabel("X Adım:"), 0, 0); jog_grid.addWidget(self.spn_jog_x, 0, 1); jog_grid.addWidget(btn_x_eksi, 0, 2); jog_grid.addWidget(btn_x_arti, 0, 3)
        jog_grid.addWidget(QLabel("Y Adım:"), 1, 0); jog_grid.addWidget(self.spn_jog_y, 1, 1); jog_grid.addWidget(btn_y_eksi, 1, 2); jog_grid.addWidget(btn_y_arti, 1, 3)
        jog_grid.addWidget(btn_eve_don, 2, 0, 1, 2); jog_grid.addWidget(btn_sifirla, 2, 2, 1, 2)
        g_mot_duzen.addLayout(jog_grid)

        self.grp_gelismis_motor.setLayout(g_mot_duzen); l_gel1.addWidget(self.grp_gelismis_motor); l_gel1.addStretch(); self.scroll_gelismis_1.setWidget(w_gel1); self.sag_alt_sekmeler_1.addTab(self.scroll_gelismis_1, ""); self.sag_alt_sekmeler_1.setTabVisible(1, False)

        self.chk_oto_devam = QCheckBox(); self.chk_oto_devam.setChecked(self.config_verisi.get("oto_devam", True)); self.chk_oto_devam.toggled.connect(self._oto_devam_degisti)
        self.chk_oto_devam.setStyleSheet("font-weight: bold;"); ust_duzen.addWidget(self.chk_oto_devam)
        self.aksiyon_satir = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.btn_baslat = QPushButton(); self.btn_baslat.setEnabled(False); self.btn_baslat.setStyleSheet("background-color: #2e7d32; color: white; font-weight: bold; border-radius: 4px;"); self.btn_baslat.clicked.connect(self.taramayi_baslat)
        self.btn_duraklat = QPushButton(); self.btn_duraklat.setEnabled(False); self.btn_duraklat.setStyleSheet("background-color: #f57c00; color: white; font-weight: bold; border-radius: 4px;"); self.btn_duraklat.clicked.connect(self.tarama_duraklat_devam)
        self.btn_stop = QPushButton(); self.btn_stop.setEnabled(False); self.btn_stop.setStyleSheet("background-color: #5c007a; color: white; font-weight: bold; border-radius: 4px;"); self.btn_stop.clicked.connect(lambda: self.taramayi_durdur("User STOP"))
        self.aksiyon_satir.addWidget(self.btn_baslat); self.aksiyon_satir.addWidget(self.btn_duraklat); self.aksiyon_satir.addWidget(self.btn_stop); ust_duzen.addLayout(self.aksiyon_satir)

        ust_duzen.addSpacing(15)
        self.btn_acil_stop = QPushButton(); self.btn_acil_stop.setEnabled(False); self.btn_acil_stop.setStyleSheet("background-color: #b71c1c; color: white; font-weight: bold; border-radius: 4px; border: 2px dashed #ff5252; letter-spacing: 1px;"); self.btn_acil_stop.clicked.connect(self.tarama_acil_stop); ust_duzen.addWidget(self.btn_acil_stop)

        v_splitter.addWidget(ust_kisim)
        self.txt_log = QTextEdit(); self.txt_log.setObjectName("TerminalText"); self.txt_log.setReadOnly(True); self.txt_log.setMinimumHeight(60); v_splitter.addWidget(self.txt_log)
        v_splitter.setSizes([600, 150]); sag_ana_duzen.addWidget(v_splitter); self.splitter_1.addWidget(sag_kapsayici); self.splitter_1.setStretchFactor(0, 3); self.splitter_1.setStretchFactor(1, 1)

    def birlestirme_sekmesi_kur(self):
        ana_duzen = QHBoxLayout(self.sekme_birlestirme); ana_duzen.setContentsMargins(4, 4, 4, 4)
        self.splitter_2 = QSplitter(Qt.Orientation.Horizontal); self.splitter_2.setChildrenCollapsible(False); self.splitter_2.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding); ana_duzen.addWidget(self.splitter_2)
        self.birlesik_ekran = self._esnek_ekran_olustur(); self.splitter_2.addWidget(self.birlesik_ekran)
        sag_kapsayici = QWidget(); sag_kapsayici.setMinimumWidth(220); sag_ana_duzen = QVBoxLayout(sag_kapsayici); sag_ana_duzen.setContentsMargins(4, 0, 0, 0)
        v_splitter = QSplitter(Qt.Orientation.Vertical); v_splitter.setChildrenCollapsible(False)
        ust_kisim = QWidget(); ust_duzen = QVBoxLayout(ust_kisim); ust_duzen.setContentsMargins(0, 0, 0, 0)

        self.sag_alt_sekmeler_2 = QTabWidget(); ust_duzen.addWidget(self.sag_alt_sekmeler_2, stretch=1)
        scroll_cv_temel = QScrollArea(); scroll_cv_temel.setWidgetResizable(True); w_cv1 = QWidget(); l_cv1 = QVBoxLayout(w_cv1)
        self.klasor_grup = QGroupBox(); klasor_grid = QGridLayout()
        self.txt_klasor_yolu = QLineEdit(); self.txt_klasor_yolu.setReadOnly(True); self.btn_klasor_sec = QPushButton(); self.btn_klasor_sec.clicked.connect(self.klasor_sec_diyalogu)
        self.lbl_klasor_bilgi = QLabel(); self.lbl_klasor_bilgi.setWordWrap(True)
        klasor_grid.addWidget(self.txt_klasor_yolu, 0, 0); klasor_grid.addWidget(self.btn_klasor_sec, 0, 1); klasor_grid.addWidget(self.lbl_klasor_bilgi, 1, 0, 1, 2)
        self.klasor_grup.setLayout(klasor_grid); l_cv1.addWidget(self.klasor_grup)

        self.temel_cv_grup = QGroupBox(); temel_cv_form = QFormLayout()
        self.cmb_birlestirme_modu = QComboBox(); self.cmb_birlestirme_modu.addItem("★ Free Optical Alignment (ignores motor grid, Recommended)", "serbest"); self.cmb_birlestirme_modu.addItem("OptiScan Optimal (Tilt + Focus-aware)", "optiscan_optimal"); self.cmb_birlestirme_modu.addItem("Max Quality (ECC + Multi-band)", "maks_kalite"); self.cmb_birlestirme_modu.addItem("Smart + Multi-band Blending", "akilli_multiband"); self.cmb_birlestirme_modu.addItem("Smart + ECC Sub-pixel Refinement", "akilli_ecc"); self.cmb_birlestirme_modu.addItem("Smart Optical Alignment", "akilli"); self.cmb_birlestirme_modu.addItem("Hybrid SIFT+AKAZE", "hibrit_rigid"); self.cmb_birlestirme_modu.addItem("Direct Grid Matrix", "izgara"); self.cmb_birlestirme_modu.addItem("Smart Optical Alignment (Nov 19: Stitcher + Grid Fallback)", "akilli_19kasim"); self.cmb_birlestirme_modu.addItem("OpenCV Stitcher - Row by Row", "cv_satir"); self.cmb_birlestirme_modu.addItem("OpenCV Stitcher - SCANS", "cv_scans"); self.cmb_birlestirme_modu.addItem("OpenCV Stitcher - PANORAMA", "cv_panorama")
        self.spn_ortusme = QSpinBox(); self.spn_ortusme.setRange(0, 60); self.spn_ortusme.setValue(20)
        self.chk_max_res = QCheckBox(); self.chk_max_res.toggled.connect(self.max_cozunurluk_degisti)
        self.lbl_mode = QLabel(); self.lbl_overlap = QLabel()
        temel_cv_form.addRow(self.lbl_mode, self.cmb_birlestirme_modu); temel_cv_form.addRow(self.lbl_overlap, self.spn_ortusme); temel_cv_form.addRow(self.chk_max_res); self.temel_cv_grup.setLayout(temel_cv_form); l_cv1.addWidget(self.temel_cv_grup); l_cv1.addWidget(self._mail_paneli_olustur("birlestirme")); l_cv1.addStretch(); scroll_cv_temel.setWidget(w_cv1); self.sag_alt_sekmeler_2.addTab(scroll_cv_temel, "")

        scroll_cv_gel = QScrollArea(); scroll_cv_gel.setWidgetResizable(True); w_cv2 = QWidget(); l_cv2 = QVBoxLayout(w_cv2)
        self.g_cv_grup = QGroupBox(); g_cv_form = QFormLayout()
        self.spn_sift_nokta = QSpinBox(); self.spn_sift_nokta.setRange(200, 10000); self.spn_sift_nokta.setValue(2000)
        self.spn_lowe_orani = QDoubleSpinBox(); self.spn_lowe_orani.setRange(0.40, 0.95); self.spn_lowe_orani.setValue(0.75)
        self.spn_min_inlier = QSpinBox(); self.spn_min_inlier.setRange(4, 100); self.spn_min_inlier.setValue(6)
        self.spn_guven_esigi = QDoubleSpinBox(); self.spn_guven_esigi.setRange(0.1, 2.0); self.spn_guven_esigi.setValue(0.6)
        self.spn_feather_px = QSpinBox(); self.spn_feather_px.setRange(1, 200); self.spn_feather_px.setValue(50)
        self.spn_max_genislik = QSpinBox(); self.spn_max_genislik.setRange(0, 3840); self.spn_max_genislik.setValue(960)
        self.chk_clahe = QCheckBox(); self.chk_clahe.setChecked(True); self.chk_isik = QCheckBox(); self.chk_isik.setChecked(True); self.chk_auto_crop = QCheckBox(); self.chk_auto_crop.setChecked(True)
        self.cmb_cikti_format = QComboBox(); self.cmb_cikti_format.addItem("PNG", "png"); self.cmb_cikti_format.addItem("JPG", "jpg")
        self.lbl_nfeat = QLabel(); self.lbl_lowe = QLabel(); self.lbl_inlier = QLabel(); self.lbl_conf = QLabel(); self.lbl_blend = QLabel(); self.lbl_maxw = QLabel(); self.lbl_out_fmt = QLabel()
        g_cv_form.addRow(self.lbl_nfeat, self.spn_sift_nokta); g_cv_form.addRow(self.lbl_lowe, self.spn_lowe_orani); g_cv_form.addRow(self.lbl_inlier, self.spn_min_inlier); g_cv_form.addRow(self.lbl_conf, self.spn_guven_esigi); g_cv_form.addRow(self.lbl_blend, self.spn_feather_px); g_cv_form.addRow(self.lbl_maxw, self.spn_max_genislik); g_cv_form.addRow(self.chk_clahe); g_cv_form.addRow(self.chk_isik); g_cv_form.addRow(self.chk_auto_crop); g_cv_form.addRow(self.lbl_out_fmt, self.cmb_cikti_format)
        self.g_cv_grup.setLayout(g_cv_form); l_cv2.addWidget(self.g_cv_grup); l_cv2.addStretch(); scroll_cv_gel.setWidget(w_cv2); self.sag_alt_sekmeler_2.addTab(scroll_cv_gel, ""); self.sag_alt_sekmeler_2.setTabVisible(1, False)

        cv_btn_satir = QHBoxLayout()
        self.btn_opencv_baslat = QPushButton(); self.btn_opencv_baslat.setFixedHeight(36); self.btn_opencv_baslat.setStyleSheet("background-color: #1565c0; color: white; font-weight: bold;"); self.btn_opencv_baslat.clicked.connect(self.manuel_opencv_birlestir)
        self.btn_tam_boyut_ac = QPushButton(); self.btn_tam_boyut_ac.setEnabled(False); self.btn_tam_boyut_ac.setFixedHeight(36); self.btn_tam_boyut_ac.clicked.connect(self.sonuc_dosyasini_ac)
        cv_btn_satir.addWidget(self.btn_opencv_baslat); cv_btn_satir.addWidget(self.btn_tam_boyut_ac); ust_duzen.addLayout(cv_btn_satir)
        self.pbar_opencv = QProgressBar(); self.pbar_opencv.setFixedHeight(18); ust_duzen.addWidget(self.pbar_opencv)
        v_splitter.addWidget(ust_kisim)

        self.txt_opencv_log = QTextEdit(); self.txt_opencv_log.setObjectName("TerminalText"); self.txt_opencv_log.setReadOnly(True); self.txt_opencv_log.setMinimumHeight(60)
        v_splitter.addWidget(self.txt_opencv_log); v_splitter.setSizes([600, 150]); sag_ana_duzen.addWidget(v_splitter)
        self.splitter_2.addWidget(sag_kapsayici); self.splitter_2.setStretchFactor(0, 3); self.splitter_2.setStretchFactor(1, 1)

    def ai_sekmesi_kur(self):
        ana_duzen = QHBoxLayout(self.sekme_ai); ana_duzen.setContentsMargins(4, 4, 4, 4)
        self.splitter_3 = QSplitter(Qt.Orientation.Horizontal); self.splitter_3.setChildrenCollapsible(False); self.splitter_3.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding); ana_duzen.addWidget(self.splitter_3)
        self.ai_ekran = self._esnek_ekran_olustur(); self.splitter_3.addWidget(self.ai_ekran)

        sag_kapsayici = QWidget(); sag_kapsayici.setMinimumWidth(220); sag_ana_duzen = QVBoxLayout(sag_kapsayici); sag_ana_duzen.setContentsMargins(4, 0, 0, 0)
        v_splitter = QSplitter(Qt.Orientation.Vertical); v_splitter.setChildrenCollapsible(False)
        ust_kisim = QWidget(); ust_duzen = QVBoxLayout(ust_kisim); ust_duzen.setContentsMargins(0, 0, 0, 0)

        scroll_ai = QScrollArea(); scroll_ai.setWidgetResizable(True); w_ai = QWidget(); l_ai = QVBoxLayout(w_ai)
        self.ai_cfg_grup = QGroupBox(); ai_form = QFormLayout(); self.lbl_provider = QLabel()
        self.cmb_ai_provider = QComboBox(); self.cmb_ai_provider.addItem("OpenAI (ChatGPT)", "openai"); self.cmb_ai_provider.addItem("Anthropic (Claude)", "anthropic"); self.cmb_ai_provider.addItem("Groq", "groq"); self.cmb_ai_provider.addItem("OpenRouter", "openrouter"); self.cmb_ai_provider.addItem("Gemini", "gemini"); self.cmb_ai_provider.currentIndexChanged.connect(self.ai_saglayici_degisti)
        self.lbl_ai_model = QLabel(); self.cmb_ai_model = QComboBox(); self.cmb_ai_model.setEditable(True)
        gorsel_satir = QHBoxLayout(); self.txt_ai_gorsel_yol = QLineEdit(); self.txt_ai_gorsel_yol.setReadOnly(True); self.btn_ai_gorsel_sec = QPushButton(); self.btn_ai_gorsel_sec.clicked.connect(self.ai_gorsel_sec_diyalogu)
        gorsel_satir.addWidget(self.txt_ai_gorsel_yol, stretch=1); gorsel_satir.addWidget(self.btn_ai_gorsel_sec)
        self.chk_ai_max_res = QCheckBox(); self.lbl_key_durum = QLabel(); self.lbl_key_durum.setWordWrap(True)
        ai_form.addRow(self.lbl_provider, self.cmb_ai_provider); ai_form.addRow(self.lbl_ai_model, self.cmb_ai_model); ai_form.addRow(gorsel_satir); ai_form.addRow(self.chk_ai_max_res); ai_form.addRow(self.lbl_key_durum); self.ai_cfg_grup.setLayout(ai_form); l_ai.addWidget(self.ai_cfg_grup); l_ai.addWidget(self._mail_paneli_olustur("ai"))

        self.grp_gelismis_ai = QGroupBox(); g_ai_form = QFormLayout()
        self.lbl_oai_key = QLabel(); self.txt_openai_key = QLineEdit(); self.txt_openai_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.lbl_ant_key = QLabel(); self.txt_anthropic_key = QLineEdit(); self.txt_anthropic_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.lbl_groq_key = QLabel(); self.txt_groq_key = QLineEdit(); self.txt_groq_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.lbl_or_key = QLabel(); self.txt_openrouter_key = QLineEdit(); self.txt_openrouter_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.lbl_gem_key = QLabel(); self.txt_gemini_key = QLineEdit(); self.txt_gemini_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.btn_key_kaydet = QPushButton(); self.btn_key_kaydet.clicked.connect(self.apileri_dosyaya_kaydet)
        g_ai_form.addRow(self.lbl_oai_key, self.txt_openai_key); g_ai_form.addRow(self.lbl_ant_key, self.txt_anthropic_key); g_ai_form.addRow(self.lbl_groq_key, self.txt_groq_key); g_ai_form.addRow(self.lbl_or_key, self.txt_openrouter_key); g_ai_form.addRow(self.lbl_gem_key, self.txt_gemini_key); g_ai_form.addRow(self.btn_key_kaydet)
        self.grp_gelismis_ai.setLayout(g_ai_form); self.grp_gelismis_ai.setVisible(False); l_ai.addWidget(self.grp_gelismis_ai)

        self.ai_status_grup = QGroupBox(); st_duzen = QVBoxLayout()
        self.lbl_ai_canli_durum = QLabel(); self.lbl_ai_canli_durum.setWordWrap(True); self.lbl_ai_canli_durum.setStyleSheet("background-color: #1c222b; color: #80deea; font-weight: bold; padding: 6px; border-radius: 4px;")
        st_duzen.addWidget(self.lbl_ai_canli_durum); self.pbar_ai = QProgressBar(); self.pbar_ai.setFixedHeight(14); self.pbar_ai.setTextVisible(False); self.pbar_ai.setStyleSheet("QProgressBar { border: 1px solid #444; border-radius: 3px; } QProgressBar::chunk { background-color: #ab47bc; }")
        st_duzen.addWidget(self.pbar_ai); self.ai_status_grup.setLayout(st_duzen); l_ai.addWidget(self.ai_status_grup)

        self.legend_grup = QGroupBox(); legend_duzen = QVBoxLayout(); self.legend_etiketleri = {}
        for kat, bilgi in HATA_KATEGORILERI.items():
            satir = QHBoxLayout(); kutu_ikon = QLabel("  "); kutu_ikon.setFixedSize(16, 16); b, g, r = bilgi["bgr"]; kutu_ikon.setStyleSheet(f"background-color: rgb({r}, {g}, {b}); border: 1px solid #fff;")
            lbl_aciklama = QLabel(); lbl_aciklama.setWordWrap(True); self.legend_etiketleri[kat] = lbl_aciklama
            satir.addWidget(kutu_ikon); satir.addWidget(lbl_aciklama); satir.addStretch(); legend_duzen.addLayout(satir)
        self.legend_grup.setLayout(legend_duzen); l_ai.addWidget(self.legend_grup)

        self.board_grup = QGroupBox(); board_duzen = QVBoxLayout(); self.lbl_board_sonuc = QLabel(); self.lbl_board_sonuc.setWordWrap(True)
        board_duzen.addWidget(self.lbl_board_sonuc); self.board_grup.setLayout(board_duzen); l_ai.addWidget(self.board_grup)

        scroll_ai.setWidget(w_ai); ust_duzen.addWidget(scroll_ai, stretch=1)

        ai_btn_satir = QGridLayout()
        self.btn_ai_baslat = QPushButton(); self.btn_ai_baslat.setFixedHeight(34); self.btn_ai_baslat.setStyleSheet("background-color: #6a1b9a; color: white; font-weight: bold;"); self.btn_ai_baslat.clicked.connect(self.ai_analiz_baslat)
        self.btn_ai_iptal = QPushButton(); self.btn_ai_iptal.setEnabled(False); self.btn_ai_iptal.setFixedHeight(34); self.btn_ai_iptal.setStyleSheet("background-color: #c62828; color: white; font-weight: bold;"); self.btn_ai_iptal.clicked.connect(self.ai_analiz_iptal_et)
        self.btn_ai_tam_ac = QPushButton(); self.btn_ai_tam_ac.setEnabled(False); self.btn_ai_tam_ac.setFixedHeight(32); self.btn_ai_tam_ac.clicked.connect(self.ai_sonuc_dosyasini_ac)
        self.btn_ai_klasor_ac = QPushButton(); self.btn_ai_klasor_ac.setEnabled(False); self.btn_ai_klasor_ac.setFixedHeight(32); self.btn_ai_klasor_ac.clicked.connect(self.ai_sonuc_klasorunu_ac)
        ai_btn_satir.addWidget(self.btn_ai_baslat, 0, 0); ai_btn_satir.addWidget(self.btn_ai_iptal, 0, 1); ai_btn_satir.addWidget(self.btn_ai_tam_ac, 1, 0); ai_btn_satir.addWidget(self.btn_ai_klasor_ac, 1, 1); ust_duzen.addLayout(ai_btn_satir)
        v_splitter.addWidget(ust_kisim)

        self.findings_grup = QGroupBox(); findings_duzen = QVBoxLayout(); self.txt_ai_rapor = QTextEdit(); self.txt_ai_rapor.setObjectName("TerminalText"); self.txt_ai_rapor.setReadOnly(True); self.txt_ai_rapor.setMinimumHeight(60)
        findings_duzen.addWidget(self.txt_ai_rapor); self.findings_grup.setLayout(findings_duzen); v_splitter.addWidget(self.findings_grup)
        v_splitter.setSizes([450, 300]); sag_ana_duzen.addWidget(v_splitter); self.splitter_3.addWidget(sag_kapsayici); self.splitter_3.setStretchFactor(0, 3); self.splitter_3.setStretchFactor(1, 1)
        self.ai_saglayici_degisti()

    def max_cozunurluk_degisti(self, aktif): self.spn_max_genislik.setEnabled(not aktif); self.chk_ai_max_res.setChecked(aktif)
    def ai_saglayici_degisti(self):
        provider = self.cmb_ai_provider.currentData(); self.cmb_ai_model.clear()
        if provider == "anthropic": self.cmb_ai_model.addItem("claude-3-5-sonnet-20241022", "claude-3-5-sonnet-20241022"); self.cmb_ai_model.addItem("claude-3-5-haiku-20241022", "claude-3-5-haiku-20241022")
        elif provider == "openai": self.cmb_ai_model.addItem("gpt-6-sol", "gpt-6-sol"); self.cmb_ai_model.addItem("gpt-6-luna", "gpt-6-luna")
        elif provider == "groq": self.cmb_ai_model.addItem("qwen/qwen3.8-27b", "qwen/qwen3.8-27b"); self.cmb_ai_model.addItem("llama-3.2-90b-vision-preview", "llama-3.2-90b-vision-preview")
        elif provider == "openrouter": self.cmb_ai_model.addItem("anthropic/claude-3.5-sonnet", "anthropic/claude-3.5-sonnet"); self.cmb_ai_model.addItem("openai/gpt-6-luna", "openai/gpt-6-luna")
        else: self.cmb_ai_model.addItem("gemini-3.8-flash", "gemini-3.8-flash"); self.cmb_ai_model.addItem("gemini-3.8-pro", "gemini-3.8-pro")

    def dil_secildi(self): self.dil = self.cmb_dil.currentData(); self.dili_uygula(); self.log_ekle(f"[System] UI Language switched to {self.dil}.")

    def dili_uygula(self):
        dar = self.dar_ekran_aktif
        self.setWindowTitle(self.t("win_title")); self.lbl_baslik.setText(self.t("header")); self.btn_config.setText(self.t("btn_config"))
        if dar: self.btn_gelismis.setText(self.t("adv_on_short") if self.gelismis_mod else self.t("adv_off_short"))
        else: self.btn_gelismis.setText(self.t("adv_on") if self.gelismis_mod else self.t("adv_off"))

        self.sekmeler.setTabText(0, self.t("tab_scan")); self.sekmeler.setTabText(1, self.t("tab_stitch")); self.sekmeler.setTabText(2, self.t("tab_ai"))
        self.sag_alt_sekmeler_1.setTabText(0, self.t("sub_basic")); self.sag_alt_sekmeler_1.setTabText(1, self.t("sub_adv")); self.sag_alt_sekmeler_2.setTabText(0, self.t("sub_basic")); self.sag_alt_sekmeler_2.setTabText(1, self.t("sub_adv"))

        if not (self.kamera_thread and self.kamera_thread.isRunning()): self.kamera_ekrani.setText(self.t("cam_wait"))
        if not self.son_birlesik_qimage: self.birlesik_ekran.setText(self.t("stitch_wait"))
        if not self.son_ai_qimage: self.ai_ekran.setText(self.t("ai_wait"))

        self.grp_profiller.setTitle(self.t("grp_profiles")); self.txt_profil_adi.setPlaceholderText(self.t("ph_profile_name")); self.btn_profil_kaydet.setText(self.t("btn_save_prof")); self.btn_profil_sil.setText(self.t("btn_del_prof"))
        self.kam_grup.setTitle(self.t("grp_cam")); self.btn_kam_yenile.setText(self.t("btn_refresh_short") if dar else self.t("btn_refresh")); self.btn_kam_ac.setText(self.t("btn_close") if (self.kamera_thread and self.kamera_thread.isRunning()) else self.t("btn_open"))
        self.lbl_bright.setText(self.t("lbl_bright")); self.lbl_contrast.setText(self.t("lbl_contrast")); self.lbl_exposure.setText(self.t("lbl_exposure"))
        self.ard_grup.setTitle(self.t("grp_ard")); self.btn_yenile.setText(self.t("btn_refresh_short") if dar else self.t("btn_refresh")); self.btn_baglan.setText(self.t("btn_disconnect") if self.arduino_thread.dinliyor else self.t("btn_connect"))
        self.tar_grup.setTitle(self.t("grp_scan")); self.lbl_area_x.setText(self.t("lbl_area_x")); self.lbl_area_y.setText(self.t("lbl_area_y")); self.lbl_step_x.setText(self.t("lbl_step_x")); self.lbl_step_y.setText(self.t("lbl_step_y")); self.lbl_plan.setText(self.t("lbl_plan")); self.lbl_folder.setText(self.t("lbl_folder")); self.txt_ozel_klasor.setPlaceholderText(self.t("ph_folder")); self.mail_panel_metinlerini_uygula()

        self.chk_oto_devam.setText(self.t("chk_oto_devam")); self.chk_oto_devam.setToolTip(self.t("tip_oto_devam"))
        self.btn_baslat.setText(self.t("btn_start")); self.btn_stop.setText(self.t("btn_stop_short") if dar else self.t("btn_stop")); self.btn_duraklat.setText(self.t("btn_resume") if getattr(self, 'tarama_duraklatildi', False) else self.t("btn_pause")); self.btn_acil_stop.setText(self.t("btn_estop"))

        self.smtp_grup.setTitle(self.t("grp_smtp")); self.lbl_sender.setText(self.t("lbl_sender")); self.lbl_pass.setText(self.t("lbl_pass")); self.txt_smtp_sifre.setPlaceholderText(self.t("ph_pass")); self.lbl_server.setText(self.t("lbl_server")); self.lbl_port.setText(self.t("lbl_port"))
        self.g_kam_grup.setTitle(self.t("grp_adv_cam")); self.lbl_res.setText(self.t("lbl_res")); self.lbl_sat.setText(self.t("lbl_sat")); self.lbl_sharp.setText(self.t("lbl_sharp")); self.lbl_fmt.setText(self.t("lbl_fmt")); self.lbl_qual.setText(self.t("lbl_qual"))
        self.grp_gelismis_motor.setTitle(self.t("grp_motor")); self.lbl_coeff.setText(self.t("lbl_coeff")); self.lbl_delay.setText(self.t("lbl_delay")); self.lbl_wait.setText(self.t("lbl_wait")); self.btn_ayar_gonder.setText(self.t("btn_write_cfg"))
        self.klasor_grup.setTitle(self.t("grp_st_dir")); self.btn_klasor_sec.setText(self.t("btn_sel_dir"))
        if not self.txt_klasor_yolu.text(): self.lbl_klasor_bilgi.setText(self.t("dir_none"))
        self.temel_cv_grup.setTitle(self.t("grp_st_method")); self.lbl_mode.setText(self.t("lbl_mode")); self.lbl_overlap.setText(self.t("lbl_overlap")); self.chk_max_res.setText(self.t("chk_max_res"))
        self.g_cv_grup.setTitle(self.t("grp_adv_cv")); self.lbl_nfeat.setText(self.t("lbl_nfeat")); self.lbl_lowe.setText(self.t("lbl_lowe")); self.lbl_inlier.setText(self.t("lbl_inlier")); self.lbl_conf.setText(self.t("lbl_conf")); self.lbl_blend.setText(self.t("lbl_blend")); self.lbl_maxw.setText(self.t("lbl_maxw")); self.chk_clahe.setText(self.t("chk_clahe")); self.chk_isik.setText(self.t("chk_isik")); self.chk_auto_crop.setText(self.t("chk_crop")); self.lbl_out_fmt.setText(self.t("lbl_out_fmt"))
        self.btn_opencv_baslat.setText(self.t("btn_stitch")); self.btn_tam_boyut_ac.setText(self.t("btn_open_full"))
        self.ai_cfg_grup.setTitle(self.t("grp_ai_cfg")); self.lbl_provider.setText(self.t("lbl_provider")); self.chk_ai_max_res.setText(self.t("chk_ai_max_res"))

        self.grp_gelismis_ai.setTitle(self.t("grp_adv_ai")); self.lbl_oai_key.setText(self.t("lbl_oai_key")); self.txt_openai_key.setPlaceholderText(self.t("ph_oai_key")); self.lbl_ant_key.setText(self.t("lbl_ant_key")); self.txt_anthropic_key.setPlaceholderText(self.t("ph_ant_key")); self.lbl_groq_key.setText(self.t("lbl_groq_key")); self.txt_groq_key.setPlaceholderText(self.t("ph_groq_key")); self.lbl_or_key.setText(self.t("lbl_or_key")); self.txt_openrouter_key.setPlaceholderText(self.t("ph_or_key")); self.lbl_gem_key.setText(self.t("lbl_gem_key")); self.txt_gemini_key.setPlaceholderText(self.t("ph_gem_key")); self.btn_key_kaydet.setText(self.t("btn_save_key"))

        self.lbl_ai_model.setText(self.t("lbl_ai_model")); self.btn_ai_gorsel_sec.setText(self.t("btn_sel_img")); self.btn_ai_baslat.setText(self.t("btn_run_ai")); self.btn_ai_iptal.setText(self.t("btn_cancel_ai")); self.btn_ai_tam_ac.setText(self.t("btn_open_full")); self.btn_ai_klasor_ac.setText(self.t("btn_open_folder"))
        self.ai_status_grup.setTitle(self.t("grp_ai_status")); self.legend_grup.setTitle(self.t("grp_legend")); self.board_grup.setTitle(self.t("grp_board_guess")); self.findings_grup.setTitle(self.t("grp_ai_findings"))

        if not self.ai_timer.isActive() and not self.son_ai_qimage: self.lbl_ai_canli_durum.setText(self.t("status_idle"))
        yok = "YOK" if self.dil == "TR" else "NO"
        oai_ok = "OK" if self.txt_openai_key.text().strip() else yok; ant_ok = "OK" if self.txt_anthropic_key.text().strip() else yok; gr_ok = "OK" if self.txt_groq_key.text().strip() else yok; or_ok = "OK" if self.txt_openrouter_key.text().strip() else yok; gem_ok = "OK" if self.txt_gemini_key.text().strip() else yok
        self.lbl_key_durum.setText(self.t("lbl_key_status").format(oai_st=oai_ok, ant_st=ant_ok, gr_st=gr_ok, or_st=or_ok, gem_st=gem_ok))
        if not self.son_ai_qimage: self.lbl_board_sonuc.setText(self.t("board_unknown"))
        for kat, lbl in self.legend_etiketleri.items(): lbl.setText(HATA_KATEGORILERI[kat][self.dil])
        sh_cfg = self.config_verisi.get("shortcuts", {})
        self.btn_baslat.setToolTip(sh_cfg.get("start", "F5")); self.btn_stop.setToolTip(sh_cfg.get("stop", "Esc")); self.btn_opencv_baslat.setToolTip(sh_cfg.get("stitch", "F6")); self.btn_ai_baslat.setToolTip(sh_cfg.get("ai", "F7"))
        self.tahmini_kare_hesapla()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "_toastlar", None): self._toastlari_yerlestir()
        self._dar_ekran_duzeni_guncelle(self.width()); QTimer.singleShot(0, self._tum_onizlemeleri_yenile)

    def log_ekle(self, mesaj):
        damgali = f"[{datetime.now().strftime('%H:%M:%S')}] {mesaj}"; self.txt_log.append(damgali)
        try:
            with open(self.oturum_log_dosyasi, "a", encoding="utf-8") as f: f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {mesaj}\n")
        except Exception: pass
        self._logdan_bildirim(mesaj)

    def opencv_log_ekle(self, mesaj):
        damgali = f"[{datetime.now().strftime('%H:%M:%S')}] {mesaj}"; self.txt_opencv_log.append(damgali)
        try:
            with open(self.oturum_log_dosyasi, "a", encoding="utf-8") as f: f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {mesaj}\n")
        except Exception: pass
        self._logdan_bildirim(mesaj)

    def gelismis_mod_degistir(self):
        self.gelismis_mod = self.btn_gelismis.isChecked(); self.dili_uygula()
        self.sag_alt_sekmeler_1.setTabVisible(1, self.gelismis_mod); self.sag_alt_sekmeler_2.setTabVisible(1, self.gelismis_mod); self.grp_gelismis_ai.setVisible(self.gelismis_mod)
        if self.gelismis_mod: self.sag_alt_sekmeler_1.setCurrentIndex(1); self.sag_alt_sekmeler_2.setCurrentIndex(1)

    MOTOR_TAM_ADIM_TUR = 200   # NEMA17 1.8°
    GT2_HATVE_MM = 2.0

    def adim_per_mm_hesapla(self):
        mikro = self.cmb_mikro_adim.currentData() or 1
        mm_tur = self.spn_kasnak_dis.value() * self.GT2_HATVE_MM
        self.spn_adim_per_mm.setValue((self.MOTOR_TAM_ADIM_TUR * mikro) / mm_tur)
        at = getattr(self, "arduino_thread", None)
        if at is not None and at.dinliyor: self.gelismis_motor_ayarlarini_gonder()

    def gelismis_motor_ayarlarini_gonder(self):
        if not self.arduino_thread.dinliyor: self.bildirim(self.t("msg_connect_ard"), "hata"); return
        self.arduino_thread.komut_gonder(f"CFG:{self.spn_adim_per_mm.value():.4f},{self.spn_motor_hiz.value()},{self.spn_titresim_ms.value()},{self.spn_max_x.value():.1f},{self.spn_max_y.value():.1f}")
        self.arduino_thread.komut_gonder(f"HOLD:{0 if self.chk_bosta_birak.isChecked() else 1}")

    def bosta_birak_degisti(self, isaretli):
        self.config_verisi["motor_idle_release"] = bool(isaretli); self.ayarlari_kaydet()
        if self.arduino_thread.dinliyor: self.arduino_thread.komut_gonder(f"HOLD:{0 if isaretli else 1}")

    def burayi_sifirla(self):
        if not self.arduino_thread.dinliyor: self.bildirim(self.t("msg_connect_ard"), "hata"); return
        if self.tarama_aktif: self.bildirim(self.t("toast_jog_scan"), "hata"); return
        self.arduino_thread.komut_gonder("ZERO")

    def _arduino_satiri(self, mesaj):
        if mesaj.endswith("ZERO_SET"): self.bildirim("Sıfır noktası ayarlandı (0,0). Motorlar kilitlendi." if self.dil == "TR" else "Zero point set (0,0). Motors locked.", "basari")
        elif mesaj.endswith("HOLD_ON"): self.bildirim("Motorlar boştayken de kilitli kalacak." if self.dil == "TR" else "Motors will stay locked when idle.", "bilgi")

    def shortcut_jog(self, eksen, yon):
        if not self.gelismis_mod: self.bildirim(self.t("toast_jog_adv"), "hata"); return
        self.manuel_jog(eksen, yon)

    def manuel_jog(self, eksen, yon):
        if not self.arduino_thread.dinliyor: self.bildirim(self.t("msg_connect_ard"), "hata"); return
        if self.tarama_aktif: self.bildirim(self.t("toast_jog_scan"), "hata"); return
        mesafe = self.spn_jog_x.value() if eksen == 'X' else self.spn_jog_y.value(); hareket = mesafe * yon
        self.log_ekle(f"[JOG] {eksen} ekseninde {hareket:.2f} mm hareket ediliyor...")
        self.arduino_thread.komut_gonder(f"JOG:{eksen},{hareket:.2f}")

    def tahmini_kare_hesapla(self):
        sutun = max(1, int(math.ceil((self.spn_x.value() * 10.0) / self.spn_adim_x.value()))); satir = max(1, int(math.ceil((self.spn_y.value() * 10.0) / self.spn_adim_y.value())))
        self.lbl_tahmini_kare.setText(self.t("plan_fmt").format(r=satir, c=sutun, t=satir * sutun))

    def kameralari_tara(self):
        self.cmb_kamera.clear(); harici, tum = [], []
        if os.name == 'nt':
            for idx in range(5):
                cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
                if cap.isOpened():
                    if cap.read()[0]: etiket = f"USB Camera {idx}"; tum.append((etiket, idx)); harici.append((etiket, idx)) if idx != 0 else None
                    cap.release()
        else:
            dahili = ["integrated", "built-in", "internal", "facetime", "laptop", "webcam"]
            for dev in sorted(glob.glob('/dev/video*')):
                if not dev.replace('/dev/video', '').isdigit(): continue
                idx = int(dev.replace('/dev/video', ''))
                isim = f"/sys/class/video4linux/video{idx}/name"; cihaz_adi = f"Camera {idx}"
                if os.path.exists(isim):
                    try:
                        with open(isim, "r", encoding="utf-8") as f: cihaz_adi = f.read().strip()
                    except: pass
                cap = cv2.VideoCapture(idx, cv2.CAP_V4L2)
                if cap.isOpened():
                    if cap.read()[0]:
                        etiket = f"{cihaz_adi} ({dev})"; tum.append((etiket, idx))
                        if idx != 0 and not any(k in cihaz_adi.lower() for k in dahili): harici.append((etiket, idx))
                    cap.release()
        for etiket, idx in (harici if harici else tum): self.cmb_kamera.addItem(etiket, idx)
        if self.cmb_kamera.count() == 0: self.cmb_kamera.addItem("No USB Microscope Found", -1)

    def portlari_tara(self):
        self.cmb_port.clear(); portlar = serial.tools.list_ports.comports()
        for p in sorted(portlar, key=lambda x: x.device): self.cmb_port.addItem(p.device)
        if not portlar: self.cmb_port.addItem("No Port Found")

    def kamera_baslat_durdur(self):
        if self.kamera_thread and self.kamera_thread.isRunning():
            self.kamera_thread.durdur(); self.kamera_thread = None; self.son_kamera_qimage = None
            self.btn_kam_ac.setText(self.t("btn_open")); self.kamera_ekrani.setText(self.t("cam_stopped"))
        else:
            idx = self.cmb_kamera.currentData()
            if idx is None or idx < 0: self.bildirim(self.t("msg_plug_cam"), "hata"); return
            w, h = self.cmb_cozunurluk.currentData()
            self.kamera_thread = KameraThread(idx, genislik=w, yukseklik=h); self.kamera_thread.yeni_kare.connect(self.goruntu_guncelle); self.kamera_thread.kamera_ariza.connect(self.kamera_ariza_islemi); self.kamera_thread.start()
            self.btn_kam_ac.setText(self.t("btn_close")); self.log_ekle(f"[Camera] Stream started at {w}x{h}.")

    def kamera_ariza_islemi(self, mesaj):
        self.log_ekle(f"[CAMERA ERROR] {mesaj}"); self.btn_kam_ac.setText(self.t("btn_open"))
        if self.tarama_aktif: self.taramayi_durdur(f"Camera Error: {mesaj}")
    def kamera_ayar_degisti(self, prop_id, deger):
        if self.kamera_thread:
            try: self.kamera_thread.ayar_guncelle(prop_id, deger)
            except Exception as e: self.log_ekle(f"[Camera Warning] Ayar uygulanamadı: {e}")
    def goruntu_guncelle(self, qt_img):
        self.son_kamera_qimage = qt_img; self._pixmap_ekrana_sigdir(qt_img, self.kamera_ekrani)

    def arduino_baglan_kes(self):
        if self.arduino_thread.dinliyor:
            self.ping_timer.stop(); self.arduino_thread.baglantiyi_kes()
        else:
            port = self.cmb_port.currentText()
            if not port or "No Port" in port: self.bildirim(self.t("msg_plug_ard"), "hata"); return
            if self.arduino_thread.baglan(port):
                self.ping_timer.start(); self.gelismis_motor_ayarlarini_gonder()

    def arduino_ui_guncelle(self, bagli):
        self.btn_baglan.setText(self.t("btn_disconnect") if bagli else self.t("btn_connect"))
        self.btn_baslat.setEnabled(bagli)
        self.btn_stop.setEnabled(bagli)
        self.btn_duraklat.setEnabled(False)
        self.btn_acil_stop.setEnabled(bagli)

    def taramayi_baslat(self):
        if not self.kamera_thread or not self.kamera_thread.isRunning(): self.bildirim(self.t("msg_open_cam"), "hata"); return
        if self.chk_mail_al.isChecked() and "@" not in self.txt_alici_mail.text().strip(): self.bildirim(self.t("msg_invalid_mail"), "hata"); return
        if not self.arduino_thread.dinliyor: self.bildirim(self.t("msg_connect_ard"), "hata"); return
        if self.tarama_aktif: self.bildirim(self.t("toast_scan_running"), "hata"); return
        for alan, sinir in ((self.spn_x.value(), self.spn_max_x.value()), (self.spn_y.value(), self.spn_max_y.value())):
            if alan > sinir: self.bildirim(self.t("toast_area_limit").format(a=alan, m=sinir), "hata", sure_ms=8000); return
        for alan_cm, adim_mm in ((self.spn_x.value(), self.spn_adim_x.value()), (self.spn_y.value(), self.spn_adim_y.value())):
            if adim_mm > alan_cm * 10.0: self.bildirim(self.t("toast_step_area").format(s=adim_mm, a=alan_cm * 10.0), "uyari")
        if self.gelismis_mod: self.gelismis_motor_ayarlarini_gonder()
        zaman_damgasi = datetime.now().strftime("%Y%m%d_%H%M%S"); girilen = self.txt_ozel_klasor.text().strip()
        if girilen:
            klasor = os.path.join(CAPTURES_DIR, re.sub(r'[\\/*?:"<>|]', "_", girilen))
            if os.path.exists(klasor): klasor = f"{klasor}_{datetime.now().strftime('%H%M%S')}"
        else: klasor = os.path.join(CAPTURES_DIR, f"tarama_{zaman_damgasi}")
        try: os.makedirs(klasor, exist_ok=True)
        except OSError as e: self.bildirim(self.t("toast_dir_err").format(e=e), "hata"); return
        self.aktif_klasor = klasor; self.cekilen_sayisi = 0; self.son_durma_sebebi = ""; self.tarama_baslangic_zamani = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.klasor_bilgisini_guncelle(self.aktif_klasor); self.log_ekle(f"[Output Dir] Frames saving to -> {self.aktif_klasor}")

        self.oto_baslat()
        self.tarama_aktif = True; self.tarama_duraklatildi = False; self.arayuzu_kilitle(True)
        self.arduino_thread.tarama_gonder(self.spn_x.value(), self.spn_y.value(), self.spn_adim_x.value(), self.spn_adim_y.value())

    def _oto_devam_degisti(self, isaretli): self.config_verisi["oto_devam"] = bool(isaretli); self.ayarlari_kaydet()

    def arayuzu_kilitle(self, kilitli):
        self.btn_baslat.setEnabled(not kilitli); self.chk_oto_devam.setEnabled(not kilitli)
        self.btn_stop.setEnabled(True)
        self.btn_duraklat.setEnabled(kilitli)
        self.btn_acil_stop.setEnabled(True)
        if not kilitli:
            self.tarama_duraklatildi = False; self.btn_duraklat.setText(self.t("btn_pause")); self.btn_duraklat.setStyleSheet("background-color: #f57c00; color: white; font-weight: bold; border-radius: 4px;")
        self.spn_x.setEnabled(not kilitli); self.spn_y.setEnabled(not kilitli); self.spn_adim_x.setEnabled(not kilitli); self.spn_adim_y.setEnabled(not kilitli); self.txt_ozel_klasor.setEnabled(not kilitli); self.grp_gelismis_motor.setEnabled(not kilitli); self.grp_profiller.setEnabled(not kilitli)

    def tarama_duraklat_devam(self):
        if not self.tarama_aktif: return
        self.tarama_duraklatildi = not self.tarama_duraklatildi
        if self.tarama_duraklatildi: self.arduino_thread.duraklat_gonder(); self.btn_duraklat.setText(self.t("btn_resume")); self.btn_duraklat.setStyleSheet("background-color: #2e7d32; color: white; font-weight: bold; border-radius: 4px;"); self.log_ekle("[System] Scan PAUSED.")
        else: self.arduino_thread.devam_gonder(); self.btn_duraklat.setText(self.t("btn_pause")); self.btn_duraklat.setStyleSheet("background-color: #f57c00; color: white; font-weight: bold; border-radius: 4px;"); self.log_ekle("[System] Scan RESUMED.")

    def tarama_acil_stop(self):
        self.tarama_aktif = False; self.tarama_duraklatildi = False
        self.arduino_thread.acil_stop_gonder(); self.arayuzu_kilitle(False)
        self.log_ekle(">>> [EMERGENCY STOP] All Arduino operations halted immediately!")
        self.rapor_maili_gonder(basarili_mi=False, baslik_ozeti="EMERGENCY STOP TRIGGERED", detay_metni="Scan aborted via E-STOP button. Machine did not home.", kaynak="tarama")

    def grid_ayarla(self, satir, sutun): self.toplam_satir = satir; self.toplam_sutun = sutun; self.log_ekle(f"[Grid Plan] {satir} Rows x {sutun} Cols = {satir * sutun} total frames.")
    def kare_yakala_ve_ilerle(self, satir, sutun):
        if not self.tarama_aktif: return
        dosya = f"r{satir:02d}_c{sutun:02d}.{self.cmb_kayit_format.currentData()}"
        if self.kamera_thread and self.kamera_thread.fotograf_kaydet(os.path.join(self.aktif_klasor, dosya), self.spn_jpg_kalite.value()):
            self.cekilen_sayisi += 1; self.log_ekle(f"[Captured {self.cekilen_sayisi}/{self.toplam_satir * self.toplam_sutun}] -> {dosya}")
        else: self.log_ekle(f"[Warning] Failed to save frame {dosya}")
        self.arduino_thread.next_gonder()

    def taramayi_durdur(self, sebep="User STOP"):
        self.son_durma_sebebi = sebep; self.btn_stop.setEnabled(False); self.btn_duraklat.setEnabled(False)
        self.arduino_thread.stop_gonder(sebep)

    def tarama_tamamlandi_ui(self, basarili, mesaj=""):
        was_active = self.tarama_aktif
        self.tarama_aktif = False; self.arayuzu_kilitle(False)

        tr = self.dil == "TR"
        if was_active and basarili and self.cekilen_sayisi >= 2:
            kare = self.cekilen_sayisi; self.cekilen_sayisi = 0
            self.klasor_bilgisini_guncelle(self.aktif_klasor); self.sekmeler.setCurrentIndex(1)
            detay = (f"{'Başlangıç' if tr else 'Start'}   : {self.tarama_baslangic_zamani}\n{'Alan' if tr else 'Area'}        : {self.spn_x.value()} cm x {self.spn_y.value()} cm\n"
                     f"{'Adım' if tr else 'Step'}        : {self.spn_adim_x.value()} mm x {self.spn_adim_y.value()} mm\n{'Kare sayısı' if tr else 'Frames'} : {kare}\n{'Klasör' if tr else 'Folder'}      : {self.aktif_klasor}")
            if self.oto_aktif("tarama"):
                if self.son_durma_sebebi: self.oto_iptal("scan stopped by user")   # yarım tarama: zincir devam etmez
                else:
                    self.oto_adim_kaydet("tarama", True, "Tarama Tamamlandı" if tr else "Scan Completed", detay)
                    self.oto_asamaya_gec("birlestirme")
                    if not self.manuel_opencv_birlestir(otomatik_tarama_sonu=True):
                        self.oto_adim_kaydet("birlestirme", False, "Birleştirme başlatılamadı" if tr else "Stitching could not start", "Birleştirme başlatılamadı; ayrıntı log kaydında." if tr else "Stitching could not be started; see the log.")
                    return
            self.bildirim(self.t("toast_scan_done_manual").format(n=kare), "basari", sure_ms=7000)
            self.rapor_maili_gonder(basarili_mi=True, baslik_ozeti="Tarama Tamamlandı" if tr else "Scan Completed", detay_metni=detay, kaynak="tarama")
        elif was_active and basarili:
            neden = (f"Yeterli kare çekilemedi ({self.cekilen_sayisi}); birleştirme için en az 2 kare gerekir." if tr else f"Not enough frames captured ({self.cekilen_sayisi}); stitching needs at least 2.")
            self.log_ekle(f"[Warning] {neden}")
            if self.oto_aktif("tarama"):
                if self.son_durma_sebebi: self.oto_iptal("scan stopped by user")
                else: self.oto_adim_kaydet("tarama", False, "Tarama Yetersiz" if tr else "Scan Insufficient", neden)
        elif not basarili and was_active:
            sebep = getattr(self, 'son_durma_sebebi', '') or mesaj or "Scan aborted before completion"
            self.log_ekle(f">>> [SCAN FAILED] Reason: {sebep}")
            self.rapor_maili_gonder(basarili_mi=False, baslik_ozeti="Scan Process Failed", detay_metni=f"Start Time : {getattr(self, 'tarama_baslangic_zamani', 'Bilinmiyor')}\nTarget Area: {self.spn_x.value()} cm x {self.spn_y.value()} cm\nReason     : {sebep}\nMachine safely returned to HOME (0,0).", kaynak="tarama")

    def klasor_sec_diyalogu(self):
        secilen = QFileDialog.getExistingDirectory(self, self.t("btn_sel_dir"), CAPTURES_DIR if os.path.isdir(CAPTURES_DIR) else RESULTS_DIR)
        if secilen: self.klasor_bilgisini_guncelle(secilen)

    def klasor_bilgisini_guncelle(self, yol):
        self.txt_klasor_yolu.setText(yol)
        self.lbl_klasor_bilgi.setText(self.t("dir_found").format(n=len([f for f in os.listdir(yol) if f.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff')) and not (f.startswith("SONUC_") or f.startswith("RESULT_") or f.startswith("STITCHED_"))])))

    def manuel_opencv_birlestir(self, otomatik_tarama_sonu=False):
        klasor = self.txt_klasor_yolu.text().strip()
        if not klasor or not os.path.isdir(klasor):
            self.opencv_log_ekle(f">>> [FAILED] Klasör bulunamadı veya seçilmedi: '{klasor}'")
            self.bildirim(self.t("msg_invalid_dir"), "hata"); return False
        if self.birlestirme_thread and self.birlestirme_thread.isRunning(): self.bildirim(self.t("toast_stitch_running"), "hata"); return False
        self._son_birlestirme_otomatik = otomatik_tarama_sonu
        ayarlar = {"mod": self.cmb_birlestirme_modu.currentData(), "ortusme": self.spn_ortusme.value(), "max_cozunurluk": self.chk_max_res.isChecked(), "sift_nokta": self.spn_sift_nokta.value(), "lowe_orani": self.spn_lowe_orani.value(), "min_inlier": self.spn_min_inlier.value(), "guven_esigi": self.spn_guven_esigi.value(), "feather_px": self.spn_feather_px.value(), "max_genislik": self.spn_max_genislik.value(), "clahe": self.chk_clahe.isChecked(), "isik_duzeltme": self.chk_isik.isChecked(), "auto_crop": self.chk_auto_crop.isChecked(), "cikti_format": self.cmb_cikti_format.currentData()}
        self.btn_opencv_baslat.setEnabled(False); self.btn_tam_boyut_ac.setEnabled(False); self.pbar_opencv.setValue(5)
        self.birlestirme_thread = OpenCVBirlestirmeThread(klasor, ayarlar); self.birlestirme_thread.log_sinyali.connect(self.opencv_log_ekle); self.birlestirme_thread.ilerleme_sinyali.connect(self.pbar_opencv.setValue); self.birlestirme_thread.birlestirme_bitti.connect(self.opencv_birlestirme_tamamlandi); self.birlestirme_thread.start()
        return True

    def opencv_birlestirme_tamamlandi(self, cikti_yolu, qt_img, ozet_mesaj):
        self.btn_opencv_baslat.setEnabled(True)
        if cikti_yolu and not qt_img.isNull():
            self.son_birlesik_dosya = cikti_yolu; self.son_birlesik_qimage = qt_img; self.btn_tam_boyut_ac.setEnabled(True); self._pixmap_ekrana_sigdir(qt_img, self.birlesik_ekran)
            self.opencv_log_ekle(f">>> [COMPLETED] Kaydedildi -> {cikti_yolu}"); self.txt_ai_gorsel_yol.setText(cikti_yolu)
            self.rapor_maili_gonder(basarili_mi=True, baslik_ozeti="Scan & Image Stitching Completed", detay_metni=f"Start Time  : {getattr(self, 'tarama_baslangic_zamani', 'Bilinmiyor')}\nScan Area   : {self.spn_x.value()} cm x {self.spn_y.value()} cm\nStep Size   : {self.spn_adim_x.value()} mm x {self.spn_adim_y.value()} mm\nResult Info : {ozet_mesaj}\nOutput File : {cikti_yolu}", ek_dosya=cikti_yolu, kaynak=("birlestirme", "tarama") if getattr(self, "_son_birlestirme_otomatik", False) else "birlestirme")
            # Yapay zeka analizi OTOMATİK BAŞLATILMAZ (API kredisi kendiliğinden harcanmasın).
            # Birleşik görsel yapay zeka sekmesine yüklendi; analiz elle başlatılır.
            if self.oto_aktif("birlestirme"):
                tr = self.dil == "TR"
                self.oto_bitir(True, ek_not=("Not: Yapay zeka analizi otomatik başlatılmaz (API kredisi harcanmasın diye). Birleşik görsel Yapay Zeka sekmesine yüklendi, analizi elle başlatabilirsiniz." if tr else "Note: AI analysis is not started automatically (to save API credit). The stitched image is loaded in the AI tab; start the analysis manually."))
        else:
            self.opencv_log_ekle(f">>> [FAILED] {ozet_mesaj}")
            self.rapor_maili_gonder(basarili_mi=False, baslik_ozeti="Image Stitching Failed", detay_metni=f"OpenCV stitching failed.\nError Detail: {ozet_mesaj}", kaynak=("birlestirme", "tarama") if getattr(self, "_son_birlestirme_otomatik", False) else "birlestirme")

    def _dosya_ac(self, dosya_yolu):
        if not dosya_yolu: self.bildirim(self.t("toast_no_result"), "hata"); return
        if not os.path.exists(dosya_yolu): self.bildirim(self.t("toast_file_missing").format(f=dosya_yolu), "hata"); return
        try: os.startfile(dosya_yolu) if os.name == 'nt' else subprocess.Popen(["xdg-open", dosya_yolu])
        except Exception as e: self.bildirim(f"{dosya_yolu}\n{e}", "hata")
    def sonuc_dosyasini_ac(self): self._dosya_ac(self.son_birlesik_dosya)
    def ai_gorsel_sec_diyalogu(self):
        dosya, _ = QFileDialog.getOpenFileName(self, self.t("btn_sel_img"), STITCHED_DIR if os.path.isdir(STITCHED_DIR) else RESULTS_DIR, "Images (*.png *.jpg *.jpeg *.bmp)")
        if dosya: self.txt_ai_gorsel_yol.setText(dosya)

    def ai_adim_guncelle(self, yeni_adim): self.ai_son_adim_metni = yeni_adim; self.ai_durum_etiketini_yenile(); self.txt_ai_rapor.append(f"• {yeni_adim}")
    def ai_sure_guncelle(self): self.ai_gecen_saniye += 1; self.ai_durum_etiketini_yenile()
    def ai_durum_etiketini_yenile(self):
        spin_ikonlar = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]; self.lbl_ai_canli_durum.setText(f"{spin_ikonlar[self.ai_gecen_saniye % len(spin_ikonlar)]} ({self.ai_gecen_saniye}{' sn' if self.dil == 'TR' else 's'})  {self.ai_son_adim_metni}")

    def ai_analiz_baslat(self):
        gorsel_yol = self.txt_ai_gorsel_yol.text().strip()
        if not gorsel_yol or not os.path.exists(gorsel_yol): self.bildirim(self.t("msg_invalid_img"), "hata"); return False
        provider = self.cmb_ai_provider.currentData()
        api_key = {"openai": self.txt_openai_key, "anthropic": self.txt_anthropic_key, "groq": self.txt_groq_key, "openrouter": self.txt_openrouter_key, "gemini": self.txt_gemini_key}[provider].text().strip()
        if not api_key: self.bildirim(self.t("msg_key_missing").format(key=f"{provider.upper()}_API_KEY", file=API_KEYS_DOSYA_YOLU), "hata", baslik=self.t("dlg_key_missing"), sure_ms=8000); return False
        if self.ai_thread and self.ai_thread.isRunning(): self.bildirim(self.t("toast_ai_running"), "hata"); return False

        model_adi = self.cmb_ai_model.currentData() or self.cmb_ai_model.currentText().strip()
        if not model_adi: model_adi = "gpt-6-sol"
        self.ai_gecen_saniye = 0; self.ai_son_adim_metni = f"'{model_adi}' bağlantısı başlatılıyor..." if self.dil == "TR" else f"Connecting to '{model_adi}'..."
        self.pbar_ai.setRange(0, 0); self.lbl_ai_canli_durum.setStyleSheet("background-color: #1a237e; color: #80deea; font-weight: bold; padding: 6px; border-radius: 4px; border: 1px solid #3949ab; font-size: 12px;"); self.ai_durum_etiketini_yenile(); self.ai_timer.start()
        self.btn_ai_baslat.setEnabled(False); self.btn_ai_iptal.setEnabled(True); self.btn_ai_tam_ac.setEnabled(False); self.btn_ai_klasor_ac.setEnabled(False); self.lbl_board_sonuc.setText("⏳ İnceleniyor..." if self.dil == "TR" else "⏳ Inspecting..."); self.txt_ai_rapor.clear()

        self.ai_thread = AIAnalizThread(gorsel_yol, provider, api_key, model_adi=model_adi, dil=self.dil, max_cozunurluk=self.chk_ai_max_res.isChecked())
        self.ai_thread.log_sinyali.connect(self.log_ekle); self.ai_thread.adim_sinyali.connect(self.ai_adim_guncelle); self.ai_thread.analiz_bitti.connect(self.ai_analiz_tamamlandi); self.ai_thread.start()
        return True

    def ai_analiz_iptal_et(self):
        self.ai_timer.stop(); self.pbar_ai.setRange(0, 100); self.pbar_ai.setValue(0); self.btn_ai_iptal.setEnabled(False); self.btn_ai_baslat.setEnabled(True)
        if self.ai_thread is not None:
            try: self.ai_thread.analiz_bitti.disconnect(); self.ai_thread.adim_sinyali.disconnect()
            except: pass
            self.ai_thread.iptal_et(); self.ai_thread = None
        self.lbl_ai_canli_durum.setStyleSheet("background-color: #b71c1c; color: #ffcdd2; font-weight: bold; padding: 6px; border-radius: 4px; border: 1px solid #c62828; font-size: 12px;"); self.lbl_ai_canli_durum.setText(f"⛔ Kullanıcı tarafından iptal edildi ({self.ai_gecen_saniye} sn)" if self.dil == "TR" else f"⛔ Cancelled by user ({self.ai_gecen_saniye}s)")
        self.lbl_board_sonuc.setText(self.t("board_unknown")); self.log_ekle("[Expert Opinion] Analysis immediately cancelled by user.")
        self.oto_iptal("AI analysis cancelled by user")

    def ai_analiz_tamamlandi(self, cikti_img_yol, cikti_txt_yol, qt_img, kart_ozeti, hatalar):
        self.ai_timer.stop(); self.pbar_ai.setRange(0, 100); self.btn_ai_baslat.setEnabled(True); self.btn_ai_iptal.setEnabled(False); self.lbl_board_sonuc.setText(kart_ozeti)
        if cikti_img_yol and not qt_img.isNull():
            self.pbar_ai.setValue(100); self.lbl_ai_canli_durum.setStyleSheet("background-color: #1b5e20; color: #a5d6a7; font-weight: bold; padding: 6px; border-radius: 4px; border: 1px solid #2e7d32; font-size: 12px;"); self.lbl_ai_canli_durum.setText(f"✅ Tamamlandı ({self.ai_gecen_saniye} sn)" if self.dil == "TR" else f"✅ Completed ({self.ai_gecen_saniye}s)")
            self.son_ai_analiz_dosya = cikti_img_yol; self.son_ai_txt_dosya = cikti_txt_yol; self.son_ai_qimage = qt_img; self.btn_ai_tam_ac.setEnabled(True); self.btn_ai_klasor_ac.setEnabled(True); self._pixmap_ekrana_sigdir(qt_img, self.ai_ekran)
        else:
            self.pbar_ai.setValue(0); self.lbl_ai_canli_durum.setStyleSheet("background-color: #b71c1c; color: #ffcdd2; font-weight: bold; padding: 6px; border-radius: 4px; border: 1px solid #c62828; font-size: 12px;")
            self.lbl_ai_canli_durum.setText(f"⛔ Durduruldu / Hata ({self.ai_gecen_saniye} sn)" if self.dil == "TR" else f"⛔ Stopped / Error ({self.ai_gecen_saniye}s)")

        sonuc_klasor = os.path.dirname(cikti_txt_yol) if cikti_txt_yol else ""
        if not hatalar:
            if not any(k in kart_ozeti.lower() for k in ["iptal", "cancelled", "hata", "error"]): self.txt_ai_rapor.setPlainText(f"Görselde belirgin bir fiziksel arıza tespit edilmedi.\n\nSonuç Klasörü: {sonuc_klasor}" if self.dil == "TR" else f"No obvious physical defects detected.\n\nResult Folder: {sonuc_klasor}")
        else:
            satirlar = [f"#{idx} [{HATA_KATEGORILERI.get(h.get('category', 'FOREIGN_OBJECT'))[self.dil]}]\n   -> {h.get('description', '')}\n" for idx, h in enumerate(hatalar, start=1)]
            if sonuc_klasor: satirlar.append(f"\n[{'Sonuç Klasörü' if self.dil == 'TR' else 'Result Folder'}]: {sonuc_klasor}")
            self.txt_ai_rapor.setPlainText("\n".join(satirlar))

        ai_basarili = bool(cikti_img_yol) and not qt_img.isNull()
        if ai_basarili or not any(k in kart_ozeti.lower() for k in ["iptal", "cancelled"]):
            tr = self.dil == "TR"
            detay = f"{kart_ozeti}\n{'Tespit edilen arıza' if tr else 'Defects found'}: {len(hatalar)}\n\n{self.txt_ai_rapor.toPlainText()}"
            self.rapor_maili_gonder(basarili_mi=ai_basarili, baslik_ozeti=("Yapay Zeka Analizi Tamamlandı" if tr else "AI Analysis Completed") if ai_basarili else ("Yapay Zeka Analizi Başarısız" if tr else "AI Analysis Failed"),
                                    detay_metni=detay, ek_dosya=[cikti_img_yol, cikti_txt_yol] if ai_basarili else None, kaynak="ai")
        if self.oto_aktif("ai"): self.oto_iptal("AI analysis cancelled")   # iptal edilen analiz mail üretmez; zincir burada biter

    def ai_sonuc_dosyasini_ac(self): self._dosya_ac(self.son_ai_analiz_dosya)
    def ai_sonuc_klasorunu_ac(self): self._dosya_ac(os.path.dirname(self.son_ai_analiz_dosya) if self.son_ai_analiz_dosya else "")

    def baglanti_koptu_islemi(self, mesaj):
        self.ping_timer.stop(); self.log_ekle(f"[CONNECTION LOST] {mesaj}")
        try:
            self.arduino_thread.dinliyor = False
            if self.arduino_thread.ser and self.arduino_thread.ser.is_open: self.arduino_thread.ser.close()
        except Exception: pass
        if self.tarama_aktif: self.rapor_maili_gonder(basarili_mi=False, baslik_ozeti="Hardware Connection Lost", detay_metni=f"Unexpected disconnection occurred during scanning:\n{mesaj}", kaynak="tarama")
        self.tarama_aktif = False; self.arayuzu_kilitle(False); self.arduino_ui_guncelle(False)

    def closeEvent(self, event):
        self.log_ekle("[System] Application closed."); self.ping_timer.stop(); self.ai_timer.stop()
        try: self.mail_panellerini_kaydet()
        except Exception: pass
        if self.ai_thread and self.ai_thread.isRunning(): self.ai_thread.iptal_et()
        if self.arduino_thread.dinliyor: self.arduino_thread.baglantiyi_kes()
        if self.kamera_thread: self.kamera_thread.durdur()
        event.accept()
