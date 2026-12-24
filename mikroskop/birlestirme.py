"""OpenCV görüntü birleştirme motoru.

Mikroskop tablası yalnızca X/Y yönünde öteler (dönme/ölçek yok). Bu yüzden klasik ve sağlam bir boru hattı kullanılır:
  0. Adım kalibrasyonu: kamera tablaya göre döndürülmüş takılı olabilir; X ve Y motor adımlarının görüntüdeki gerçek
     (dx, dy) vektörleri örnek çiftlerden ölçülür ve beklenen konumlar bunlarla kurulur. Sonda mozaik tabla eksenine
     döndürülüp boşluksuz en büyük dikdörtgene kırpılır.
  1. Işık (vinyet) düzeltme: tüm karelerin piksel bazında medyanından aydınlatma alanı kestirilir (retrospektif flat-field).
  2. Komşu kare çiftlerinde kayma ölçümü, yalnızca beklenen örtüşme bölgesinde ve mekanik tolerans penceresi içinde:
       a) Şablon eşleştirme (matchTemplate, TM_CCOEFF_NORMED, alt-piksel parabol tepe),
       b) Özellik eşleştirme (SIFT / AKAZE / ORB + Lowe oranı + öteleme modelli RANSAC),
       c) Faz korelasyonu (örtüşme şeritleri üzerinde, Hanning pencereli).
     Her aday, örtüşme bölgesindeki normalize çapraz korelasyon (NCC) ile doğrulanır; en iyisi seçilir.
  3. Küresel konum çözümü: bütün çift ölçümleri ağırlıklı en küçük kareler ile birlikte çözülür (hata zincirleme birikmez);
     tutarsız ölçümler bir turdan sonra ayıklanıp yeniden çözülür.
  4. Pozlama (kazanç) dengeleme: örtüşme parlaklıklarından kare başına kazanç, en küçük kareler ile.
  5. Mesafe dönüşümü tabanlı yumuşak geçiş (feather) ile harmanlama.

Ek modlar:
  - akilli_19kasim : 19 Kasım sürümündeki yöntem (cv2.Stitcher SCANS, başarısızsa kırpmalı düz ızgara).
  - akilli_ecc     : 2. adımdaki ölçümler ECC (findTransformECC, öteleme) ile alt-piksel düzeyde inceltilir.
  - akilli_multiband: 5. adımda feather yerine çok bantlı (Laplace piramidi) harmanlama, dikiş örtüşme ortasında.
  - maks_kalite    : ECC + çok bantlı harmanlama birlikte.
  - serbest        : Izgara/motor adımı kullanılmaz; konumlar tüm kare çiftlerinin eşleşmesinden çözülür.
  - optiscan_optimal   : Bu düzenek için önerilen. maks_kalite + eğik kamera düzeltmeleri: tüm karelere ortak perspektif
                     (keystone) düzeltmesi ve netlik öncelikli harmanlama (örtüşmede o bölgeyi en net gören kare seçilir).
"""
import os
import re
import time
import traceback
import cv2
import numpy as np
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage
from .yollar import STITCHED_DIR

NCC_ESIK = 0.45        # Bir ölçümün kabulü için örtüşmedeki en düşük korelasyon
NCC_HIZLI_KABUL = 0.80 # Şablon eşleştirme bu kadar iyiyse özellik eşleştirmeye gerek yok
ZAYIF_AGIRLIK = 0.02   # Ölçülemeyen çiftte mekanik ızgara adımının ağırlığı


# =============================================================================
# YARDIMCI FONKSİYONLAR (saf OpenCV / NumPy, arayüzden bağımsız)
# =============================================================================
def _ortusme_ncc(ga, gb, dx, dy):
    """B karesi A'ya göre (dx, dy) konumundaysa örtüşen bölgedeki normalize çapraz korelasyon (-1..1)."""
    dx, dy = int(round(dx)), int(round(dy))
    ha, wa = ga.shape[:2]
    hb, wb = gb.shape[:2]
    x0, x1 = max(0, dx), min(wa, dx + wb)
    y0, y1 = max(0, dy), min(ha, dy + hb)
    if x1 - x0 < 16 or y1 - y0 < 16:
        return -1.0
    a = ga[y0:y1, x0:x1].astype(np.float32)
    b = gb[y0 - dy:y1 - dy, x0 - dx:x1 - dx].astype(np.float32)
    a -= a.mean()
    b -= b.mean()
    payda = float(np.sqrt(float((a * a).sum()) * float((b * b).sum())))
    if payda < 1e-6:
        return -1.0
    return float((a * b).sum()) / payda


def _parabol_tepe(sol, orta, sag):
    """Üç komşu korelasyon değerinden alt-piksel tepe ofseti (-0.5..0.5)."""
    payda = sol - 2.0 * orta + sag
    if abs(payda) < 1e-9:
        return 0.0
    return float(np.clip(0.5 * (sol - sag) / payda, -0.5, 0.5))


def _sablon_eslestir(ga, gb, edx, edy, tx, ty):
    """B'nin, tolerans ne olursa olsun A içinde kalan parçasını şablon alıp A'nın arama penceresinde arar.
    Dönüş: (dx, dy, skor) veya None."""
    ha, wa = ga.shape[:2]
    hb, wb = gb.shape[:2]
    u0 = int(np.ceil(max(0.0, -(edx - tx))))
    u1 = int(np.floor(min(float(wb), wa - (edx + tx))))
    v0 = int(np.ceil(max(0.0, -(edy - ty))))
    v1 = int(np.floor(min(float(hb), ha - (edy + ty))))
    if u1 - u0 < 16 or v1 - v0 < 16:
        return None
    sablon = gb[v0:v1, u0:u1]
    if float(sablon.std()) < 2.0:  # dokusuz bölge: korelasyon anlamsız
        return None
    sx0 = int(max(0, np.floor(u0 + edx - tx)))
    sx1 = int(min(wa, np.ceil(u1 + edx + tx)))
    sy0 = int(max(0, np.floor(v0 + edy - ty)))
    sy1 = int(min(ha, np.ceil(v1 + edy + ty)))
    arama = ga[sy0:sy1, sx0:sx1]
    if arama.shape[0] < sablon.shape[0] or arama.shape[1] < sablon.shape[1]:
        return None
    sonuc = cv2.matchTemplate(arama, sablon, cv2.TM_CCOEFF_NORMED)
    _, maks, _, (mx, my) = cv2.minMaxLoc(sonuc)
    ox = oy = 0.0
    if 0 < mx < sonuc.shape[1] - 1:
        ox = _parabol_tepe(float(sonuc[my, mx - 1]), float(sonuc[my, mx]), float(sonuc[my, mx + 1]))
    if 0 < my < sonuc.shape[0] - 1:
        oy = _parabol_tepe(float(sonuc[my - 1, mx]), float(sonuc[my, mx]), float(sonuc[my + 1, mx]))
    return float(sx0 + mx + ox - u0), float(sy0 + my + oy - v0), float(maks)


def _ozellik_eslestir(ga, gb, edx, edy, tx, ty, det, norm_tipi, lowe_orani, min_inlier, ransac_px=3.0):
    """Yalnızca olası örtüşme bölgelerinde özellik çıkarır, eşleşmelerden öteleme modelli RANSAC ile kayma bulur.
    Dönüş: (dx, dy, inlier_sayisi) veya None."""
    ha, wa = ga.shape[:2]
    hb, wb = gb.shape[:2]
    ax0, ax1 = int(max(0, edx - tx)), int(min(wa, wb + edx + tx))
    ay0, ay1 = int(max(0, edy - ty)), int(min(ha, hb + edy + ty))
    bx0, bx1 = int(max(0, -edx - tx)), int(min(wb, wa - edx + tx))
    by0, by1 = int(max(0, -edy - ty)), int(min(hb, ha - edy + ty))
    if min(ax1 - ax0, ay1 - ay0, bx1 - bx0, by1 - by0) < 16:
        return None
    maske_a = np.zeros(ga.shape[:2], np.uint8)
    maske_b = np.zeros(gb.shape[:2], np.uint8)
    maske_a[ay0:ay1, ax0:ax1] = 255
    maske_b[by0:by1, bx0:bx1] = 255

    kp1, des1 = det.detectAndCompute(ga, maske_a)
    kp2, des2 = det.detectAndCompute(gb, maske_b)
    if des1 is None or des2 is None or len(kp1) < 2 or len(kp2) < 2:
        return None

    farklar = []
    for cift in cv2.BFMatcher(norm_tipi).knnMatch(des1, des2, k=2):
        if len(cift) == 2 and cift[0].distance < lowe_orani * cift[1].distance:
            pa = kp1[cift[0].queryIdx].pt
            pb = kp2[cift[0].trainIdx].pt
            fx, fy = pa[0] - pb[0], pa[1] - pb[1]
            if abs(fx - edx) <= tx and abs(fy - edy) <= ty:
                farklar.append((fx, fy))
    if len(farklar) < min_inlier:
        return None

    # RANSAC (öteleme modeli): her farkı model adayı say, ransac_px içindeki destekçileri say, en kalabalığı seç
    F = np.asarray(farklar, np.float32)
    adaylar = F
    if len(F) > 400:
        adaylar = F[np.random.default_rng(0).choice(len(F), 400, replace=False)]
    uzaklik = np.linalg.norm(adaylar[:, None, :] - F[None, :, :], axis=2)
    en_iyi = int(np.argmax((uzaklik <= ransac_px).sum(axis=1)))
    ic = uzaklik[en_iyi] <= ransac_px
    if int(ic.sum()) < min_inlier:
        return None
    dx, dy = F[ic].mean(axis=0)
    return float(dx), float(dy), int(ic.sum())


def _faz_korelasyonu(ga, gb, edx, edy):
    """Beklenen konumdaki örtüşme şeritleri arasında faz korelasyonu. İşaret kuralı sürüme göre karışabildiği için
    iki yön de aday olarak döner; doğru olanı NCC doğrulaması seçer."""
    ha, wa = ga.shape[:2]
    hb, wb = gb.shape[:2]
    dx, dy = int(round(edx)), int(round(edy))
    x0, x1 = max(0, dx), min(wa, dx + wb)
    y0, y1 = max(0, dy), min(ha, dy + hb)
    if x1 - x0 < 32 or y1 - y0 < 32:
        return []
    a = ga[y0:y1, x0:x1].astype(np.float32)
    b = gb[y0 - dy:y1 - dy, x0 - dx:x1 - dx].astype(np.float32)
    pencere = cv2.createHanningWindow((a.shape[1], a.shape[0]), cv2.CV_32F)
    (sx, sy), _ = cv2.phaseCorrelate(a, b, pencere)
    return [(dx + sx, dy + sy), (dx - sx, dy - sy)]


def _ecc_iyilestir(ga, gb, dx, dy, maks_duzeltme=3.0):
    """Bulunan kaymayı örtüşme bölgesinde ECC (Enhanced Correlation Coefficient, öteleme modeli) ile alt-piksel
    hassasiyete taşır. ECC parlaklık/kontrast farkına karşı dayanıklıdır. Dönüş: (dx, dy, ecc_skoru) veya None."""
    idx, idy = int(round(dx)), int(round(dy))
    ha, wa = ga.shape[:2]
    hb, wb = gb.shape[:2]
    x0, x1 = max(0, idx), min(wa, idx + wb)
    y0, y1 = max(0, idy), min(ha, idy + hb)
    if x1 - x0 < 32 or y1 - y0 < 32:
        return None
    a = ga[y0:y1, x0:x1].astype(np.float32)
    b = gb[y0 - idy:y1 - idy, x0 - idx:x1 - idx].astype(np.float32)
    if float(a.std()) < 2.0 or float(b.std()) < 2.0:
        return None
    warp = np.eye(2, 3, dtype=np.float32)
    kriter = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-4)
    try:
        skor, warp = cv2.findTransformECC(a, b, warp, cv2.MOTION_TRANSLATION, kriter, None, 5)
    except cv2.error:
        return None  # yakınsamadı
    tx, ty = float(warp[0, 2]), float(warp[1, 2])
    # a(x, y) ≈ b(x + tx, y + ty)  =>  gerçek kayma = tam sayı kayma - (tx, ty)
    yeni_dx, yeni_dy = idx - tx, idy - ty
    if abs(yeni_dx - dx) > maks_duzeltme or abs(yeni_dy - dy) > maks_duzeltme:
        return None
    return float(yeni_dx), float(yeni_dy), float(skor)


def _isik_alani_kestir(kareler):
    """Retrospektif flat-field: karelerin piksel bazında medyanı, bulanıklaştırılıp normalize edilir.
    Belirgin vinyet yoksa veya kare sayısı azsa None döner."""
    n = len(kareler)
    if n < 6 or any(k.shape != kareler[0].shape for k in kareler):
        return None
    h, w = kareler[0].shape[:2]
    kw = 160
    kh = max(8, int(round(h * kw / float(w))))
    secim = np.unique(np.linspace(0, n - 1, min(n, 80)).astype(int))
    yigin = np.stack([cv2.resize(kareler[i], (kw, kh), interpolation=cv2.INTER_AREA) for i in secim]).astype(np.float32)
    alan = np.median(yigin, axis=0)
    alan = cv2.GaussianBlur(alan, (0, 0), sigmaX=kw / 10.0)
    ortalama = alan.reshape(-1, alan.shape[2]).mean(axis=0)
    alan = np.clip(alan / np.maximum(ortalama, 1e-3), 0.35, 3.0)
    if float(alan.max() / alan.min()) < 1.04:
        return None
    return cv2.resize(alan, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)


def _kuresel_coz(n, kenarlar, nominal, sabit=0):
    """Ağırlıklı en küçük kareler: her kenar (i, j, dx, dy, agirlik) için p_j - p_i ≈ (dx, dy).
    Her kareye çok zayıf bir mutlak ızgara konumu, 'sabit' kareye güçlü bir çapa eklenir (sistem hep çözülebilir)."""
    satir = len(kenarlar) + n + 1
    M = np.zeros((satir, n))
    bx = np.zeros(satir)
    by = np.zeros(satir)
    W = np.zeros(satir)
    for k, (i, j, dx, dy, agirlik) in enumerate(kenarlar):
        M[k, i] = -1.0
        M[k, j] = 1.0
        bx[k], by[k], W[k] = dx, dy, agirlik
    for i in range(n):
        k = len(kenarlar) + i
        M[k, i] = 1.0
        bx[k], by[k] = nominal[i]
        W[k] = 1e-4
    M[-1, sabit] = 1.0
    bx[-1], by[-1] = nominal[sabit]
    W[-1] = 10.0
    sw = np.sqrt(W)
    Mw = M * sw[:, None]
    xs = np.linalg.lstsq(Mw, bx * sw, rcond=None)[0]
    ys = np.linalg.lstsq(Mw, by * sw, rcond=None)[0]
    return xs, ys


def _duzeltme_acisi(u, v):
    """Adım vektörlerini (u: sütun, v: satır) yatay/dikey eksene en az dönüşle oturtan açı (derece, görüntü koordinatında
    yeni_açı = eski_açı + θ). İki vektör tam dik olmayabilir: 90° periyotlu dairesel ortalama alınır."""
    adaylar = [-np.degrees(np.arctan2(w[1], w[0])) for w in (u, v) if w is not None]
    if not adaylar:
        return 0.0
    r = np.radians(4.0 * np.asarray(adaylar))
    return float(np.degrees(np.arctan2(np.sin(r).sum(), np.cos(r).sum())) / 4.0)


def _en_buyuk_ic_dikdortgen(maske):
    """İkili maskede tamamen dolu en büyük eksen hizalı dikdörtgen (histogram + yığın yöntemi). Hız için küçültülmüş
    maskede aranır. Dönüş: (x0, y0, x1, y1) veya None."""
    h, w = maske.shape[:2]
    olcek = min(1.0, 500.0 / max(h, w))
    kucuk = cv2.resize(maske.astype(np.uint8), (max(1, int(w * olcek)), max(1, int(h * olcek))), interpolation=cv2.INTER_AREA)
    kucuk = cv2.erode(kucuk, np.ones((3, 3), np.uint8))  # küçültmenin yumuşattığı kenarlardan pay bırak
    kh, kw = kucuk.shape
    yukseklik = np.zeros(kw, np.int32)
    en_iyi, kutu = 0, None
    for y in range(kh):
        yukseklik = np.where(kucuk[y] > 0, yukseklik + 1, 0)
        yigin = []
        for x in range(kw + 1):
            hx = int(yukseklik[x]) if x < kw else 0
            bas = x
            while yigin and yigin[-1][1] >= hx:
                bas, hy = yigin.pop()
                alan = hy * (x - bas)
                if alan > en_iyi:
                    en_iyi, kutu = alan, (bas, y - hy + 1, x, y + 1)
            yigin.append((bas, hx))
    if kutu is None:
        return None
    x0, y0, x1, y1 = kutu
    return (int(np.ceil(x0 / olcek)), int(np.ceil(y0 / olcek)), min(w, int(x1 / olcek)), min(h, int(y1 / olcek)))


def _perspektif_matrisi(w, h, gx, gy):
    """Kare merkezine göre saf perspektif (keystone) homografisi: x' = (x - c) / (1 + g·(x - c))."""
    T = np.array([[1.0, 0.0, -w / 2.0], [0.0, 1.0, -h / 2.0], [0.0, 0.0, 1.0]])
    P = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [gx, gy, 1.0]])
    return np.linalg.inv(T) @ P @ T


def _perspektif_kestir(nokta_ciftleri, w, h):
    """Eğik kamerada aynı nokta karenin farklı yerlerinde farklı büyüklükte görünür; saf öteleme 3-5 px hata bırakır.
    Tüm karelere ortak tek bir keystone (gx, gy) aranır: düzeltilmiş koordinatlarda her çiftteki eşleşme farkları
    sabit (saf öteleme) olmalıdır. Ölçek küçültüp hatayı yapay olarak azaltmayı önlemek için artık, ortalama
    kayma uzunluğuna oranlanır. Dönüş: (gx, gy, rms_once, rms_sonra)."""
    def maliyet(gx, gy):
        H = _perspektif_matrisi(w, h, gx, gy)
        hatalar, uzunluklar = [], []
        for pa, pb in nokta_ciftleri:
            d = cv2.perspectiveTransform(pa[None], H)[0] - cv2.perspectiveTransform(pb[None], H)[0]
            m = np.median(d, axis=0)
            hatalar.append(((d - m) ** 2).sum(axis=1))
            uzunluklar.append(np.hypot(*m))
        return float(np.sqrt(np.median(np.concatenate(hatalar)))) / max(1e-6, float(np.mean(uzunluklar)))

    olcek = float(np.mean([np.hypot(*np.median(pa - pb, axis=0)) for pa, pb in nokta_ciftleri]))
    p = np.zeros(2)
    c0 = c = maliyet(0.0, 0.0)
    adim = np.array([2e-4, 2e-4])
    for _ in range(40):  # koordinat inişi (2 parametre, scipy gerektirmez)
        iyilesti = False
        for i in range(2):
            for isaret in (1.0, -1.0):
                q = p.copy()
                q[i] = np.clip(q[i] + isaret * adim[i], -8e-4, 8e-4)
                cq = maliyet(*q)
                if cq < c:
                    p, c, iyilesti = q, cq, True
        if not iyilesti:
            adim /= 2.0
            if adim[0] < 2e-6:
                break
    return float(p[0]), float(p[1]), c0 * olcek, c * olcek


def _netlik_haritasi(gri, w, h):
    """Eğik kamerada odak düzlemi kartla aynı açıda değildir: karenin bir köşesi net, karşı köşesi bulanıktır.
    Tüm dokulu karelerin yerel netlik (Laplace enerjisi) haritalarının medyanı alınır; sonuç kameraya özgü,
    içerikten bağımsız bir 'karenin neresi net' haritasıdır (0.05..1)."""
    kw, kh = 32, max(4, int(round(32 * h / float(w))))
    haritalar = []
    for g in gri:
        lap = cv2.Laplacian(g, cv2.CV_32F)
        if float(lap.var()) < 20.0:  # dokusuz kare (kart dışı): bilgi taşımaz
            continue
        enerji = cv2.resize(cv2.blur(lap * lap, (31, 31)), (kw, kh), interpolation=cv2.INTER_AREA)
        haritalar.append(enerji / max(1e-6, float(enerji.mean())))
    if len(haritalar) < 4:
        return None
    harita = cv2.GaussianBlur(np.median(np.stack(haritalar), axis=0).astype(np.float32), (0, 0), 1.5)
    harita = np.clip(harita / max(1e-6, float(harita.max())), 0.05, 1.0)
    if float(harita.max() / harita.min()) < 1.5:  # belirgin odak eğimi yok
        return None
    return cv2.resize(harita, (w, h), interpolation=cv2.INTER_CUBIC)


def _kazanc_hesapla(kareler, xs, ys, kenarlar):
    """Örtüşme bölgelerindeki ortalama parlaklıklardan kare başına kazanç (log uzayında en küçük kareler)."""
    n = len(kareler)
    satirlar, hedef, agirlik = [], [], []
    for i, j, _, _, _ in kenarlar:
        dx, dy = int(round(xs[j] - xs[i])), int(round(ys[j] - ys[i]))
        ha, wa = kareler[i].shape[:2]
        hb, wb = kareler[j].shape[:2]
        x0, x1 = max(0, dx), min(wa, dx + wb)
        y0, y1 = max(0, dy), min(ha, dy + hb)
        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        mi = float(kareler[i][y0:y1, x0:x1].mean())
        mj = float(kareler[j][y0 - dy:y1 - dy, x0 - dx:x1 - dx].mean())
        if mi < 5.0 or mj < 5.0:
            continue
        r = np.zeros(n)
        r[i], r[j] = 1.0, -1.0
        satirlar.append(r)
        hedef.append(np.log(mj) - np.log(mi))  # g_i * m_i = g_j * m_j
        agirlik.append(1.0)
    if not satirlar:
        return np.ones(n)
    for i in range(n):  # kazançları 1'e doğru hafifçe çeken ön bilgi
        r = np.zeros(n)
        r[i] = 1.0
        satirlar.append(r)
        hedef.append(0.0)
        agirlik.append(0.1)
    sw = np.sqrt(np.asarray(agirlik))
    log_g = np.linalg.lstsq(np.asarray(satirlar) * sw[:, None], np.asarray(hedef) * sw, rcond=None)[0]
    return np.clip(np.exp(log_g), 0.6, 1.6)


# =============================================================================
# GERÇEK OPENCV 2D MİKROSKOP BİRLEŞTİRME MOTORU (DETAYLI HATA TEŞHİSLİ)
# =============================================================================
class OpenCVBirlestirmeThread(QThread):
    log_sinyali = pyqtSignal(str)
    ilerleme_sinyali = pyqtSignal(int)
    birlestirme_bitti = pyqtSignal(str, QImage, str)

    def __init__(self, klasor_yolu, ayarlar):
        super().__init__()
        self.klasor_yolu = klasor_yolu
        self.ayarlar = ayarlar

    def _gri_hazirla(self, bgr, clahe_aktif):
        gri = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        if clahe_aktif:
            gri = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(gri)
        return gri

    def _dedektor_olustur(self, mod, n_nokta):
        if mod == "hibrit_rigid":
            try:
                return cv2.AKAZE_create(), cv2.NORM_HAMMING, "AKAZE"
            except Exception:
                return cv2.ORB_create(nfeatures=n_nokta), cv2.NORM_HAMMING, "ORB"
        try:
            return cv2.SIFT_create(nfeatures=n_nokta), cv2.NORM_L2, "SIFT"
        except Exception:
            return cv2.ORB_create(nfeatures=n_nokta), cv2.NORM_HAMMING, "ORB"

    def _cift_olc(self, ga, gb, edx, edy, tx, ty, det, norm_tipi, lowe_orani, min_inlier, ecc=False):
        """A (referans) -> B kaymasını üç klasik yöntemle aday üretip NCC ile doğrulayarak ölçer.
        ecc=True ise kabul edilen ölçüm ECC ile alt-piksel düzeyde inceltilir.
        Dönüş: (dx, dy, ncc, yontem) veya None (güvenilir ölçüm yok)."""
        olcum = self._cift_olc_ham(ga, gb, edx, edy, tx, ty, det, norm_tipi, lowe_orani, min_inlier)
        if olcum is None or not ecc:
            return olcum
        dx, dy, ncc, yontem = olcum
        e = _ecc_iyilestir(ga, gb, dx, dy)
        if e is not None and abs(e[0] - edx) <= tx and abs(e[1] - edy) <= ty and e[2] >= NCC_ESIK:
            # ECC skoru alt-piksel hizada NCC'ye denktir; ağırlık için ikisinin büyüğü kullanılır
            return e[0], e[1], max(ncc, e[2]), yontem + "+ECC"
        return olcum

    def _cift_olc_ham(self, ga, gb, edx, edy, tx, ty, det, norm_tipi, lowe_orani, min_inlier):
        adaylar = []
        s = _sablon_eslestir(ga, gb, edx, edy, tx, ty)
        if s is not None:
            adaylar.append((s[0], s[1], "Şablon"))
            if s[2] >= NCC_HIZLI_KABUL:
                ncc = _ortusme_ncc(ga, gb, s[0], s[1])
                if ncc >= NCC_ESIK:
                    return s[0], s[1], ncc, "Şablon"

        if det is not None:
            try:
                o = _ozellik_eslestir(ga, gb, edx, edy, tx, ty, det, norm_tipi, lowe_orani, min_inlier)
            except cv2.error:
                o = None
            if o is not None:
                adaylar.append((o[0], o[1], f"Özellik ({o[2]} inlier)"))

        try:
            for fx, fy in _faz_korelasyonu(ga, gb, edx, edy):
                if abs(fx - edx) <= tx and abs(fy - edy) <= ty:
                    adaylar.append((fx, fy, "FazKor"))
        except cv2.error:
            pass

        en_iyi = None
        for dx, dy, yontem in adaylar:
            ncc = _ortusme_ncc(ga, gb, dx, dy)
            if en_iyi is None or ncc > en_iyi[2]:
                en_iyi = (dx, dy, ncc, yontem)
        if en_iyi is not None and en_iyi[2] >= NCC_ESIK:
            return en_iyi
        return None

    def _yon_tespit(self, gri, ciftler, adim, eksen, tol_ileri, tol_yan):
        """Kameranın tablaya göre ters takılı olma ihtimaline karşı +/- adım yönünü örnek çiftlerle sınar.
        eksen='x' için adım (±adim, 0), 'y' için (0, ±adim). Emin değilse +1 döner."""
        if not ciftler:
            return 1, None
        ornek = [ciftler[int(i)] for i in np.unique(np.linspace(0, len(ciftler) - 1, min(len(ciftler), 6)).astype(int))]
        puanlar = {}
        for isaret in (1, -1):
            skorlar = []
            for a, b in ornek:
                if eksen == "x":
                    s = _sablon_eslestir(gri[a], gri[b], isaret * adim, 0.0, tol_ileri, tol_yan)
                else:
                    s = _sablon_eslestir(gri[a], gri[b], 0.0, isaret * adim, tol_yan, tol_ileri)
                skorlar.append(s[2] if s is not None else 0.0)
            puanlar[isaret] = float(np.median(skorlar))
        if puanlar[-1] >= 0.6 and puanlar[-1] - puanlar[1] >= 0.15:
            return -1, puanlar
        return 1, puanlar

    def _adim_vektoru_kalibre(self, gri, ciftler, fw, fh):
        """Kamera tablaya göre döndürülmüş/eğik takılı olabilir: bir motor adımı görüntüde (±dx, 0) değil, çapraz
        bir (dx, dy) kaymasıdır. Örnek çiftlerde tüm karede (maskesiz) SIFT eşleştirip gerçek adım vektörünü
        ölçer, medyanını alır. Dönüş: ((dx, dy), destekleyen_sayisi, ornek_sayisi) veya None."""
        if not ciftler:
            return None
        try:
            det, norm_tipi = cv2.SIFT_create(nfeatures=3000), cv2.NORM_L2
        except Exception:
            det, norm_tipi = cv2.ORB_create(nfeatures=3000), cv2.NORM_HAMMING
        # Kartın dışına taşan (düz masa yüzeyi gibi) dokusuz kareler eşleşmez: en dokulu çiftlerden örnek al
        doku = {}
        for a, b in ciftler:
            for k in (a, b):
                if k not in doku:
                    doku[k] = float(cv2.Laplacian(gri[k], cv2.CV_32F).var())
        ornek = sorted(ciftler, key=lambda c: min(doku[c[0]], doku[c[1]]), reverse=True)[:12]
        olcumler = []
        for a, b in ornek:
            try:
                # Geniş RANSAC penceresi: eksenler arası küçük ölçek/perspektif farkı (eğik kamera) eşleşmeleri dağıtır
                o = _ozellik_eslestir(gri[a], gri[b], 0.0, 0.0, float(fw), float(fh), det, norm_tipi, 0.75, 8, ransac_px=10.0)
            except cv2.error:
                o = None
            if o is not None:
                olcumler.append((o[0], o[1]))
        if len(olcumler) < 2:
            return None
        O = np.asarray(olcumler)
        medyan = np.median(O, axis=0)
        yakin = np.linalg.norm(O - medyan, axis=1) <= max(12.0, 0.08 * max(fw, fh))
        if int(yakin.sum()) < max(2, int(np.ceil(0.5 * len(olcumler)))):
            return None
        vektor = O[yakin].mean(axis=0)
        if np.hypot(*vektor) < 5.0:
            return None
        return (float(vektor[0]), float(vektor[1])), int(yakin.sum()), len(ornek)

    def _perspektif_noktalari(self, gri, ciftler_ve_vektorler, fw, fh):
        """Perspektif kestirimi için en dokulu çiftlerde (eksen başına ≤10) tüm karede SIFT eşleşmeleri toplar.
        ciftler_ve_vektorler: [(ciftler, (edx, edy)), ...]. Dönüş: [(pa, pb), ...] (inlier nokta dizileri)."""
        try:
            det, norm_tipi = cv2.SIFT_create(nfeatures=3000), cv2.NORM_L2
        except Exception:
            return []
        onbellek = {}

        def ozellik(k):
            if k not in onbellek:
                onbellek[k] = det.detectAndCompute(gri[k], None)
            return onbellek[k]

        tol = 0.10 * max(fw, fh)
        sonuc = []
        for ciftler, (edx, edy) in ciftler_ve_vektorler:
            doku = {k: float(cv2.Laplacian(gri[k], cv2.CV_32F).var()) for c in ciftler for k in c}
            for a, b in sorted(ciftler, key=lambda c: min(doku[c[0]], doku[c[1]]), reverse=True)[:10]:
                (ka, da), (kb, db) = ozellik(a), ozellik(b)
                if da is None or db is None or len(ka) < 12 or len(kb) < 12:
                    continue
                pa, pb = [], []
                for e in cv2.BFMatcher(norm_tipi).knnMatch(da, db, k=2):
                    if len(e) == 2 and e[0].distance < 0.75 * e[1].distance:
                        qa, qb = ka[e[0].queryIdx].pt, kb[e[0].trainIdx].pt
                        if abs(qa[0] - qb[0] - edx) <= tol and abs(qa[1] - qb[1] - edy) <= tol:
                            pa.append(qa); pb.append(qb)
                if len(pa) < 12:
                    continue
                pa, pb = np.float64(pa), np.float64(pb)
                F = pa - pb
                uz = np.linalg.norm(F[:, None, :] - F[None, :, :], axis=2)
                ic = uz[int(np.argmax((uz <= 12.0).sum(axis=1)))] <= 12.0
                if int(ic.sum()) >= 12:
                    sonuc.append((pa[ic], pb[ic]))
        return sonuc

    def _tuvale_yerlestir_ve_harmanla(self, kareler_ve_konumlar, feather_px, auto_crop, multiband=False, aci=0.0, oncelik=None):
        """kareler_ve_konumlar: (img, x, y, kazanc) listesi. multiband=True ise Laplace piramidi ile harmanlanır.
        aci != 0 ise mozaik bu açıyla döndürülür (tabla eksenine hizalama) ve auto_crop boşluksuz iç dikdörtgene kırpar.
        oncelik: her kare için (kare boyutunda) netlik ağırlık haritası; örtüşmede en net kare tercih edilir."""
        min_x = min(x for _, x, _, _ in kareler_ve_konumlar)
        min_y = min(y for _, _, y, _ in kareler_ve_konumlar)

        # Önce tüm karelerin tam piksel başlangıç noktalarını hesapla, tuvali ona göre aç
        yerlesim = []
        tuval_w = 0
        tuval_h = 0
        for img, x, y, kazanc in kareler_ve_konumlar:
            ih, iw = img.shape[:2]
            ox = max(0, int(round(x - min_x)))
            oy = max(0, int(round(y - min_y)))
            yerlesim.append((img, ox, oy, iw, ih, float(kazanc)))
            tuval_w = max(tuval_w, ox + iw)
            tuval_h = max(tuval_h, oy + ih)

        if tuval_w <= 0 or tuval_h <= 0:
            raise ValueError(f"Geçersiz tuval boyutu hesaplandı ({tuval_w}x{tuval_h} px).")
        if tuval_w * tuval_h > 180_000_000:
            raise MemoryError(
                f"Oluşacak tuval çok büyük ({tuval_w}x{tuval_h} px ≈ {(tuval_w*tuval_h)/1e6:.1f} MP). "
                "RAM taşmasını önlemek için '1:1 Maksimum Çözünürlük' tikini kaldırıp 'Genişlik' değerini 960 veya 1280 yapın."
            )

        blur_rad = max(1.0, float(feather_px))
        agirlik_onbellek = {}

        def agirlik_al(ih, iw):
            weight = agirlik_onbellek.get((ih, iw))
            if weight is None:
                mask = np.full((ih, iw), 255, dtype=np.uint8)
                mask[0, :] = 0; mask[-1, :] = 0; mask[:, 0] = 0; mask[:, -1] = 0
                dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
                weight = np.clip(dist / blur_rad, 0.01, 1.0).astype(np.float32)
                agirlik_onbellek[(ih, iw)] = weight
            return weight

        sonuc = None
        if multiband:
            try:
                sonuc, gecerli = self._cok_bantli_harmanla(yerlesim, tuval_w, tuval_h, oncelik)
            except (cv2.error, AttributeError, MemoryError) as e:
                self.log_sinyali.emit(f"[OpenCV Uyarı] Çok bantlı harmanlama başarısız ({e}); yumuşak geçişe (feather) dönülüyor.")
                sonuc = None

        if sonuc is None:
            self.log_sinyali.emit(f"[OpenCV] Tuval oluşturuluyor: {tuval_w} x {tuval_h} px (Feather={feather_px} px)...")
            acc_img = np.zeros((tuval_h, tuval_w, 3), dtype=np.float32)
            acc_weight = np.zeros((tuval_h, tuval_w), dtype=np.float32)
            for i, (img, ox, oy, iw, ih, kazanc) in enumerate(yerlesim):
                weight = agirlik_al(ih, iw)
                if oncelik is not None:
                    weight = weight * oncelik[i] ** 2
                acc_img[oy:oy + ih, ox:ox + iw] += img.astype(np.float32) * (weight * kazanc)[:, :, None]
                acc_weight[oy:oy + ih, ox:ox + iw] += weight

            gecerli = acc_weight > 0
            sonuc = np.zeros((tuval_h, tuval_w, 3), dtype=np.uint8)
            sonuc[gecerli] = np.clip(acc_img[gecerli] / acc_weight[gecerli, None], 0, 255).astype(np.uint8)

        if abs(aci) > 1.0:
            t = np.radians(aci)
            R = np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])
            koseler = R @ np.array([[0, tuval_w, tuval_w, 0], [0, 0, tuval_h, tuval_h]], dtype=np.float64)
            kx, ky = koseler[0].min(), koseler[1].min()
            yeni_w = int(np.ceil(koseler[0].max() - kx))
            yeni_h = int(np.ceil(koseler[1].max() - ky))
            A = np.hstack([R, [[-kx], [-ky]]]).astype(np.float32)
            sonuc = cv2.warpAffine(sonuc, A, (yeni_w, yeni_h), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0))
            gecerli = cv2.warpAffine(gecerli.astype(np.uint8) * 255, A, (yeni_w, yeni_h), flags=cv2.INTER_NEAREST) > 0
            self.log_sinyali.emit(f"[OpenCV] Mozaik tabla eksenine hizalandı ({aci:+.1f}°).")
            if auto_crop:
                kutu = _en_buyuk_ic_dikdortgen(gecerli)
                if kutu is not None and (kutu[2] - kutu[0]) * (kutu[3] - kutu[1]) >= 0.25 * int(gecerli.sum()):
                    x0, y0, x1, y1 = kutu
                    self.log_sinyali.emit(f"[OpenCV] Boş kenarlar kırpıldı -> {x1 - x0} x {y1 - y0} px.")
                    return sonuc[y0:y1, x0:x1]

        if auto_crop and np.any(gecerli):
            ys, xs = np.where(gecerli)
            y0, y1 = int(ys.min()), int(ys.max()) + 1
            x0, x1 = int(xs.min()), int(xs.max()) + 1
            sonuc = sonuc[y0:y1, x0:x1]

        return sonuc

    def _cok_bantli_harmanla(self, yerlesim, tuval_w, tuval_h, oncelik=None):
        """Çok bantlı (Laplace piramidi) harmanlama, Burt & Adelson (1983); OpenCV detail::MultiBandBlender.
        Her piksel, kenara en uzak (merkezine en yakın) kareye atanır; dikiş örtüşmenin ortasından geçer.
        Düşük frekanslar (aydınlatma) geniş bir bantta, ince ayrıntılar dar bantta karıştırılır:
        hem dikiş izi kaybolur hem de feather'daki hafif hayalet/bulanıklık oluşmaz.
        oncelik verilirse piksel, kenardan yeterince uzak kareler arasından o bölgeyi en net görene atanır."""
        self.log_sinyali.emit(f"[OpenCV] Tuval oluşturuluyor: {tuval_w} x {tuval_h} px (çok bantlı harmanlama)...")
        en_iyi = np.full((tuval_h, tuval_w), -1.0, dtype=np.float32)
        sahip = np.full((tuval_h, tuval_w), -1, dtype=np.int32)
        uzaklik_onbellek = {}
        for i, (img, ox, oy, iw, ih, _) in enumerate(yerlesim):
            uzak = uzaklik_onbellek.get((ih, iw))
            if uzak is None:
                m = np.full((ih, iw), 255, dtype=np.uint8)
                m[0, :] = 0; m[-1, :] = 0; m[:, 0] = 0; m[:, -1] = 0
                uzak = cv2.distanceTransform(m, cv2.DIST_L2, 5)
                uzaklik_onbellek[(ih, iw)] = uzak
            skor = uzak
            if oncelik is not None:
                # Kenar payı (karenin %8'i) içinde kenar uzaklığı, sonrasında netlik belirler
                skor = np.minimum(1.0, uzak / max(4.0, 0.08 * min(ih, iw))) * oncelik[i]
            bolge_eniyi = en_iyi[oy:oy + ih, ox:ox + iw]
            daha_iyi = skor > bolge_eniyi
            bolge_eniyi[daha_iyi] = skor[daha_iyi]
            sahip[oy:oy + ih, ox:ox + iw][daha_iyi] = i

        # stitching_detailed.py'deki kural: harmanlama genişliği ≈ tuval alanının karekökünün %5'i
        genislik = max(1.0, np.sqrt(float(tuval_w) * float(tuval_h)) * 0.05)
        bant = int(np.clip(np.ceil(np.log2(genislik)) - 1, 1, 7))
        harmanlayici = cv2.detail.MultiBandBlender(0, bant)
        harmanlayici.prepare((0, 0, tuval_w, tuval_h))
        for i, (img, ox, oy, iw, ih, kazanc) in enumerate(yerlesim):
            maske = (sahip[oy:oy + ih, ox:ox + iw] == i).astype(np.uint8) * 255
            if not np.any(maske):
                continue
            kaynak = img.astype(np.float32) * float(kazanc) if abs(kazanc - 1.0) > 1e-3 else img
            harmanlayici.feed(np.clip(kaynak, 0, 255).astype(np.int16), maske, (ox, oy))
        sonuc, sonuc_maske = harmanlayici.blend(None, None)
        self.log_sinyali.emit(f"[OpenCV] Çok bantlı harmanlama tamamlandı ({bant} bant).")
        return np.clip(sonuc, 0, 255).astype(np.uint8), sonuc_maske > 0

    def _stitcher_olustur(self, panorama, guven_esigi):
        """Klasik cv2.Stitcher. SCANS: afin model (düz tarama, mikroskop için uygun). PANORAMA: küresel izdüşüm + homografi."""
        tip = cv2.Stitcher_PANORAMA if panorama else cv2.Stitcher_SCANS
        try:
            stitcher = cv2.Stitcher_create(tip)
        except Exception:
            stitcher = cv2.Stitcher.create(tip)
        for ayarla in (
            lambda: stitcher.setPanoConfidenceThresh(float(guven_esigi)),
            lambda: stitcher.setRegistrationResol(0.6),
            lambda: None if panorama else stitcher.setWaveCorrection(False),
        ):
            try:
                ayarla()
            except Exception:
                pass
        return stitcher

    def _siyah_kenar_kirp(self, bgr):
        maske = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) > 0
        if not np.any(maske):
            return bgr
        ys, xs = np.where(maske)
        return bgr[int(ys.min()):int(ys.max()) + 1, int(xs.min()):int(xs.max()) + 1]

    def _klasik_stitcher_calistir(self, mod, izgara, ham_kareler, guven_esigi, isik_aktif, auto_crop):
        """Listeden seçilen klasik OpenCV Stitcher modları: cv_scans, cv_panorama, cv_satir (önce satırlar, sonra satırlar arası)."""
        if izgara:
            anahtarlar = sorted(izgara.keys())
            kareler = [izgara[k][0] for k in anahtarlar]
        else:
            anahtarlar = None
            kareler = list(ham_kareler)

        if isik_aktif:
            alan = _isik_alani_kestir(kareler)
            if alan is not None:
                kareler = [np.clip(k.astype(np.float32) / alan, 0, 255).astype(np.uint8) for k in kareler]
                self.log_sinyali.emit("[OpenCV] Stitcher öncesi vinyet düzeltildi.")
        self.ilerleme_sinyali.emit(40)

        if mod == "cv_satir" and anahtarlar is not None:
            satirlar = sorted({r for r, _ in anahtarlar})
            self.log_sinyali.emit(f"[OpenCV] Stitcher satır satır: {len(satirlar)} satır ayrı ayrı birleştirilecek...")
            satir_panolari = []
            for s_idx, r in enumerate(satirlar):
                satir = [kareler[i] for i, (rr, _) in enumerate(anahtarlar) if rr == r]
                if len(satir) == 1:
                    satir_panolari.append(satir[0])
                else:
                    pano = self._stitcher_dene(satir, False, guven_esigi, f"Satır r{r:02d}")
                    satir_panolari.append(self._siyah_kenar_kirp(pano))
                self.ilerleme_sinyali.emit(40 + int(((s_idx + 1) / len(satirlar)) * 35))
            if len(satir_panolari) == 1:
                sonuc = satir_panolari[0]
            else:
                self.log_sinyali.emit("[OpenCV] Satır panoramaları birbirine birleştiriliyor...")
                sonuc = self._stitcher_dene(satir_panolari, False, guven_esigi, "Satırlar arası")
        else:
            panorama = mod == "cv_panorama"
            ad = "PANORAMA" if panorama else "SCANS"
            self.log_sinyali.emit(f"[OpenCV] Klasik OpenCV Stitcher ({ad}) {len(kareler)} kare ile başlatılıyor (çok kare varsa uzun sürebilir)...")
            sonuc = self._stitcher_dene(kareler, panorama, guven_esigi, ad)

        self.ilerleme_sinyali.emit(82)
        return self._siyah_kenar_kirp(sonuc) if auto_crop else sonuc

    def _stitcher_dene(self, kareler, panorama, guven_esigi, etiket):
        durum, pano = self._stitcher_olustur(panorama, guven_esigi).stitch(kareler)
        if durum == cv2.Stitcher_OK and pano is not None:
            return pano
        try:
            self._stitcher_hatasi(durum)
        except RuntimeError as e:
            raise RuntimeError(f"[{etiket}] {e}") from None

    def _stitcher_yedek_calistir(self, ham_kareler, guven_esigi):
        self.log_sinyali.emit("[OpenCV] Sıralı koordinat etiketi bulunamadı; OpenCV Stitcher (SCANS) başlatılıyor...")
        durum, pano = self._stitcher_olustur(False, guven_esigi).stitch(ham_kareler)
        if durum == cv2.Stitcher_OK and pano is not None:
            return pano
        self._stitcher_hatasi(durum)

    def _stitcher_hatasi(self, durum):

        hata_haritasi = {
            cv2.Stitcher_ERR_NEED_MORE_IMGS: (
                "ERR_NEED_MORE_IMGS (Kod 1): Kareler arasında yeterli ortak nokta/örtüşme bulunamadı. "
                "Çözüm: Örtüşme oranını (%25-%35) artırın, kamerayı netleyin veya 'Direct Grid Matrix' modunu seçin."
            ),
            cv2.Stitcher_ERR_HOMOGRAPHY_EST_FAIL: (
                "ERR_HOMOGRAPHY_EST_FAIL (Kod 2): Görüntüler arası perspektif/hizalama matrisi hesaplanamadı (bulanıklık veya çok tekrarlayan desen). "
                "Çözüm: Gelişmiş ayarlardan 'Min. Inlier' değerini 4'e, 'Güven' değerini 0.3'e düşürün veya 'Direct Grid Matrix' modunu kullanın."
            ),
            cv2.Stitcher_ERR_CAMERA_PARAMS_ADJUST_FAIL: (
                "ERR_CAMERA_PARAMS_ADJUST_FAIL (Kod 3): Kamera odak/parametre optimizasyonu başarısız oldu. "
                "Çözüm: 'Smart Optical Alignment' yerine 'Direct Grid Matrix' modunu kullanın."
            )
        }
        aciklama = hata_haritasi.get(durum, f"Bilinmeyen OpenCV Stitcher Hatası (Durum Kodu: {durum})")
        raise RuntimeError(aciklama)

    def _akilli_19kasim_calistir(self, izgara, ham_kareler, ortusme_orani):
        """19 Kasım 2026 yedeğindeki 'Akıllı Optik Hizalama' yöntemi, aslına sadık:
        1) Bütün kareler satır-sütun sırasıyla varsayılan ayarlı cv2.Stitcher (SCANS) ile birleştirilir;
           sonuçtaki siyah kenarlar en büyük konturun sınır kutusuyla kırpılır.
        2) Stitcher başarısız olursa kareler örtüşme payının yarısı kadar her iç kenardan kırpılıp
           doğrudan yan yana / alt alta dizilir (hizalama yok, yalnızca mekanik ızgara)."""
        if izgara:
            anahtarlar = sorted(izgara.keys())
            kareler = [izgara[k][0] for k in anahtarlar]
        else:
            kareler = list(ham_kareler)

        self.log_sinyali.emit("[OpenCV] (19 Kasım yöntemi) Özellik noktaları çıkarılıyor ve optik hizalama yapılıyor...")
        try:
            try:
                stitcher = cv2.Stitcher_create(cv2.Stitcher_SCANS)
            except Exception:
                stitcher = cv2.Stitcher.create(cv2.Stitcher_SCANS)
            durum, panorama = stitcher.stitch(kareler)
            self.ilerleme_sinyali.emit(75)
            if durum == cv2.Stitcher_OK and panorama is not None:
                self.log_sinyali.emit("[OpenCV] Optik hizalama ve kenar düzeltme başarıyla tamamlandı!")
                return self._kontur_ile_kirp(panorama)
            self.log_sinyali.emit(f"[Uyarı] Optik eşleşme yetersiz (Kod: {durum}). Hassas Izgara (Grid) moduna geçiliyor...")
        except cv2.error as e:
            self.log_sinyali.emit(f"[Uyarı] Stitcher hatası ({e}), Izgara moduna geçiliyor...")

        if not izgara:
            raise RuntimeError(
                "19 Kasım yöntemi: Stitcher başarısız oldu ve dosya adlarında rXX_cYY koordinatı olmadığı için ızgara yedeği kullanılamıyor."
            )

        self.log_sinyali.emit(f"[OpenCV] Izgara birleştirme çalışıyor (%{int(round(ortusme_orani * 100))} örtüşme payı düzeltmeli)...")
        oran = ortusme_orani / 2.0
        satirlar = sorted({r for r, _ in izgara})
        sutunlar = sorted({c for _, c in izgara})
        satir_bloklari = []
        for r in satirlar:
            satir_kareleri = []
            for c in sutunlar:
                if (r, c) not in izgara:
                    continue
                img = izgara[(r, c)][0]
                h, w = img.shape[:2]
                ust = int(h * oran) if r != satirlar[0] else 0
                alt = int(h * (1.0 - oran)) if r != satirlar[-1] else h
                sol = int(w * oran) if c != sutunlar[0] else 0
                sag = int(w * (1.0 - oran)) if c != sutunlar[-1] else w
                satir_kareleri.append(img[ust:alt, sol:sag])
            if satir_kareleri:
                min_h = min(k.shape[0] for k in satir_kareleri)
                satir_bloklari.append(np.hstack([k[:min_h, :] for k in satir_kareleri]))
        if not satir_bloklari:
            raise RuntimeError("19 Kasım yöntemi: ızgara birleştirmede kullanılabilir kare bulunamadı.")
        min_w = min(s.shape[1] for s in satir_bloklari)
        self.ilerleme_sinyali.emit(80)
        self.log_sinyali.emit("[OpenCV] Izgara matrisi birleştirildi.")
        return np.vstack([s[:, :min_w] for s in satir_bloklari])

    def _kontur_ile_kirp(self, img):
        """19 Kasım sürümündeki siyah kenar kırpma: eşiklenmiş görüntüdeki en büyük dış konturun sınır kutusu."""
        gri = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        _, esik = cv2.threshold(gri, 1, 255, cv2.THRESH_BINARY)
        konturlar, _ = cv2.findContours(esik, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if konturlar:
            x, y, w, h = cv2.boundingRect(max(konturlar, key=cv2.contourArea))
            return img[y:y + h, x:x + w]
        return img

    def _izgara_birlestir(self, izgara, mod, ortusme_orani, clahe_aktif, isik_aktif, ayar):
        """rXX_cYY adlı kareler için hizalama + küresel çözüm + kazanç dengeleme. Dönüş: BGR mozaik."""
        anahtarlar = sorted(izgara.keys())
        indeks = {k: i for i, k in enumerate(anahtarlar)}
        kareler = [izgara[k][0] for k in anahtarlar]
        n = len(kareler)
        fh, fw = kareler[0].shape[:2]

        nominal_dx = fw * (1.0 - ortusme_orani)
        nominal_dy = fh * (1.0 - ortusme_orani)
        if nominal_dx <= 5 or nominal_dy <= 5:
            raise ValueError(f"Örtüşme oranı (%{int(ortusme_orani*100)}) çok yüksek, adım aralığı sıfırlandı.")

        # Mekanik tolerans: ilerleme ekseninde örtüşmenin %40'ı, yan eksende karenin %6'sı (en az 8 px)
        tol_x_ileri = max(8.0, 0.40 * (fw - nominal_dx))
        tol_y_ileri = max(8.0, 0.40 * (fh - nominal_dy))
        tol_x_yan = max(8.0, 0.06 * fw)
        tol_y_yan = max(8.0, 0.06 * fh)

        # 1) Işık / vinyet düzeltme
        alan = None
        if isik_aktif:
            alan = _isik_alani_kestir(kareler)
            if alan is not None:
                kareler = [np.clip(k.astype(np.float32) / alan, 0, 255).astype(np.uint8) for k in kareler]
                self.log_sinyali.emit(f"[OpenCV] Vinyet düzeltildi (aydınlatma oranı max/min ≈ {float(alan.max() / alan.min()):.2f}).")
            else:
                self.log_sinyali.emit("[OpenCV] Belirgin vinyet bulunmadı veya kare sayısı az; ışık düzeltmesi atlandı.")
        self.ilerleme_sinyali.emit(38)

        gri = [self._gri_hazirla(k, clahe_aktif) for k in kareler]

        # Netlik kontrolü (Laplacian varyansı): bulanık kareleri raporla
        netlik = np.array([cv2.Laplacian(g, cv2.CV_64F).var() for g in gri])
        if n >= 4:
            esik = 0.35 * float(np.median(netlik))
            bulanik = [izgara[anahtarlar[i]][1] for i in np.where(netlik < esik)[0]]
            if bulanik:
                ek = "..." if len(bulanik) > 8 else ""
                self.log_sinyali.emit(f"[OpenCV Uyarı] Bulanık/odak dışı görünen {len(bulanik)} kare: {', '.join(bulanik[:8])}{ek}")

        # Komşu çiftleri
        yatay = [(indeks[(r, c - 1)], indeks[(r, c)]) for (r, c) in anahtarlar if (r, c - 1) in indeks]
        dikey = [(indeks[(r - 1, c)], indeks[(r, c)]) for (r, c) in anahtarlar if (r - 1, c) in indeks]

        # 2) Gerçek adım vektörleri: sütun adımı u, satır adımı v (kamera döndürülmüş takılı olabilir)
        def adimlari_bul():
            kal_x = self._adim_vektoru_kalibre(gri, yatay, fw, fh)
            kal_y = self._adim_vektoru_kalibre(gri, dikey, fw, fh)
            if kal_x is not None:
                u = kal_x[0]
                tol_u = (max(16.0, 0.08 * fw), max(16.0, 0.08 * fh))
            else:
                isaret_x, _ = self._yon_tespit(gri, yatay, nominal_dx, "x", tol_x_ileri, tol_y_yan)
                u, tol_u = (isaret_x * nominal_dx, 0.0), (tol_x_ileri, tol_y_yan)
            if kal_y is not None:
                v = kal_y[0]
                tol_v = (max(16.0, 0.08 * fw), max(16.0, 0.08 * fh))
            else:
                isaret_y, _ = self._yon_tespit(gri, dikey, nominal_dy, "y", tol_y_ileri, tol_x_yan)
                v, tol_v = (0.0, isaret_y * nominal_dy), (tol_x_yan, tol_y_ileri)
            return kal_x, kal_y, u, v, tol_u, tol_v

        kal_x, kal_y, u, v, tol_u, tol_v = adimlari_bul()

        # 2b) Perspektif (keystone) düzeltme: eğik kamerada saf öteleme modeli dikişlerde 3-5 px kayma bırakır
        if ayar.get("perspektif") and kal_x is not None and kal_y is not None:
            noktalar = self._perspektif_noktalari(gri, [(yatay, u), (dikey, v)], fw, fh)
            if len(noktalar) >= 4:
                gx, gy, once, sonra = _perspektif_kestir(noktalar, fw, fh)
                if sonra < 0.8 * once:
                    H = _perspektif_matrisi(fw, fh, gx, gy)
                    koseler = cv2.perspectiveTransform(np.float64([[[0, 0], [fw, 0], [fw, fh], [0, fh]]]), H)[0]
                    kx, ky = koseler.min(axis=0)
                    yw, yh = int(np.ceil(koseler[:, 0].max() - kx)), int(np.ceil(koseler[:, 1].max() - ky))
                    A = np.array([[1.0, 0.0, -kx], [0.0, 1.0, -ky], [0.0, 0.0, 1.0]]) @ H
                    maske = cv2.warpPerspective(np.full((fh, fw), 255, np.uint8), A, (yw, yh), flags=cv2.INTER_NEAREST) > 0
                    kutu = _en_buyuk_ic_dikdortgen(maske)
                    if kutu is not None and (kutu[2] - kutu[0]) * (kutu[3] - kutu[1]) >= 0.75 * fw * fh:
                        x0, y0, x1, y1 = kutu
                        kareler = [cv2.warpPerspective(k, A, (yw, yh), flags=cv2.INTER_CUBIC)[y0:y1, x0:x1] for k in kareler]
                        if alan is not None:
                            alan = cv2.warpPerspective(alan, A, (yw, yh), flags=cv2.INTER_LINEAR)[y0:y1, x0:x1]
                        gri = [self._gri_hazirla(k, clahe_aktif) for k in kareler]
                        fh, fw = kareler[0].shape[:2]
                        self.log_sinyali.emit(
                            f"[OpenCV] Perspektif düzeltildi (eğik kamera): eşleşme hatası {once:.1f} px -> {sonra:.1f} px "
                            f"({len(noktalar)} çift)."
                        )
                        kal_x, kal_y, u, v, tol_u, tol_v = adimlari_bul()
                else:
                    self.log_sinyali.emit(f"[OpenCV] Belirgin perspektif yok ({once:.1f} px -> {sonra:.1f} px); düzeltme atlandı.")

        for eksen, kal, vek in (("X", kal_x, u), ("Y", kal_y, v)):
            if kal is not None:
                aci = float(np.degrees(np.arctan2(vek[1], vek[0])))
                self.log_sinyali.emit(f"[OpenCV] {eksen} adımı görüntüden ölçüldü: ({vek[0]:.0f}, {vek[1]:.0f}) px, "
                                      f"açı {aci:.0f}° ({kal[1]}/{kal[2]} örnek tutarlı).")
            else:
                self.log_sinyali.emit(f"[OpenCV Uyarı] {eksen} adımı görüntüden ölçülemedi; örtüşme ayarından tahmin: "
                                      f"({vek[0]:.0f}, {vek[1]:.0f}) px.")

        r0 = min(r for r, _ in anahtarlar)
        c0 = min(c for _, c in anahtarlar)
        nominal = [((c - c0) * u[0] + (r - r0) * v[0], (c - c0) * u[1] + (r - r0) * v[1]) for (r, c) in anahtarlar]

        if mod == "izgara":
            self.log_sinyali.emit(f"[OpenCV] Direct Grid Matrix ({n} kare) mekanik adımlarla yerleştiriliyor...")
            xs = np.array([p[0] for p in nominal])
            ys = np.array([p[1] for p in nominal])
            kenarlar = [(i, j, u[0], u[1], 1.0) for i, j in yatay] + [(i, j, v[0], v[1], 1.0) for i, j in dikey]
            self.ilerleme_sinyali.emit(75)
        else:
            det, norm_tipi, det_adi = self._dedektor_olustur(mod, ayar["n_nokta"])
            self.log_sinyali.emit(
                f"[OpenCV] Şablon + {det_adi} + Faz Korelasyonu{' + ECC' if ayar['ecc'] else ''} hizalama başlatıldı "
                f"({n} kare, {len(yatay) + len(dikey)} komşu çifti)..."
            )
            # kenar: (i, j, dx, dy, agirlik, beklenen_dx, beklenen_dy)
            kenarlar_tam = []
            yontem_sayac = {}
            yedek = 0
            toplam = max(1, len(yatay) + len(dikey))
            for k, (i, j, edx, edy, tx, ty) in enumerate(
                [(i, j, u[0], u[1], tol_u[0], tol_u[1]) for i, j in yatay] +
                [(i, j, v[0], v[1], tol_v[0], tol_v[1]) for i, j in dikey]
            ):
                olcum = self._cift_olc(gri[i], gri[j], edx, edy, tx, ty, det, norm_tipi, ayar["lowe_orani"], ayar["min_inlier"], ayar["ecc"])
                if olcum is not None:
                    dx, dy, ncc, yontem = olcum
                    kenarlar_tam.append([i, j, dx, dy, max(0.05, ncc * ncc), edx, edy])
                    anahtar = yontem.split(" ")[0].split("+")[0]
                    yontem_sayac[anahtar] = yontem_sayac.get(anahtar, 0) + 1
                    if yontem.endswith("+ECC"):
                        yontem_sayac["ECC inceltme"] = yontem_sayac.get("ECC inceltme", 0) + 1
                else:
                    kenarlar_tam.append([i, j, edx, edy, ZAYIF_AGIRLIK, edx, edy])
                    yedek += 1
                if k % 4 == 0:
                    self.ilerleme_sinyali.emit(40 + int(((k + 1) / toplam) * 35))

            # 3) Küresel çözüm + tutarsız ölçümleri ayıklayıp yeniden çözme
            sabit = indeks[anahtarlar[0]]
            xs, ys = _kuresel_coz(n, [tuple(e[:5]) for e in kenarlar_tam], nominal, sabit)
            olculen = [e for e in kenarlar_tam if e[4] > ZAYIF_AGIRLIK]
            ayiklanan = 0
            if len(olculen) >= 3:
                artik = np.array([np.hypot(xs[e[1]] - xs[e[0]] - e[2], ys[e[1]] - ys[e[0]] - e[3]) for e in olculen])
                esik = max(3.0, 3.0 * float(np.median(artik)))
                for e, r in zip(olculen, artik):
                    if r > esik:
                        e[2], e[3], e[4] = e[5], e[6], ZAYIF_AGIRLIK
                        ayiklanan += 1
                if ayiklanan:
                    xs, ys = _kuresel_coz(n, [tuple(e[:5]) for e in kenarlar_tam], nominal, sabit)
            kenarlar = [tuple(e[:5]) for e in kenarlar_tam]
            artik = [np.hypot(xs[e[1]] - xs[e[0]] - e[2], ys[e[1]] - ys[e[0]] - e[3]) for e in kenarlar_tam if e[4] > ZAYIF_AGIRLIK]
            if artik:
                self.log_sinyali.emit(f"[OpenCV] Dikiş tutarlılığı: medyan {np.median(artik):.2f} px, en kötü %10 ≥ {np.percentile(artik, 90):.2f} px.")

            ozet = ", ".join(f"{k}: {v}" for k, v in sorted(yontem_sayac.items())) or "-"
            self.log_sinyali.emit(
                f"[OpenCV] Hizalama tamamlandı -> Optik ölçüm [{ozet}], Izgara yedeği: {yedek}, Tutarsız diye ayıklanan: {ayiklanan}"
            )
            self.ilerleme_sinyali.emit(78)

        # 4) Pozlama (kazanç) dengeleme
        kazanclar = np.ones(n)
        if isik_aktif and n >= 2:
            kazanclar = _kazanc_hesapla(kareler, xs, ys, kenarlar)
            self.log_sinyali.emit(f"[OpenCV] Pozlama dengelendi (kazanç aralığı {kazanclar.min():.2f} - {kazanclar.max():.2f}).")
        self.ilerleme_sinyali.emit(82)

        # 5) Netlik öncelikli harmanlama: odak düzlemi eğikse örtüşmelerde o bölgeyi en net gören kare seçilir
        oncelik = None
        if ayar.get("netlik_oncelik"):
            harita = _netlik_haritasi(gri, fw, fh)
            if harita is not None:
                kare_netlik = np.array([cv2.Laplacian(g, cv2.CV_32F).var() for g in gri])
                carpan = np.clip(np.sqrt(kare_netlik / max(1e-6, float(np.median(kare_netlik)))), 0.3, 1.0)
                if alan is not None:
                    # Vinyetin karanlık köşeleri düzeltmede çok yükseltilir: gürültü artar, parlaklar 255'te patlar
                    isik = alan.mean(axis=2)
                    harita = harita * np.clip(isik / max(1e-6, float(isik.max())), 0.05, 1.0)
                oncelik = [harita * float(c) for c in carpan]  # odak dışı kalmış tek tek kareler de geri planda kalır
                self.log_sinyali.emit(
                    f"[OpenCV] Netlik öncelikli harmanlama: karenin en net/en bulanık bölgesi oranı ≈ {1.0 / float(harita.min()):.1f}x."
                )
            else:
                self.log_sinyali.emit("[OpenCV] Belirgin odak eğimi yok; standart harmanlama kullanılıyor.")

        # 6) Harmanlama
        return self._tuvale_yerlestir_ve_harmanla(
            [(kareler[i], float(xs[i]), float(ys[i]), float(kazanclar[i])) for i in range(n)],
            ayar["feather_px"], ayar["auto_crop"], ayar["multiband"],
            aci=_duzeltme_acisi(u if kal_x is not None else None, v if kal_y is not None else None),
            oncelik=oncelik
        )

    def _serbest_birlestir(self, kareler, isik_aktif):
        """Izgaraya ve motor adımlarına hiç güvenmeyen birleştirme: her kare her kareyle SIFT ile eşleştirilir,
        konumlar yalnızca görüntüden çözülür. Tabla adım kaçırsa veya kamera dönük olsa da çalışır.
        Birbirine bağlanamayan parçalar yan yana dizilir."""
        n = len(kareler)
        if isik_aktif:
            alan = _isik_alani_kestir(kareler)
        else:
            alan = None
        gri = [cv2.cvtColor(k, cv2.COLOR_BGR2GRAY) for k in kareler]
        sift = cv2.SIFT_create(nfeatures=2500, contrastThreshold=0.008)
        oz = [sift.detectAndCompute(g, None) for g in gri]
        self.ilerleme_sinyali.emit(45)
        self.log_sinyali.emit(f"[OpenCV] Serbest hizalama: {n} karenin tüm çiftleri eşleştiriliyor (birkaç dakika sürebilir)...")

        def eslestir(i):
            ki, di = oz[i]
            if di is None or len(ki) < 10:
                return []
            flann = cv2.FlannBasedMatcher(dict(algorithm=1, trees=4), dict(checks=32))
            flann.add([di])
            flann.train()
            sonuc = []
            for j in range(i + 1, n):
                kj, dj = oz[j]
                if dj is None or len(kj) < 10:
                    continue
                m = [e[0] for e in flann.knnMatch(dj, k=2) if len(e) == 2 and e[0].distance < 0.75 * e[1].distance]
                if len(m) < 10:
                    continue
                pj = np.float32([kj[e.queryIdx].pt for e in m])
                pi = np.float32([ki[e.trainIdx].pt for e in m])
                M, ic = cv2.estimateAffinePartial2D(pj, pi, ransacReprojThreshold=4)
                if M is None or int(ic.sum()) < 10:
                    continue
                olcek = np.hypot(M[0, 0], M[1, 0])
                aci = np.degrees(np.arctan2(M[1, 0], M[0, 0]))
                dx, dy = (pi - pj)[ic.ravel() > 0].mean(axis=0)
                # Tabla yalnızca öteler. Sıfıra yakın kayma, sabit parlama/vinyet eşleşmesidir.
                if abs(olcek - 1) > 0.05 or abs(aci) > 4 or np.hypot(dx, dy) < 15:
                    continue
                if int(ic.sum()) < 25 and _ortusme_ncc(gri[i], gri[j], dx, dy) < NCC_ESIK:
                    continue
                sonuc.append((i, j, float(dx), float(dy), int(ic.sum())))
            return sonuc

        kenarlar = []
        with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as havuz:
            for k, bulunan in enumerate(havuz.map(eslestir, range(n))):
                kenarlar.extend(bulunan)
                self.ilerleme_sinyali.emit(45 + int(30 * (k + 1) / n))

        kok = list(range(n))

        def bul(i):
            while kok[i] != i:
                kok[i] = kok[kok[i]]
                i = kok[i]
            return i

        for i, j, *_ in kenarlar:
            kok[bul(i)] = bul(j)
        gruplar = {}
        for i in range(n):
            gruplar.setdefault(bul(i), []).append(i)
        parcalar = sorted((g for g in gruplar.values() if len(g) >= 2), key=len, reverse=True)
        if not parcalar:
            raise RuntimeError(
                "Hiçbir kare çifti arasında ortak bölge bulunamadı. Kareler birbiriyle örtüşmüyor: "
                "X/Y adımını küçültüp yeniden tarayın (hedef en az %40 örtüşme)."
            )

        if alan is not None:
            kareler = [np.clip(k.astype(np.float32) / alan, 0, 255).astype(np.uint8) for k in kareler]

        yerlesim = []
        x_baslangic = 0.0
        for parca in parcalar:
            sira = {k: s for s, k in enumerate(parca)}
            yerel = [(sira[i], sira[j], dx, dy, adet) for i, j, dx, dy, adet in kenarlar if i in sira]
            A = np.zeros((len(yerel) + 1, len(parca)))
            B = np.zeros((len(yerel) + 1, 2))
            for r, (i, j, dx, dy, _) in enumerate(yerel):
                A[r, i], A[r, j] = -1.0, 1.0
                B[r] = dx, dy
            A[-1, 0] = 1.0
            temel = np.array([min(e[4], 100) for e in yerel] + [100.0])
            w = temel
            for _ in range(12):  # yanlış eşleşmelerin ağırlığı her turda düşürülür
                X = np.linalg.lstsq(A * np.sqrt(w)[:, None], B * np.sqrt(w)[:, None], rcond=None)[0]
                artik = np.linalg.norm(A @ X - B, axis=1)
                w = temel / np.maximum(1.0, artik / 2.0) ** 2
            X -= X.min(axis=0)
            parca_kareleri = [kareler[k] for k in parca]
            kazanc = _kazanc_hesapla(parca_kareleri, X[:, 0], X[:, 1], yerel)
            yerlesim += [(img, x_baslangic + x, y, g) for img, (x, y), g in zip(parca_kareleri, X, kazanc)]
            x_baslangic += max(x + img.shape[1] for img, (x, _) in zip(parca_kareleri, X)) + 60

        bagli = sum(len(p) for p in parcalar)
        self.log_sinyali.emit(
            f"[OpenCV] {bagli}/{n} kare birleştirildi, {len(parcalar)} ayrı parça "
            f"(en büyüğü {len(parcalar[0])} kare). Parçalar yan yana dizildi."
        )
        if bagli < n:
            self.log_sinyali.emit(
                f"[OpenCV Uyarı] {n - bagli} karenin hiçbir kareyle ortak bölgesi yok, mozaiğe alınmadı. "
                "Daha küçük X/Y adımıyla tarayın."
            )
        return self._tuvale_yerlestir_ve_harmanla(yerlesim, 50, False, multiband=True)

    def run(self):
        baslangic = time.time()
        try:
            self.ilerleme_sinyali.emit(5)
            if not self.klasor_yolu or not os.path.isdir(self.klasor_yolu):
                raise FileNotFoundError(f"Seçilen klasör diskte bulunamadı: '{self.klasor_yolu}'")

            desteklenen = ('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff')
            dosya_listesi = sorted([
                f for f in os.listdir(self.klasor_yolu)
                if f.lower().endswith(desteklenen)
                and not (f.startswith("SONUC_") or f.startswith("RESULT_") or f.startswith("STITCHED_"))
            ])

            if len(dosya_listesi) == 0:
                raise ValueError(
                    f"Klasörde birleştirilecek hiç fotoğraf yok ({self.klasor_yolu}). "
                    "Önce tarama yapın veya içinde r00_c00.png gibi kareler olan klasörü seçin."
                )
            if len(dosya_listesi) < 2:
                raise ValueError(
                    f"Klasörde sadece 1 adet fotoğraf bulundu ('{dosya_listesi[0]}'). "
                    "Birleştirme işlemi için en az 2 kare gereklidir."
                )

            mod = self.ayarlar.get("mod", "akilli")
            ortusme_orani = self.ayarlar.get("ortusme", 20) / 100.0
            max_coz = self.ayarlar.get("max_cozunurluk", False)
            max_genislik = self.ayarlar.get("max_genislik", 960)
            clahe_aktif = self.ayarlar.get("clahe", True)
            isik_aktif = self.ayarlar.get("isik_duzeltme", True)
            guven_esigi = self.ayarlar.get("guven_esigi", 0.6)
            cikti_fmt = self.ayarlar.get("cikti_format", "png").lower()
            ayar = {
                "n_nokta": self.ayarlar.get("sift_nokta", 2000),
                "lowe_orani": self.ayarlar.get("lowe_orani", 0.75),
                "min_inlier": self.ayarlar.get("min_inlier", 6),
                "feather_px": self.ayarlar.get("feather_px", 50),
                "auto_crop": self.ayarlar.get("auto_crop", True),
                "ecc": mod in ("akilli_ecc", "maks_kalite", "optiscan_optimal"),
                "multiband": mod in ("akilli_multiband", "maks_kalite", "optiscan_optimal"),
                "perspektif": mod == "optiscan_optimal",
                "netlik_oncelik": mod == "optiscan_optimal",
            }

            self.log_sinyali.emit(
                f"[OpenCV] {len(dosya_listesi)} kare bulundu. Mod='{mod}', Örtüşme=%{int(ortusme_orani*100)}, "
                f"CLAHE={clahe_aktif}, Işık dengeleme={isik_aktif}"
            )
            self.ilerleme_sinyali.emit(15)

            # Dosya adlarından rXX_cYY koordinatlarını ayıkla
            grid_kalip = re.compile(r"r(\d+)_c(\d+)", re.IGNORECASE)
            izgara_kareleri = {}
            ham_kareler = []
            izgara_uyumlu = True

            for fname in dosya_listesi:
                tam_yol = os.path.join(self.klasor_yolu, fname)
                img = cv2.imread(tam_yol)
                if img is None:
                    raise IOError(f"Görüntü dosyası bozuk veya okunamıyor: '{fname}'")

                if not max_coz and max_genislik > 0 and img.shape[1] > max_genislik:
                    oran = max_genislik / float(img.shape[1])
                    img = cv2.resize(img, (max_genislik, max(1, int(img.shape[0] * oran))), interpolation=cv2.INTER_AREA)

                ham_kareler.append(img)
                m = grid_kalip.search(fname)
                if m:
                    izgara_kareleri[(int(m.group(1)), int(m.group(2)))] = (img, fname)
                else:
                    izgara_uyumlu = False

            self.ilerleme_sinyali.emit(35)

            # 19 Kasım sürümündeki akıllı optik hizalama (Stitcher SCANS, olmazsa kırpmalı ızgara)
            if mod == "serbest":
                sonuc_bgr = self._serbest_birlestir(ham_kareler, isik_aktif)
            elif mod == "akilli_19kasim":
                sonuc_bgr = self._akilli_19kasim_calistir(
                    izgara_kareleri if izgara_uyumlu else {}, ham_kareler, ortusme_orani
                )
            # Listeden klasik OpenCV Stitcher modu seçildiyse
            elif mod.startswith("cv_"):
                sonuc_bgr = self._klasik_stitcher_calistir(
                    mod, izgara_kareleri if izgara_uyumlu and len(izgara_kareleri) >= 2 else None,
                    ham_kareler, guven_esigi, isik_aktif, ayar["auto_crop"]
                )
            # Koordinat etiketi yoksa OpenCV Stitcher'a düş
            elif not izgara_uyumlu or len(izgara_kareleri) < 2:
                self.log_sinyali.emit("[OpenCV Uyarı] Dosyalarda rXX_cYY koordinatı yok; genel panorama birleştiriciye geçiliyor...")
                sonuc_bgr = self._stitcher_yedek_calistir(ham_kareler, guven_esigi)
            else:
                sonuc_bgr = self._izgara_birlestir(izgara_kareleri, mod, ortusme_orani, clahe_aktif, isik_aktif, ayar)

            self.ilerleme_sinyali.emit(88)
            os.makedirs(STITCHED_DIR, exist_ok=True)
            zaman_damga = datetime.now().strftime("%Y%m%d_%H%M%S")
            cikti_yolu = os.path.join(STITCHED_DIR, f"STITCHED_{zaman_damga}.{cikti_fmt}")

            if cikti_fmt == "jpg":
                kayit_ok = cv2.imwrite(cikti_yolu, sonuc_bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
            else:
                kayit_ok = cv2.imwrite(cikti_yolu, sonuc_bgr)

            if not kayit_ok or not os.path.exists(cikti_yolu):
                raise IOError(f"Birleştirilen görsel diske yazılamadı (izin veya disk hatası): {cikti_yolu}")

            sh, sw = sonuc_bgr.shape[:2]
            gecen = time.time() - baslangic
            ozet = f"{len(dosya_listesi)} kare -> {sw}x{sh} px ({(sw*sh)/1e6:.2f} MP) | Süre: {gecen:.2f} sn"
            self.log_sinyali.emit(f"[OpenCV Başarılı] {ozet}")

            rgb = np.ascontiguousarray(cv2.cvtColor(sonuc_bgr, cv2.COLOR_BGR2RGB))
            qt_img = QImage(rgb.data, sw, sh, 3 * sw, QImage.Format.Format_RGB888).copy()
            self.ilerleme_sinyali.emit(100)
            self.birlestirme_bitti.emit(cikti_yolu, qt_img, ozet)

        except Exception as e:
            hata_tipi = type(e).__name__
            detay = f"[{hata_tipi}] {str(e)}"
            self.log_sinyali.emit(f"[OpenCV HATA] {detay}")
            traceback.print_exc()
            self.ilerleme_sinyali.emit(0)
            self.birlestirme_bitti.emit("", QImage(), detay)
