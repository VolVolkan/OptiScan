# OptiScan Derleme Rehberi

Bu rehber, OptiScan programını kaynak koddan **kurulum gerektirmeyen paketlere** dönüştürmeyi anlatır.

| Hedef | Nerede derlenir? | Çalıştırılacak betik | Sonuç |
|---|---|---|---|
| Linux AppImage + .deb | Linux | `derleme/linux_derle.sh` | `cikti/OptiScan-x86_64.AppImage`, `cikti/optiscan_<sürüm>_amd64.deb` |
| Windows .exe | **Windows** | `derleme\windows_derle.bat` | `cikti\OptiScan.exe` |

> PyInstaller programı hangi işletim sisteminde çalışıyorsa o sistem için paket üretir. Bu yüzden **.exe yalnızca Windows'ta**, AppImage/.deb yalnızca Linux'ta derlenebilir.

Gereken Python kütüphaneleri ve sürümleri tek bir dosyada tutulur: **`derleme/gereksinimler.txt`**

| Kütüphane | Ne için? |
|---|---|
| PyQt6 | Arayüz |
| opencv-python | Kamera ve görüntü birleştirme |
| numpy | Görüntü hesapları |
| pyserial | Arduino ile seri haberleşme |
| cryptography | Ayarların ve API anahtarlarının şifrelenmesi |
| google-genai | Gemini yapay zeka bağlantısı |
| pillow | İkon hazırlama (derleme sırasında) |
| pyinstaller | Programı tek pakete dönüştürme |

---

## 1. Linux'ta Derleme (myenv ile)

Derleme her zaman proje klasöründeki **`myenv`** sanal ortamıyla yapılır. Sistemin Python'una hiçbir şey kurulmaz; böylece işletim sistemi bozulmaz ve her derleme aynı kütüphane sürümleriyle yapılır.

### 1.1. Bir kez yapılacak hazırlık

```bash
cd OptiScan

# Sistem araçları (AppImage ve .deb paketlemek için)
sudo apt install python3-venv squashfs-tools fakeroot

# myenv yoksa oluştur (varsa bu satırı atla)
python3 -m venv myenv

# Kütüphaneleri myenv'e kur
myenv/bin/pip install -r derleme/gereksinimler.txt
```

### 1.2. Derleme

```bash
cd OptiScan
./derleme/linux_derle.sh
```

Betik sırasıyla şunları yapar:

0. **Kontrol:** myenv var mı, kütüphaneler eksiksiz mi, `mksquashfs` / `dpkg-deb` / `fakeroot` kurulu mu? Bir şey eksikse ne yazmanız gerektiğini söyleyip durur.
1. **PyInstaller** ile programı derler (`myenv/bin/python -m PyInstaller`).
2. **AppImage** üretir.
3. **.deb** paketi üretir.
4. `cikti/` klasörünün içeriğini listeler.

Süre: yaklaşık 2–4 dakika.

### 1.3. Derlenen paketi deneme

```bash
cd cikti
./OptiScan-x86_64.AppImage                          # doğrudan çalıştır
sudo apt install ./optiscan_<sürüm>_amd64.deb      # veya kur, menüden "OptiScan"
```

Eski tarihli `.deb` dosyaları `cikti/` klasöründe birikir; gerekmeyenleri silebilirsiniz.

---

## 2. Windows'ta Derleme (.exe)

### 2.1. Bir kez yapılacak hazırlık

1. **python.org/downloads** adresinden **Python 3.12** (64-bit, "Windows installer") indirin.
2. Kurulumun ilk ekranında **"Add python.exe to PATH"** kutusunu **mutlaka işaretleyin** → *Install Now*.
3. Kurulumu kontrol etmek için Komut İstemi'ni (cmd) açıp yazın:
   ```bat
   py -3.12 --version
   ```
   `Python 3.12.x` görmelisiniz.
4. Proje klasörünü (`OptiScan`) Windows bilgisayara kopyalayın.
   - `myenv`, `yedekler`, `cikti` ve `tarama_*` klasörlerini **kopyalamanıza gerek yok** (myenv Linux'a özeldir, Windows'ta çalışmaz).
   - Gerekli olanlar: `microscope.py`, `mikroskop/`, `derleme/`.

### 2.2. Derleme

**`derleme\windows_derle.bat`** dosyasına **çift tıklayın.** Betik:

1. Python'u bulur; 3.12 değilse uyarır.
2. Proje klasöründe **`derleme_ortami`** adlı ayrı bir sanal ortam oluşturur (ilk seferde; sistem Python'una dokunmaz).
3. `derleme\gereksinimler.txt` içindeki kütüphaneleri bu ortama kurar (ilk seferde internet gerekir, birkaç dakika sürer).
4. Programı **tek dosya** olarak derler → **`cikti\OptiScan.exe`**.

Pencerede `Tamam: cikti\OptiScan.exe` yazınca bitti demektir. Bir hata olursa pencere kapanmaz; son satırlardaki `[HATA]` mesajını okuyun.

### 2.3. .exe'yi deneme ve dağıtma

- `OptiScan.exe`'yi istediğiniz klasöre koyup çift tıklayın. Program verilerini (`OptiScanDocs`) exe'nin yanına, orası yazılamazsa `%LOCALAPPDATA%\OptiScan` altına kaydeder.
- **"Windows bilgisayarınızı korudu" (SmartScreen)** uyarısı: imzasız programlarda normaldir → *Ek bilgi* → *Yine de çalıştır*.
- **Antivirüs uyarısı:** PyInstaller ile tek dosya yapılmış programlar bazen yanlışlıkla şüpheli işaretlenir. Kendi derlediğiniz dosya için istisna ekleyebilirsiniz.
- **Arduino görünmüyorsa:** klon Uno kartlarda (CH340 çipli) "CH340 driver" kurulmalıdır.

---

## 3. Sık Karşılaşılan Sorunlar

| Sorun | Çözüm |
|---|---|
| Linux: `[HATA] myenv'de eksik kütüphane var` | `myenv/bin/pip install -r derleme/gereksinimler.txt` |
| Linux: `[HATA] 'mksquashfs' yok` | `sudo apt install squashfs-tools fakeroot` |
| Linux: `AppImage runtime bulunamadı` | `derleme/runtime-x86_64` dosyası silinmiş; eski bir `OptiScan.AppImage`'ı proje köküne koyun |
| Windows: `Python bulunamadı` | Python'u "Add python.exe to PATH" işaretli olarak yeniden kurun |
| Windows: `pip install basarisiz` | İnternet bağlantısını kontrol edin; `derleme_ortami` klasörünü silip betiği yeniden çalıştırın |
| Windows: Python 3.13/3.14 ile kütüphane kurulmuyor | Python **3.12** kurun; betik onu tercih eder |
| Derlenen program açılmıyor | Kaynak koddan çalıştırıp hatayı görün: Linux `myenv/bin/python microscope.py`, Windows `derleme_ortami\Scripts\python microscope.py` |

## 4. Kütüphane Sürümünü Güncellemek

1. Linux'ta: `myenv/bin/pip install --upgrade <kütüphane>`
2. Programı kaynak koddan çalıştırıp deneyin: `myenv/bin/python microscope.py`
3. Sorun yoksa yeni sürümü `derleme/gereksinimler.txt` dosyasına yazın (`myenv/bin/pip freeze | grep -i <kütüphane>`).
4. Linux ve Windows paketlerini yeniden derleyin. Windows betiği güncellenmiş listeyi her çalıştırmada kendisi kurar.
