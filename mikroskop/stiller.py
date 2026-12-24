"""Koyu / açık tema stil sayfaları."""
import os
import tempfile


DARK_STYLE = """
QMainWindow, QDialog, QWidget { background-color: #121212; color: #e0e0e0; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QFontComboBox, QKeySequenceEdit { background-color: #1e1e1e; color: #ffffff; border: 1px solid #444; padding: 3px; }
QPushButton { background-color: #2c2c2c; color: #ffffff; border: 1px solid #555; padding: 4px 10px; border-radius: 4px; }
QPushButton:hover { background-color: #3c3c3c; }
QPushButton:disabled { background-color: #111; color: #555; border: 1px solid #333; }
QGroupBox { border: 1px solid #444; margin-top: 14px; border-radius: 4px; font-weight: bold; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; color: #ffb74d; }
QTabWidget::pane { border: 1px solid #444; border-radius: 2px; }
QTabBar::tab { background: #1e1e1e; color: #bbb; padding: 6px 12px; border: 1px solid #444; margin-right: 2px; }
QTabBar::tab:selected { background: #2c2c2c; color: #fff; border-bottom-color: #2c2c2c; }
QLabel { background-color: transparent; border: none; }
QCheckBox { background-color: transparent; border: none; spacing: 8px; }
QCheckBox::indicator { width: 18px; height: 18px; border: 2px solid #9e9e9e; border-radius: 4px; background-color: #2b2b2b; }
QCheckBox::indicator:hover { border-color: #ffb74d; }
QCheckBox::indicator:checked { background-color: #ffb74d; border-color: #ffb74d; image: url(@CHECK_DARK@); }
QCheckBox::indicator:disabled { border-color: #444; background-color: #1a1a1a; }
QCheckBox:disabled { color: #666; }
QGroupBox#MailPanel { border: 1px solid #5c6bc0; }
QScrollArea, QScrollArea > QWidget > QWidget { background-color: transparent; border: none; }
QTextEdit#TerminalText { background-color: #16181c; color: #00e676; font-family: Consolas, monospace; padding: 4px; border: 1px solid #333; }
QLabel#ScreenLabel { background-color: #1a1a1a; color: #888; border: 1px solid #444; }
"""

LIGHT_STYLE = """
QMainWindow, QDialog, QWidget { background-color: #f5f5f5; color: #111111; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QFontComboBox, QKeySequenceEdit { background-color: #ffffff; color: #000000; border: 1px solid #aaa; padding: 3px; }
QPushButton { background-color: #e0e0e0; color: #000000; border: 1px solid #bbb; padding: 4px 10px; border-radius: 4px; }
QPushButton:hover { background-color: #d0d0d0; }
QPushButton:disabled { background-color: #eee; color: #999; border: 1px solid #ddd; }
QGroupBox { border: 1px solid #aaa; margin-top: 14px; border-radius: 4px; font-weight: bold; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; color: #d84315; }
QTabWidget::pane { border: 1px solid #aaa; border-radius: 2px; }
QTabBar::tab { background: #e0e0e0; color: #333; padding: 6px 12px; border: 1px solid #aaa; margin-right: 2px; }
QTabBar::tab:selected { background: #f5f5f5; color: #000; border-bottom-color: #f5f5f5; }
QLabel { background-color: transparent; border: none; }
QCheckBox { background-color: transparent; border: none; spacing: 8px; }
QCheckBox::indicator { width: 18px; height: 18px; border: 2px solid #555; border-radius: 4px; background-color: #ffffff; }
QCheckBox::indicator:hover { border-color: #d84315; }
QCheckBox::indicator:checked { background-color: #d84315; border-color: #d84315; image: url(@CHECK_LIGHT@); }
QCheckBox::indicator:disabled { border-color: #ccc; background-color: #eee; }
QCheckBox:disabled { color: #999; }
QGroupBox#MailPanel { border: 1px solid #5c6bc0; }
QScrollArea, QScrollArea > QWidget > QWidget { background-color: transparent; border: none; }
QTextEdit#TerminalText { background-color: #faf5fa; color: #d500f9; font-weight: bold; font-family: Consolas, monospace; padding: 4px; border: 1px solid #e040fb; }
QLabel#ScreenLabel { background-color: #faf5fa; color: #aa00ff; border: 2px dashed #e040fb; font-weight: bold; }
"""

def _tik_ikonu_yaz(dosya_adi, renk):
    """Onay kutusu için tik işareti SVG'si üretir (Qt stylesheet sadece dosya yolu kabul eder)."""
    yol = os.path.join(tempfile.gettempdir(), dosya_adi)
    try:
        with open(yol, "w", encoding="utf-8") as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18"><path d="M3.5 9.5 L7.5 13.5 L14.5 4.5" fill="none" stroke="{renk}" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    except Exception: pass
    return yol.replace("\\", "/")

DARK_STYLE = DARK_STYLE.replace("@CHECK_DARK@", _tik_ikonu_yaz("mikroskop_tik_koyu.svg", "#121212"))
LIGHT_STYLE = LIGHT_STYLE.replace("@CHECK_LIGHT@", _tik_ikonu_yaz("mikroskop_tik_acik.svg", "#ffffff"))
