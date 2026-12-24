"""Klasör yapısı ve dosya yolları (PyInstaller / AppImage uyumlu)."""
import os
import sys
from .guvenlik import dosya_korumasi_ayarla, encrypt_data


# =============================================================================
# PYINSTALLER / APPIMAGE UYUMLU MERKEZİ KLASÖR YAPISI
# =============================================================================
def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)

def _yazilabilir_mi(klasor):
    try:
        os.makedirs(klasor, exist_ok=True)
        deneme = os.path.join(klasor, ".yazma_testi")
        with open(deneme, "w") as f: f.write("ok")
        os.remove(deneme); return True
    except OSError:
        return False

def _paketli_ana_dizin():
    """Derlenmiş sürümde (AppImage / exe / deb) verinin yazılacağı klasör."""
    if os.environ.get("APPIMAGE"):
        # AppImage'ın içi salt okunur: veriyi .AppImage dosyasının yanına yaz
        aday = os.path.dirname(os.path.abspath(os.environ["APPIMAGE"]))
    else:
        aday = os.path.dirname(sys.executable)
    if _yazilabilir_mi(aday): return aday
    # /opt gibi yazılamayan kurulum yerleri (deb): kullanıcının ev klasörü
    if os.name == "nt": kok = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
    else: kok = os.path.expanduser("~")
    yedek = os.path.join(kok, "OptiScan")
    eski = os.path.join(kok, "APIS")  # programın eski adı (APIS) döneminden kalan klasör
    if not os.path.exists(yedek) and os.path.isdir(os.path.join(eski, "APISdocs")):
        try: os.rename(eski, yedek)
        except OSError: pass
    os.makedirs(yedek, exist_ok=True); return yedek

if getattr(sys, 'frozen', False):
    ANA_DIZIN = _paketli_ana_dizin()
else:
    # Bu dosya mikroskop/ paketinin içinde: proje kökü bir üst klasör
    ANA_DIZIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

OPTISCANDOCS_DIR = os.path.join(ANA_DIZIN, "OptiScanDocs")

# Programın eski adı APIS iken veriler "APISdocs" klasöründeydi: ilk açılışta yeni ada taşı
_ESKI_DOCS_DIR = os.path.join(ANA_DIZIN, "APISdocs")
if not os.path.exists(OPTISCANDOCS_DIR) and os.path.isdir(_ESKI_DOCS_DIR):
    try: os.rename(_ESKI_DOCS_DIR, OPTISCANDOCS_DIR)
    except OSError: pass
SYSTEM_DIR = os.path.join(OPTISCANDOCS_DIR, "System")
LOGS_DIR = os.path.join(SYSTEM_DIR, "logs")
RESULTS_DIR = os.path.join(OPTISCANDOCS_DIR, "Results")

CAPTURES_DIR = os.path.join(RESULTS_DIR, "Microscope_Captures")
STITCHED_DIR = os.path.join(RESULTS_DIR, "OpenCV_Stitched")
EXPERT_DIR = os.path.join(RESULTS_DIR, "Expert_Opinion")

API_KEYS_DOSYA_YOLU = os.path.join(SYSTEM_DIR, "api_keys.txt")
CONFIG_DOSYA_YOLU = os.path.join(SYSTEM_DIR, "config.json")
PROFILES_DOSYA_YOLU = os.path.join(SYSTEM_DIR, "profiles.json")

def klasor_yapisini_hazirla():
    for d in (OPTISCANDOCS_DIR, SYSTEM_DIR, LOGS_DIR, RESULTS_DIR, CAPTURES_DIR, STITCHED_DIR, EXPERT_DIR):
        os.makedirs(d, exist_ok=True)

    if not os.path.exists(API_KEYS_DOSYA_YOLU):
        try:
            with open(API_KEYS_DOSYA_YOLU, "w", encoding="utf-8") as f:
                f.write(encrypt_data("# OptiScanDocs/System/api_keys.txt\nOPENAI_API_KEY=\nANTHROPIC_API_KEY=\nGROQ_API_KEY=\nOPENROUTER_API_KEY=\nGEMINI_API_KEY=\n"))
            dosya_korumasi_ayarla(API_KEYS_DOSYA_YOLU, True)
        except Exception:
            pass
    else:
        dosya_korumasi_ayarla(API_KEYS_DOSYA_YOLU, True)

    if not os.path.exists(PROFILES_DOSYA_YOLU):
        try:
            with open(PROFILES_DOSYA_YOLU, "w", encoding="utf-8") as f:
                f.write(encrypt_data("{}"))
            dosya_korumasi_ayarla(PROFILES_DOSYA_YOLU, True)
        except Exception:
            pass
    else:
        dosya_korumasi_ayarla(PROFILES_DOSYA_YOLU, True)

    if os.path.exists(CONFIG_DOSYA_YOLU):
        dosya_korumasi_ayarla(CONFIG_DOSYA_YOLU, True)
