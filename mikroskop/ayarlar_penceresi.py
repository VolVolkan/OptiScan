"""Yapılandırma penceresi (API, mail, görünüm, kısayollar)."""
from PyQt6.QtGui import QFont, QKeySequence
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QComboBox, QSpinBox, QFormLayout,
    QTabWidget, QLineEdit, QDialog, QDialogButtonBox, QFontComboBox, QKeySequenceEdit
)
from .yollar import CONFIG_DOSYA_YOLU
from .stiller import DARK_STYLE, LIGHT_STYLE
from .guvenlik import dosya_korumasi_ayarla


class ConfigDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self.setWindowTitle(parent.t("cfg_title"))
        self.setMinimumSize(500, 480)

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        api_w = QWidget(); api_l = QFormLayout(api_w)
        self.txt_oai = QLineEdit(parent.txt_openai_key.text()); self.txt_oai.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_ant = QLineEdit(parent.txt_anthropic_key.text()); self.txt_ant.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_groq = QLineEdit(parent.txt_groq_key.text()); self.txt_groq.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_or = QLineEdit(parent.txt_openrouter_key.text()); self.txt_or.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_gem = QLineEdit(parent.txt_gemini_key.text()); self.txt_gem.setEchoMode(QLineEdit.EchoMode.Password)
        api_l.addRow(parent.t("lbl_oai_key"), self.txt_oai); api_l.addRow(parent.t("lbl_ant_key"), self.txt_ant); api_l.addRow(parent.t("lbl_groq_key"), self.txt_groq); api_l.addRow(parent.t("lbl_or_key"), self.txt_or); api_l.addRow(parent.t("lbl_gem_key"), self.txt_gem)
        self.tabs.addTab(api_w, parent.t("cfg_api_tab"))

        mail_w = QWidget(); mail_l = QFormLayout(mail_w)
        self.txt_mail = QLineEdit(parent.txt_smtp_gonderici.text()); self.txt_pass = QLineEdit(parent.txt_smtp_sifre.text()); self.txt_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_server = QLineEdit(parent.txt_smtp_sunucu.text()); self.spn_port = QSpinBox(); self.spn_port.setRange(1, 65535); self.spn_port.setValue(parent.spn_smtp_port.value())
        mail_l.addRow(parent.t("lbl_sender"), self.txt_mail); mail_l.addRow(parent.t("lbl_pass"), self.txt_pass); mail_l.addRow(parent.t("lbl_server"), self.txt_server); mail_l.addRow(parent.t("lbl_port"), self.spn_port)
        self.tabs.addTab(mail_w, parent.t("cfg_mail_tab"))

        appr_w = QWidget(); appr_l = QFormLayout(appr_w)
        self.cmb_theme = QComboBox(); self.cmb_theme.addItem(parent.t("cfg_theme_dark"), "dark"); self.cmb_theme.addItem(parent.t("cfg_theme_light"), "light")
        mevcut_tema = parent.config_verisi.get("theme", "dark"); self.cmb_theme.setCurrentIndex(0 if mevcut_tema == "dark" else 1)
        self.cmb_font = QFontComboBox(); self.cmb_font.setCurrentFont(QFont(parent.config_verisi.get("font_family", "Segoe UI")))
        self.spn_font_size = QSpinBox(); self.spn_font_size.setRange(8, 20); self.spn_font_size.setValue(parent.config_verisi.get("font_size", 10))
        appr_l.addRow(parent.t("cfg_theme_lbl"), self.cmb_theme); appr_l.addRow(parent.t("cfg_font_lbl"), self.cmb_font); appr_l.addRow(parent.t("cfg_font_size_lbl"), self.spn_font_size)
        self.tabs.addTab(appr_w, parent.t("cfg_appearance_tab"))

        short_w = QWidget(); short_l = QFormLayout(short_w)
        sh_cfg = parent.config_verisi.get("shortcuts", {})
        self.ks_start = QKeySequenceEdit(QKeySequence(sh_cfg.get("start", "F5"))); self.ks_stop = QKeySequenceEdit(QKeySequence(sh_cfg.get("stop", "Esc"))); self.ks_stitch = QKeySequenceEdit(QKeySequence(sh_cfg.get("stitch", "F6"))); self.ks_ai = QKeySequenceEdit(QKeySequence(sh_cfg.get("ai", "F7")))
        self.ks_jog_x_pos = QKeySequenceEdit(QKeySequence(sh_cfg.get("jog_x_pos", "Ctrl+Shift+Alt+Right"))); self.ks_jog_x_neg = QKeySequenceEdit(QKeySequence(sh_cfg.get("jog_x_neg", "Ctrl+Shift+Alt+Left"))); self.ks_jog_y_pos = QKeySequenceEdit(QKeySequence(sh_cfg.get("jog_y_pos", "Ctrl+Shift+Alt+Up"))); self.ks_jog_y_neg = QKeySequenceEdit(QKeySequence(sh_cfg.get("jog_y_neg", "Ctrl+Shift+Alt+Down")))
        short_l.addRow(parent.t("cfg_sh_start"), self.ks_start); short_l.addRow(parent.t("cfg_sh_stop"), self.ks_stop); short_l.addRow(parent.t("cfg_sh_stitch"), self.ks_stitch); short_l.addRow(parent.t("cfg_sh_ai"), self.ks_ai)
        lbl_sep = QLabel(parent.t("cfg_lbl_adv_jog")); lbl_sep.setStyleSheet("color: #ffb74d; font-weight: bold; margin-top: 10px; margin-bottom: 5px;")
        short_l.addRow(lbl_sep)
        short_l.addRow(parent.t("cfg_sh_jog_x_pos"), self.ks_jog_x_pos); short_l.addRow(parent.t("cfg_sh_jog_x_neg"), self.ks_jog_x_neg); short_l.addRow(parent.t("cfg_sh_jog_y_pos"), self.ks_jog_y_pos); short_l.addRow(parent.t("cfg_sh_jog_y_neg"), self.ks_jog_y_neg)
        self.tabs.addTab(short_w, parent.t("cfg_shortcuts_tab"))

        btn_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btn_box.button(QDialogButtonBox.StandardButton.Save).setText(parent.t("cfg_save")); btn_box.button(QDialogButtonBox.StandardButton.Cancel).setText(parent.t("cfg_cancel"))
        btn_box.accepted.connect(self.save_and_close); btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)
        self.setStyleSheet(LIGHT_STYLE if mevcut_tema == "light" else DARK_STYLE)

    def save_and_close(self):
        self.parent.txt_openai_key.setText(self.txt_oai.text()); self.parent.txt_anthropic_key.setText(self.txt_ant.text()); self.parent.txt_groq_key.setText(self.txt_groq.text()); self.parent.txt_openrouter_key.setText(self.txt_or.text()); self.parent.txt_gemini_key.setText(self.txt_gem.text())
        self.parent.apileri_dosyaya_kaydet(sessiz=True)
        self.parent.txt_smtp_gonderici.setText(self.txt_mail.text()); self.parent.txt_smtp_sifre.setText(self.txt_pass.text()); self.parent.txt_smtp_sunucu.setText(self.txt_server.text()); self.parent.spn_smtp_port.setValue(self.spn_port.value())
        self.parent.config_verisi["theme"] = self.cmb_theme.currentData(); self.parent.config_verisi["font_family"] = self.cmb_font.currentFont().family(); self.parent.config_verisi["font_size"] = self.spn_font_size.value()
        self.parent.config_verisi["smtp_sender"] = self.txt_mail.text(); self.parent.config_verisi["smtp_pass"] = self.txt_pass.text(); self.parent.config_verisi["smtp_server"] = self.txt_server.text(); self.parent.config_verisi["smtp_port"] = self.spn_port.value()
        self.parent.config_verisi["shortcuts"] = {"start": self.ks_start.keySequence().toString(), "stop": self.ks_stop.keySequence().toString(), "stitch": self.ks_stitch.keySequence().toString(), "ai": self.ks_ai.keySequence().toString(), "jog_x_pos": self.ks_jog_x_pos.keySequence().toString(), "jog_x_neg": self.ks_jog_x_neg.keySequence().toString(), "jog_y_pos": self.ks_jog_y_pos.keySequence().toString(), "jog_y_neg": self.ks_jog_y_neg.keySequence().toString()}

        dosya_korumasi_ayarla(CONFIG_DOSYA_YOLU, False); self.parent.ayarlari_kaydet(); dosya_korumasi_ayarla(CONFIG_DOSYA_YOLU, True)
        self.parent.tema_ve_font_uygula(); self.parent.kisayollari_ayarla(); self.parent.mail_durumlarini_guncelle()
        self.accept()
