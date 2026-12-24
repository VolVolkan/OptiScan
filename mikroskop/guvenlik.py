"""Makineye özel AES-256 şifreleme ve dosya koruma."""
import os
import sys
import base64
import stat
import subprocess
import hashlib
import uuid


try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    print("CRITICAL ERROR: 'cryptography' kütüphanesi eksik! Terminale 'pip install cryptography' yazıp kurun.")
    sys.exit(1)


# =============================================================================
# DONANIMA ÖZEL (MACHINE-BOUND) AES-256 ŞİFRELEME ALGORİTMASI
# =============================================================================
def get_hardware_id():
    hw_id = str(uuid.getnode())
    try:
        if os.name == 'nt':
            machine_guid = subprocess.check_output('wmic csproduct get uuid').decode().split('\n')[1].strip()
            if machine_guid:
                hw_id += machine_guid
        else:
            if os.path.exists('/etc/machine-id'):
                with open('/etc/machine-id', 'r') as f:
                    hw_id += f.read().strip()
    except Exception:
        pass
    return hw_id

def get_secret_key():
    raw_id = get_hardware_id()
    salted_id = raw_id + "V0lk4n_Tunc3r_AOI_Syst3m_2026"
    return hashlib.sha256(salted_id.encode('utf-8')).digest()

SECRET_KEY = get_secret_key()

def encrypt_data(text):
    aesgcm = AESGCM(SECRET_KEY)
    nonce = os.urandom(12)
    b_text = text.encode('utf-8')
    sifreli_veri = aesgcm.encrypt(nonce, b_text, None)
    return base64.b64encode(nonce + sifreli_veri).decode('utf-8')

def decrypt_data(b64_text):
    try:
        data = base64.b64decode(b64_text.encode('utf-8'))
        nonce = data[:12]
        sifreli_veri = data[12:]
        aesgcm = AESGCM(SECRET_KEY)
        cozulmus_veri = aesgcm.decrypt(nonce, sifreli_veri, None)
        return cozulmus_veri.decode('utf-8')
    except Exception:
        return b64_text

def dosya_korumasi_ayarla(dosya_yolu, salt_okunur=True):
    if not os.path.exists(dosya_yolu):
        return
    try:
        if salt_okunur:
            os.chmod(dosya_yolu, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
        else:
            os.chmod(dosya_yolu, stat.S_IWRITE | stat.S_IREAD | stat.S_IWGRP | stat.S_IRGRP)
    except Exception:
        pass
