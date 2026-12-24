"""Otomatik devam: tarama → birleştirme → tek birleşik e-posta (ana pencere mixin'i).
Yapay zeka analizi zincirde otomatik başlatılmaz (API kredisi); kullanıcı elle başlatır.

Zincir taramanın BAŞLAT anında "Otomatik devam" kutusu işaretliyse kurulur (self.oto).
Her adım hatasız biterse bir sonraki başlar. Adımlar bu sırada kendi ayrı maillerini atmaz;
rapor_maili_gonder() çağrıları zincire kaydedilir ve zincir sonunda (başarı veya hata) tek mail gönderilir.
Kullanıcı STOP / analiz iptali ile durdurursa zincir sessizce biter (kullanıcı başındadır, mail atılmaz).
"""
import os
from datetime import datetime

ADIM_ADLARI = {"tarama": ("Tarama", "Scan"), "birlestirme": ("Görüntü Birleştirme", "Image Stitching"), "ai": ("Yapay Zeka Analizi", "AI Analysis")}


class OtoZincirMixin:

    def _tr(self): return self.dil == "TR"

    def oto_aktif(self, asama=None):
        o = getattr(self, "oto", None)
        return bool(o) and (asama is None or o["asama"] == asama)

    def oto_baslat(self):
        """BAŞLAT'ta çağrılır. Kutu işaretliyse zinciri kurar; mail gönderilemeyecekse önceden uyarır."""
        self.oto = None
        if not self.chk_oto_devam.isChecked(): return
        self.oto = {"asama": "tarama", "adimlar": [], "baslangic": datetime.now()}
        alici = self.txt_alici_mail.text().strip()
        if "@" not in alici: self.bildirim(self.t("toast_oto_no_to"), "uyari", sure_ms=8000)
        elif not self._gonderen_ayarli_mi(): self.bildirim(self.t("toast_oto_no_sender"), "uyari", sure_ms=8000)
        self.log_ekle("[Auto] Auto-continue enabled: scan → stitch → single email (AI analysis is started manually).")

    def oto_adim_kaydet(self, kaynak, basarili, baslik, detay, ekler=None):
        """Bir adımın sonucunu zincire yazar. Hata varsa zinciri bitirip birleşik maili gönderir."""
        if not self.oto_aktif(): return
        self.oto["adimlar"].append({"kaynak": kaynak, "basarili": basarili, "baslik": baslik, "detay": detay,
                                    "ekler": [e for e in (ekler or []) if e], "zaman": datetime.now()})
        if not basarili: self.oto_bitir(basarili=False)

    def oto_asamaya_gec(self, asama):
        if self.oto_aktif(): self.oto["asama"] = asama; self.log_ekle(f"[Auto] Next step: {asama}")

    def oto_iptal(self, sebep):
        """Kullanıcı durdurdu: zincir mail atılmadan biter."""
        if not self.oto_aktif(): return
        self.oto = None; self.log_ekle(f"[Auto] Auto-continue stopped: {sebep}")
        self.bildirim(self.t("toast_oto_cancelled"), "bilgi")

    def oto_bitir(self, basarili, ek_not=""):
        o = self.oto; self.oto = None
        if not o: return
        tr = self._tr(); sure = datetime.now() - o["baslangic"]
        dk, sn = divmod(int(sure.total_seconds()), 60)
        yapilan = [ADIM_ADLARI[a["kaynak"]][0 if tr else 1] for a in o["adimlar"] if a["basarili"]]
        hatali = next((a for a in o["adimlar"] if not a["basarili"]), None)

        bolumler = []
        for i, a in enumerate(o["adimlar"], 1):
            ad = ADIM_ADLARI[a["kaynak"]][0 if tr else 1]
            durum = ("✅ BAŞARILI" if tr else "✅ SUCCESS") if a["basarili"] else ("❌ BAŞARISIZ" if tr else "❌ FAILED")
            bolumler.append(f"{i}) {ad} — {durum}\n{'-' * 50}\n{a['detay'].strip()}\n")
        if ek_not: bolumler.append(ek_not)
        ozet = (f"{'Toplam süre' if tr else 'Total time'}: {dk} {'dk' if tr else 'min'} {sn} {'sn' if tr else 's'}\n"
                f"{'Tamamlanan adımlar' if tr else 'Completed steps'}: {', '.join(yapilan) if yapilan else '-'}\n\n")
        detay = ozet + "\n".join(bolumler)

        if basarili and not ek_not: baslik = "Tarama + Birleştirme + Analiz Tamamlandı" if tr else "Scan + Stitching + Analysis Completed"
        elif basarili: baslik = "Tarama + Birleştirme Tamamlandı (analiz yapılmadı)" if tr else "Scan + Stitching Completed (no analysis)"
        else:
            ad = ADIM_ADLARI[hatali["kaynak"]][0 if tr else 1] if hatali else "?"
            baslik = f"{ad} adımında durdu" if tr else f"Stopped at step: {ad}"

        # Ekler: önce küçük olanlar (işaretli analiz görseli, metin rapor), en sona büyük birleşik görsel.
        # Toplam 20 MB sınırını aşan ek, gönderici tarafından atlanır ve log'a yazılır.
        ekler = []
        for kaynak in ("ai", "birlestirme", "tarama"):
            for a in o["adimlar"]:
                if a["kaynak"] == kaynak:
                    ekler += [e for e in a["ekler"] if e not in ekler and os.path.exists(e)]

        self.log_ekle(f"[Auto] Chain finished ({'OK' if basarili else 'FAILED'}). Sending one combined report email.")
        self.bildirim(self.t("toast_oto_done") if basarili else self.t("toast_oto_failed").format(a=baslik), "basari" if basarili else "hata", sure_ms=8000)
        alici = self.txt_alici_mail.text().strip()
        if "@" not in alici: self.log_ekle("[Mail Warning] Auto-continue: no valid recipient; combined report not sent."); return
        self.rapor_maili_gonder(basarili_mi=basarili, baslik_ozeti=baslik, detay_metni=detay, ek_dosya=ekler, kaynak="oto", zorla=True)
