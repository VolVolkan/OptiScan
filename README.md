<p align="center"><img src="gorseller/OptiScan_yazili.png" width="260" alt="OptiScan logosu"></p>

# OptiScan

OptiScan, baskılı devre kartlarını USB mikroskopla otomatik tarayan, çekilen kareleri birleştiren ve oluşan görüntüyü yapay zeka ile inceleyen bir masaüstü programıdır.

**Hazırlayanlar:** Volkan TUNCER, Hüseyin Deniz UÇAR
**Danışman:** Prof. Dr. Mustafa YAŞAR
Karabük Üniversitesi, Mekatronik Mühendisliği, Aralık 2026

![Örnek Uzman Analizi çıktısı](gorseller/ornek_analiz.jpg)

*Programın işaretlediği örnek bir analiz çıktısı. Kart görseline test için yapay hatalar eklenmiştir. #1 ve #3 doğru tespit, #2 yanlış alarmdır. Özgün fotoğraf: [smial, Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Supermicro_dual_opteron_server_board_cpu_socket_IMGP7338_wp.jpg), [Free Art License](https://artlibre.org/licence/lal/en/).*

## Klasör içeriği

| Klasör | İçerik |
|---|---|
| `microscope.py`, `mikroskop/` | Python kaynak kodu |
| `arduino/` | Arduino Uno yazılımı |
| `derleme/` | Derleme betikleri ve kütüphane listesi |
| `belgeler/` | Proje Raporu, Kullanım Kılavuzu, Uzman Analizi Test Raporu |
| `gorseller/` | Logolar ve örnek çıktı |

## 1. Hazır programı çalıştırma

`OptiScan.exe` ve `OptiScan-x86_64.AppImage` dosyalarını bu deponun **Releases** bölümünden indirin. Bu yöntemde Python veya kütüphane kurmak gerekmez.

**Windows 10/11 (64 bit)**

1. `OptiScan.exe` dosyasını yazma izni olan bir klasöre kopyalayın ve çift tıklayın.
2. "Windows bilgisayarınızı korudu" uyarısı çıkarsa *Ek bilgi* > *Yine de çalıştır* seçin. Program imzasız olduğu için bu uyarı görülebilir.

**Linux (64 bit)**

```bash
chmod +x OptiScan-x86_64.AppImage
./OptiScan-x86_64.AppImage
```

Açılmazsa FUSE kitaplığını kurun: Ubuntu 24.04 için `sudo apt install libfuse2t64`, 22.04 için `sudo apt install libfuse2`.

## 2. Kaynak koddan çalıştırma

**Gereken:** Python 3.12 (64 bit) ve kurulum sırasında internet bağlantısı.

| Kütüphane | Sürüm | Kullanım amacı |
|---|---|---|
| PyQt6 | 6.12.1 | Arayüz |
| opencv-python | 5.0.0.93 | Kamera ve görüntü birleştirme |
| numpy | 2.5.5 | Görüntü hesapları |
| pyserial | 3.5 | Arduino ile haberleşme |
| cryptography | 50.0.2 | Ayarların ve API anahtarlarının şifrelenmesi |
| google-genai | 3.6.1 | Gemini bağlantısı |
| pillow | 13.0.0 | İkon hazırlama (derleme) |
| pyinstaller | 6.22.3 | Programı paketleme (derleme) |

Hepsi `derleme/gereksinimler.txt` dosyasından tek komutla kurulur. Komutları deponun ana klasöründe çalıştırın.

**Windows (Komut İstemi)**

```bat
py -3.12 -m venv ortam
ortam\Scripts\activate
pip install -r derleme\gereksinimler.txt
python microscope.py
```

**Linux**

```bash
sudo apt install python3-venv
python3 -m venv myenv
myenv/bin/pip install -r derleme/gereksinimler.txt
myenv/bin/python microscope.py
```

Programı yeniden derlemek için `derleme/DERLEME_REHBERI.md` dosyasına bakın.

## 3. Arduino kurulumu

**Donanım:** Arduino Uno, CNC Shield V3, 3 adet DRV8825 sürücü, 3 adet NEMA 17 motor, 12 V adaptör. Bağlantılar Proje Raporu'nda anlatılmıştır.

1. Arduino IDE ile `arduino/Optiscan/Optiscan.ino` dosyasını açın. Ek kütüphane gerekmez.
2. *Araçlar > Kart* menüsünden **Arduino Uno**, *Araçlar > Port* menüsünden kartın portunu seçin.
3. **Yükle** düğmesine basın. Yükleme sırasında OptiScan'in Arduino bağlantısı kapalı olmalıdır.

- **Windows:** CH340 çipli klon kartlarda CH340 sürücüsü gerekebilir.
- **Linux:** Seri port izni için aşağıdaki komutu bir kez çalıştırın, ardından oturumu kapatıp açın.

```bash
sudo usermod -aG dialout $USER
```

## 4. İlk kullanım

1. Önce Arduino'nun USB kablosunu, sonra 12 V adaptörü takın. Kapatırken önce 12 V'u çıkarın.
2. OptiScan'i açın. **Tarama** sekmesinde mikroskobu seçip **Aç**, Arduino portunu seçip **Bağlan** düğmesine basın.
3. Kamerayı kartın başlangıç köşesine getirip **Burayı Sıfırla** düğmesine basın. Sistemde sınır anahtarı olmadığı için bu adım zorunludur.
4. Tarama alanını ve adımı girip taramayı başlatın, ardından kareleri **Birleştirme** sekmesinde birleştirin.
5. Sonucu **Uzman Görüşü** sekmesinde analiz edin.

**Yapay zeka analizi** için internet bağlantısı ve bir API anahtarı gerekir (OpenAI, Anthropic, Gemini, Groq veya OpenRouter). Anahtar **Yapılandırma** penceresinden girilir. Depoda API anahtarı bulunmaz. Tarama ve birleştirme anahtar olmadan çalışır.

**E-posta bildirimi** isteğe bağlıdır. Gmail için "Uygulama Şifresi" gerekir; ayrıntılar Kullanım Kılavuzu'ndadır.

## 5. Sonuçlar ve log kayıtları

Program, verilerini çalıştığı klasörde oluşturduğu `OptiScanDocs` klasörüne yazar. Bu klasöre yazılamıyorsa Windows'ta `%LOCALAPPDATA%\OptiScan`, Linux'ta `~/OptiScan` kullanılır.

| Klasör | İçerik |
|---|---|
| `Results/Microscope_Captures` | Taramada çekilen kareler |
| `Results/OpenCV_Stitched` | Birleştirilmiş görüntüler |
| `Results/Expert_Opinion` | Yapay zeka analiz sonuçları |
| `System/logs` | Log kayıtları |

Her açılışta `system_log_YYYYMMDD_HHMMSS.txt` adıyla yeni bir log dosyası oluşur. Bağlantılar, motor hareketleri, çekilen kareler, birleştirme, analiz, e-posta durumu ve hatalar tarih ve saatle kaydedilir. Bir sorun olduğunda önce bu dosyaya bakın.

## Lisans

Copyright (C) 2026 Volkan TUNCER, Hüseyin Deniz UÇAR

OptiScan'in kaynak kodu ve Arduino yazılımı [GNU Genel Kamu Lisansı v3.0](LICENSE) ile sunulan özgür yazılımdır. Kodu kullanabilir, değiştirebilir ve dağıtabilirsiniz; değiştirilmiş sürümleri dağıtırken kaynak kodunu da aynı lisansla paylaşmanız gerekir. Program hiçbir garanti verilmeden sunulur.

Belgelerdeki ve örnek çıktıdaki üçüncü taraf kart fotoğrafları kendi lisanslarına tabidir. Kaynakları Uzman Analizi Test Raporu'nun sonunda ve örnek görselin altında belirtilmiştir.
