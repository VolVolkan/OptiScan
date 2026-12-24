"""OptiScan — 2D Otonom Mikroskop Tarayıcı - başlatıcı.

Programın kodu mikroskop/ klasöründe:
  uygulama.py          giriş noktası (main)
  ana_pencere.py       ana pencere ve sekmeler
  bildirim.py          sağ alt bildirimler + hata yakalama
  mail_paneli.py       sekmelerdeki mail paneli
  eposta.py            mail gönderme thread'i
  arduino.py           Arduino seri haberleşme
  kamera.py            USB mikroskop kamerası
  birlestirme.py       OpenCV görüntü birleştirme
  ai_analiz.py         yapay zeka arıza analizi
  ayarlar_penceresi.py Yapılandırma penceresi
  ceviriler.py         TR / EN metinler
  stiller.py           koyu / açık tema
  yollar.py            klasör ve dosya yolları
  guvenlik.py          şifreleme
"""
from mikroskop.uygulama import main

if __name__ == "__main__":
    main()
