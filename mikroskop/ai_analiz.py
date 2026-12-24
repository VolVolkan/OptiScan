"""Yapay zeka ile PCB arıza analizi thread'i."""
import os
import re
import json
import math
import base64
import socket
import traceback
import http.client
import cv2
from datetime import datetime
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage
from .yollar import EXPERT_DIR
from .ceviriler import HATA_KATEGORILERI


# Kütüphane Kontrolleri
try:
    from google import genai
    from google.genai import types
    GENAI_AVAILABLE = True
except ImportError:
    GENAI_AVAILABLE = False


# =============================================================================
# THREAD SINIFLARI
# =============================================================================
class AIAnalizThread(QThread):
    log_sinyali = pyqtSignal(str); adim_sinyali = pyqtSignal(str); analiz_bitti = pyqtSignal(str, str, QImage, str, list)
    def __init__(self, gorsel_yolu, provider, api_key, model_adi, dil="TR", max_cozunurluk=False):
        super().__init__(); self.gorsel_yolu = gorsel_yolu; self.provider = provider; self.api_key = api_key; self.model_adi = model_adi; self.dil = dil; self.max_cozunurluk = max_cozunurluk; self.iptal_edildi = False; self.aktif_conn = None

    def iptal_et(self):
        self.iptal_edildi = True; conn = self.aktif_conn
        if conn is not None:
            try:
                if conn.sock is not None: conn.sock.shutdown(socket.SHUT_RDWR); conn.sock.close()
            except Exception: pass
            try: conn.close()
            except Exception: pass

    # $ / 1M token (girdi, çıktı); Eylül 2026 liste fiyatları. Önbellek indirimi hesaba katılmaz (üst tahmin).
    OPENAI_FIYAT = {"gpt-6-sol": (2.0, 10.0), "gpt-6-luna": (0.10, 0.50)}

    def _openai_kullanim_logla(self, u):
        g = u.get("prompt_tokens", 0); c = u.get("completion_tokens", 0)
        fiyat = next((f for ad, f in self.OPENAI_FIYAT.items() if self.model_adi.startswith(ad)), None)
        ek = f" ≈ ${(g * fiyat[0] + c * fiyat[1]) / 1e6:.4f}" if fiyat else ""
        self.log_sinyali.emit(f"[OpenAI Usage] {self.model_adi}: input {g} + output {c} tokens{ek}")

    def adim_bildir(self, tr_metin, en_metin): self.adim_sinyali.emit(tr_metin if self.dil == "TR" else en_metin)

    def json_ayikla(self, ham_metin):
        temiz = ham_metin.strip()
        if temiz.startswith("```"): temiz = re.sub(r"^```(?:json)?\s*", "", temiz); temiz = re.sub(r"\s*```$", "", temiz)
        bas = temiz.find("{"); son = temiz.rfind("}")
        if bas != -1 and son != -1: temiz = temiz[bas:son + 1]
        return json.loads(temiz)

    def tek_parca_sorgula(self, parca_bgr, bolge_bilgisi="Full Board"):
        self.adim_bildir(f"[Adım 2/4] '{bolge_bilgisi}' kodlanıyor...", f"[Step 2/4] Encoding '{bolge_bilgisi}' payload...")
        ph, pw = parca_bgr.shape[:2]; _, jpg_buf = cv2.imencode(".jpg", parca_bgr, [cv2.IMWRITE_JPEG_QUALITY, 88]); gorsel_bytes = jpg_buf.tobytes()
        dil_talimati = "Respond strictly in Turkish for 'board_identification', 'board_function', and 'description' fields." if self.dil == "TR" else "Respond strictly in English for 'board_identification', 'board_function', and 'description' fields."

        prompt = (
            f"You are a Senior IPC-A-610 Class 3 Certified Automated Optical Inspection (AOI) & PCB Failure Analysis Engineer. "
            f"Perform a deep, micro-level optical inspection of this microscope image ({bolge_bilgisi}, resolution: {pw}x{ph} pixels).\n\n"
            "IMAGE CONTEXT: This image is usually a MOSAIC stitched from many overlapping USB-microscope frames. "
            "Stitching seams, ghosting/double edges, duplicated or slightly shifted parts along a seam, brightness/color steps between frames, "
            "blurred bands and black borders are IMAGING ARTIFACTS, not PCB defects. Never report them. "
            "A component cut off at the edge of the frame is only cropped, not missing or damaged.\n\n"
            "INSPECTION PROTOCOL:\n"
            "1. BOARD IDENTIFICATION: Identify the circuit board type and its likely function. If uncertain, output 'Bilinmiyor' (Turkish) or 'Unknown' (English). Do NOT guess wildly.\n\n"
            "2. MICRO-DEFECT DETECTION:\n"
            "   - BURNT_COMPONENT: ICs, MOSFETs, resistors, or diodes showing carbonization (blackening), cratering, or severe thermal discoloration.\n"
            "   - CAPACITOR_DEFECT: Electrolytic capacitors with domed/bulging tops, ruptured vents, or dried electrolyte crust. MLCC ceramic capacitors with hairline flex cracks or chipped bodies.\n"
            "   - MISSING_COMPONENT: Unpopulated pads showing ripped copper or fractured solder remnants proving a component was violently sheared off. (Ignore smooth solder domes on intended DNP pads).\n"
            "   - WRONG_POLARITY_PART: Components soldered backwards or inverted (e.g., mismatched pin 1 dot, inverted diode band).\n"
            "   - PHYSICAL_DAMAGE: Melted plastic connectors, physically snapped/bent connector pins, shattered ferrite beads, or crushed SMD components.\n"
            "   - PCB_TRACE_DAMAGE: Severed copper tracks, deep gouges exposing bare copper/fiberglass, or lifted copper pads peeling off the FR4.\n"
            "   - SUBSTRATE_DELAMINATION: The FR4 fiberglass board itself showing internal bubbling, blistering, or layers separating.\n"
            "   - SOLDER_MASK_DEFECT: The colored coating peeling, flaking off, or exhibiting severe scratches that expose copper traces.\n"
            "   - SOLDER_DEFECT: Dull/grainy surfaces (cold joints), solder bridges (shorts between adjacent pins), stress cracks, or de-wetting.\n"
            "   - THT_PIN_DEFECT: Through-hole pins visibly missing solder inside the barrel, pins cut too short, or excessive solder spikes.\n"
            "   - CORROSION_FLUX: White/green powdery residue (water damage/oxidation), rusty component leads, or heavy, sticky uncleaned corrosive flux trapping dirt.\n"
            "   - ALIGNMENT_DEFECT: 'Tombstoning' (SMD component standing vertically), or severe lateral skew/overhang (>25% off the pad).\n"
            "   - FOREIGN_OBJECT: Loose micro solder balls (splatter), metallic shavings bridging contacts, or conductive debris.\n\n"
            "STRICT BOUNDING BOX & PRECISION RULES:\n"
            "   - Return normalized coordinates [ymin, xmin, ymax, xmax] scaled 0 to 1000 relative to THIS frame.\n"
            "   - Wrap ONLY the exact defective component or local joint tightly. Never draw large boxes over healthy sections.\n"
            "   - Do NOT flag normal silkscreen text, intact test points, or light reflections on glossy solder as defects.\n"
            "   - Report ONLY defects you can actually see. If focus or resolution is not enough to confirm a suspected defect, do not report it.\n"
            "   - 'category' MUST be exactly one of the 13 codes listed above (e.g., SOLDER_DEFECT), nothing else.\n"
            "   - In 'description', specify the component designator if visible (e.g., C14, U3, R8), the exact physical symptom observed, and its electrical failure risk.\n"
            "   - If the board passes IPC visual inspection with no verifiable defects, return an empty 'defects' list [].\n\n"
            "Return ONLY valid JSON matching this exact schema (no markdown, no extra commentary):\n"
            '{"board_identification": "...", "board_function": "...", "defects": [{"category": "BURNT_COMPONENT", "box_2d": [ymin, xmin, ymax, xmax], "description": "..."}]}\n'
            f"{dil_talimati}"
        )

        b64_img = base64.b64encode(gorsel_bytes).decode("utf-8")

        if self.provider == "anthropic":
            payload = json.dumps({"model": self.model_adi, "max_tokens": 2048, "messages": [{"role": "user", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64_img}}, {"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}}]}]}).encode("utf-8")
            headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
            self.adim_bildir(f"[Adım 3/4] Anthropic Claude ({self.model_adi})'a gönderildi...", f"[Step 3/4] Sent to Anthropic Claude ({self.model_adi})...")
            conn = http.client.HTTPSConnection("api.anthropic.com", timeout=45); self.aktif_conn = conn
            try:
                conn.request("POST", "/v1/messages", body=payload, headers=headers); resp = conn.getresponse()
                if resp.status >= 400: raise RuntimeError(f"Anthropic HTTP {resp.status}: {resp.read().decode('utf-8', errors='ignore')}")
                veri = json.loads(resp.read().decode("utf-8", errors="ignore"))
                return self.json_ayikla(veri["content"][0]["text"])
            finally: conn.close(); self.aktif_conn = None

        elif self.provider == "openai":
            govde = {"model": self.model_adi, "temperature": 0.2, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}}]}]}
            headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
            self.adim_bildir(f"[Adım 3/4] OpenAI ({self.model_adi})'a gönderildi...", f"[Step 3/4] Sent to OpenAI ({self.model_adi})...")
            for _ in range(2):
                # Sol gibi büyük modeller 45 sn'den uzun düşünebilir; erken kesilen istek yine de ücretlendirilebilir.
                conn = http.client.HTTPSConnection("api.openai.com", timeout=180); self.aktif_conn = conn
                try:
                    conn.request("POST", "/v1/chat/completions", body=json.dumps(govde).encode("utf-8"), headers=headers); resp = conn.getresponse(); ham = resp.read().decode("utf-8", errors="ignore")
                finally: conn.close(); self.aktif_conn = None
                if resp.status == 400 and "temperature" in govde and "temperature" in ham:
                    # Bazı modeller temperature kabul etmez; 400 hatası ücretlendirilmez, parametresiz tekrar dene.
                    govde.pop("temperature"); self.log_sinyali.emit("[OpenAI] Model does not accept 'temperature'; retrying without it..."); continue
                if resp.status >= 400:
                    try: mesaj = json.loads(ham)["error"]["message"]
                    except Exception: mesaj = ham[:300]
                    raise RuntimeError(f"OpenAI HTTP {resp.status}: {mesaj}")
                cevap = json.loads(ham); self._openai_kullanim_logla(cevap.get("usage") or {})
                return self.json_ayikla(cevap["choices"][0]["message"]["content"])

        elif self.provider == "groq":
            payload = json.dumps({"model": self.model_adi, "temperature": 0.2, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}}]}]}).encode("utf-8")
            headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
            self.adim_bildir(f"[Adım 3/4] Groq ({self.model_adi})'a gönderildi...", f"[Step 3/4] Sent to Groq ({self.model_adi})...")
            conn = http.client.HTTPSConnection("api.groq.com", timeout=35); self.aktif_conn = conn
            try:
                conn.request("POST", "/openai/v1/chat/completions", body=payload, headers=headers); resp = conn.getresponse()
                if resp.status >= 400: raise RuntimeError(f"Groq HTTP {resp.status}")
                return self.json_ayikla(json.loads(resp.read().decode("utf-8", errors="ignore"))["choices"][0]["message"]["content"])
            finally: conn.close(); self.aktif_conn = None

        elif self.provider == "openrouter":
            payload = json.dumps({"model": self.model_adi, "temperature": 0.2, "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}}]}]}).encode("utf-8")
            headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json", "HTTP-Referer": "[https://github.com](https://github.com)", "X-Title": "AOI Scanner"}
            self.adim_bildir(f"[Adım 3/4] OpenRouter ({self.model_adi})'a gönderildi...", f"[Step 3/4] Sent to OpenRouter ({self.model_adi})...")
            conn = http.client.HTTPSConnection("openrouter.ai", timeout=35); self.aktif_conn = conn
            try:
                conn.request("POST", "/api/v1/chat/completions", body=payload, headers=headers); resp = conn.getresponse()
                if resp.status >= 400: raise RuntimeError(f"OpenRouter HTTP {resp.status}")
                return self.json_ayikla(json.loads(resp.read().decode("utf-8", errors="ignore"))["choices"][0]["message"]["content"])
            finally: conn.close(); self.aktif_conn = None

        else:
            if not GENAI_AVAILABLE: raise RuntimeError("'google-genai' package not installed.")
            self.adim_bildir(f"[Adım 3/4] Google Gemini ({self.model_adi})'a gönderildi...", f"[Step 3/4] Sent to Google Gemini ({self.model_adi})...")
            kategoriler_listesi = list(HATA_KATEGORILERI.keys())
            sema = {"type": "OBJECT", "properties": {"board_identification": {"type": "STRING"}, "board_function": {"type": "STRING"}, "defects": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"category": {"type": "STRING", "enum": kategoriler_listesi}, "box_2d": {"type": "ARRAY", "items": {"type": "INTEGER"}}, "description": {"type": "STRING"}}, "required": ["category", "box_2d", "description"]}}}, "required": ["board_identification", "board_function", "defects"]}
            client = genai.Client(api_key=self.api_key)
            response = client.models.generate_content(model=self.model_adi, contents=[types.Part.from_bytes(data=gorsel_bytes, mime_type="image/jpeg"), prompt], config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=sema, temperature=0.2))
            return self.json_ayikla(response.text)

    def run(self):
        if not self.api_key:
            self.log_sinyali.emit(f"[Expert Opinion Error] API key for '{self.provider}' is missing!")
            self.analiz_bitti.emit("", "", QImage(), f"Hata: {self.provider.upper()} API Anahtarı eksik!", []); return
        try:
            self.adim_bildir("[Adım 1/4] Görsel diskten okunuyor...", "[Step 1/4] Reading image from disk...")
            img = cv2.imread(self.gorsel_yolu)
            if img is None: self.analiz_bitti.emit("", "", QImage(), "Görsel okunamadı", []); return

            h, w, _ = img.shape; tum_hatalar = []; kart_kimlik = "Bilinmiyor" if self.dil == "TR" else "Unknown"; kart_islev = "Bilinmiyor" if self.dil == "TR" else "Unknown"
            if self.max_cozunurluk and max(w, h) > 1600:
                tile_boyut = 1400; cols = math.ceil(w / tile_boyut); rows = math.ceil(h / tile_boyut); toplam_parca = rows * cols
                self.log_sinyali.emit(f"[Expert Opinion - MAX RES] Splitting {w}x{h} px image into {toplam_parca} native tiles...")
                if not self.iptal_edildi:
                    oran = 1200.0 / float(max(w, h)); genel_img = cv2.resize(img, (int(w * oran), int(h * oran)), interpolation=cv2.INTER_AREA)
                    genel_veri = self.tek_parca_sorgula(genel_img, "Genel Bakış / Overview")
                    kart_kimlik = genel_veri.get("board_identification", kart_kimlik); kart_islev = genel_veri.get("board_function", kart_islev)

                parca_no = 0
                for r in range(rows):
                    for c in range(cols):
                        if self.iptal_edildi: self.analiz_bitti.emit("", "", QImage(), "Analiz iptal edildi.", []); return
                        parca_no += 1; x0 = c * tile_boyut; y0 = r * tile_boyut; x1 = min(w, x0 + tile_boyut); y1 = min(h, y0 + tile_boyut)
                        parca = img[y0:y1, x0:x1]; pw, ph = x1 - x0, y1 - y0
                        veri = self.tek_parca_sorgula(parca, f"Parça / Tile {parca_no}/{toplam_parca}")
                        if kart_kimlik in ("Bilinmiyor", "Unknown") and veri.get("board_identification") not in ("Bilinmiyor", "Unknown", ""):
                            kart_kimlik = veri.get("board_identification"); kart_islev = veri.get("board_function", kart_islev)
                        for d in veri.get("defects", []):
                            kutu = d.get("box_2d", [])
                            if len(kutu) == 4:
                                ymin, xmin, ymax, xmax = kutu
                                tum_hatalar.append({"category": d.get("category", "FOREIGN_OBJECT"), "pixel_box": (x0 + int((xmin / 1000.0) * pw), y0 + int((ymin / 1000.0) * ph), x0 + int((xmax / 1000.0) * pw), y0 + int((ymax / 1000.0) * ph)), "description": d.get("description", "")})
            else:
                max_kenar = 1500
                if max(w, h) > max_kenar: oran = max_kenar / float(max(w, h)); gonderim_img = cv2.resize(img, (int(w * oran), int(h * oran)), interpolation=cv2.INTER_AREA)
                else: gonderim_img = img.copy()

                veri = self.tek_parca_sorgula(gonderim_img, "Tüm Kart / Full Board")
                if self.iptal_edildi: self.analiz_bitti.emit("", "", QImage(), "Analiz iptal edildi.", []); return
                kart_kimlik = veri.get("board_identification", kart_kimlik); kart_islev = veri.get("board_function", kart_islev)
                for d in veri.get("defects", []):
                    kutu = d.get("box_2d", [])
                    if len(kutu) == 4:
                        ymin, xmin, ymax, xmax = kutu
                        tum_hatalar.append({"category": d.get("category", "FOREIGN_OBJECT"), "pixel_box": (max(0, int((xmin / 1000.0) * w)), max(0, int((ymin / 1000.0) * h)), min(w - 1, int((xmax / 1000.0) * w)), min(h - 1, int((ymax / 1000.0) * h))), "description": d.get("description", "")})

            self.adim_bildir("[Adım 4/4] Sonuçlar işleniyor...", "[Step 4/4] Processing results...")
            cizili_img = img.copy(); kalinlik = max(2, int(min(w, h) / 350)); font_olcek = max(0.55, min(w, h) / 1400.0)

            for idx, hata in enumerate(tum_hatalar, start=1):
                kat = hata["category"]; x1, y1, x2, y2 = hata["pixel_box"]; renk = HATA_KATEGORILERI.get(kat, HATA_KATEGORILERI["FOREIGN_OBJECT"])["bgr"]
                cv2.rectangle(cizili_img, (x1, y1), (x2, y2), renk, kalinlik); etiket = f"#{idx} {kat}"
                (tw, th), _ = cv2.getTextSize(etiket, cv2.FONT_HERSHEY_SIMPLEX, font_olcek, max(1, kalinlik - 1))
                cv2.rectangle(cizili_img, (x1, max(0, y1 - th - 8)), (x1 + tw + 8, y1), renk, -1)
                cv2.putText(cizili_img, etiket, (x1 + 4, max(th + 2, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, font_olcek, (0, 0, 0), max(1, kalinlik - 1), cv2.LINE_AA)

            cizili_img = self.lejant_ciz(cizili_img); zaman_damga = datetime.now().strftime('%Y%m%d_%H%M%S')
            sonuc_klasoru = os.path.join(EXPERT_DIR, f"Analiz_{zaman_damga}" if self.dil == "TR" else f"Analysis_{zaman_damga}"); os.makedirs(sonuc_klasoru, exist_ok=True)
            cikti_img_yol = os.path.join(sonuc_klasoru, f"isaretli_gorsel_{zaman_damga}.png" if self.dil == "TR" else f"annotated_image_{zaman_damga}.png")
            cikti_txt_yol = os.path.join(sonuc_klasoru, f"uzman_gorusu_raporu_{zaman_damga}.txt" if self.dil == "TR" else f"expert_opinion_report_{zaman_damga}.txt")
            cv2.imwrite(cikti_img_yol, cizili_img)

            kart_ozeti = f"Kart Tipi: {kart_kimlik}\nTahmini İşlev: {kart_islev}" if self.dil == "TR" else f"Board Type: {kart_kimlik}\nEstimated Function: {kart_islev}"
            self.raporu_txtye_kaydet(cikti_txt_yol, w, h, kart_kimlik, kart_islev, tum_hatalar)
            self.log_sinyali.emit(f"[Expert Opinion] Saved inside folder -> {sonuc_klasoru}")

            rgb = cv2.cvtColor(cizili_img, cv2.COLOR_BGR2RGB); qt_img = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
            self.analiz_bitti.emit(cikti_img_yol, cikti_txt_yol, qt_img, kart_ozeti, tum_hatalar)
        except Exception as e:
            if self.iptal_edildi: self.analiz_bitti.emit("", "", QImage(), "Analiz iptal edildi." if self.dil == "TR" else "Analysis cancelled.", [])
            else: self.log_sinyali.emit(f"[Expert Opinion Error]: {e}"); traceback.print_exc(); self.analiz_bitti.emit("", "", QImage(), f"API Hatası / Error: {e}", [])

    def raporu_txtye_kaydet(self, txt_yolu, w, h, kart_kimlik, kart_islev, hatalar):
        try:
            tr_mi = (self.dil == "TR")
            with open(txt_yolu, "w", encoding="utf-8") as f:
                f.write("====================================================================\n")
                f.write("2D OTONOM MİKROSKOP - UZMAN GÖRÜŞÜ & PCB İNCELEME RAPORU\n" if tr_mi else "2D AUTONOMOUS MICROSCOPE - EXPERT OPINION & PCB INSPECTION REPORT\n")
                f.write("====================================================================\n")
                f.write(f"{'Tarih / Saat' if tr_mi else 'Date / Time':<20}: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"{'Kaynak Görsel' if tr_mi else 'Source Image':<20}: {self.gorsel_yolu}\n")
                f.write(f"{'Görsel Çözünürlüğü' if tr_mi else 'Image Resolution':<20}: {w} x {h} px ({(w * h) / 1_000_000:.2f} MP)\n")
                f.write(f"{'Kart Tipi' if tr_mi else 'Board Type':<20}: {kart_kimlik}\n")
                f.write(f"{'Tahmini İşlev' if tr_mi else 'Estimated Function':<20}: {kart_islev}\n")
                f.write("--------------------------------------------------------------------\n")
                if not hatalar: f.write("Görselde belirgin bir arıza tespit edilmedi.\n" if tr_mi else "No obvious physical defects detected.\n")
                else:
                    for idx, h_item in enumerate(hatalar, start=1):
                        kat = h_item["category"]; kat_ad = HATA_KATEGORILERI.get(kat, HATA_KATEGORILERI["FOREIGN_OBJECT"])[self.dil]
                        x1, y1, x2, y2 = h_item["pixel_box"]; aciklama = h_item["description"]
                        f.write(f"#{idx} [{kat_ad}] ({'Koordinatlar' if tr_mi else 'Coords'}: x={x1}..{x2}, y={y1}..{y2})\n    {aciklama}\n\n")
                f.write("====================================================================\n")
        except: pass

    def lejant_ciz(self, img):
        h, w, _ = img.shape; olcek = max(0.5, min(w, h) / 1500.0); satir_yukseklik = int(28 * olcek) + 6
        kutu_w = int(340 * olcek) + 20; kutu_h = satir_yukseklik * len(HATA_KATEGORILERI) + 16
        if w < kutu_w + 20 or h < kutu_h + 20: return img

        overlay = img.copy()
        cv2.rectangle(overlay, (12, 12), (12 + kutu_w, 12 + kutu_h), (20, 20, 20), -1)
        cv2.addWeighted(overlay, 0.72, img, 0.28, 0, img)
        cv2.rectangle(img, (12, 12), (12 + kutu_w, 12 + kutu_h), (180, 180, 180), 1)
        y_imlec = 12 + int(satir_yukseklik * 0.75)
        for kat, bilgi in HATA_KATEGORILERI.items():
            renk = bilgi["bgr"]; metin = bilgi["TR"] if self.dil == "TR" else bilgi["EN"]
            cv2.rectangle(img, (22, y_imlec - int(14 * olcek)), (22 + int(18 * olcek), y_imlec + 2), renk, -1)
            cv2.putText(img, metin, (28 + int(22 * olcek), y_imlec), cv2.FONT_HERSHEY_SIMPLEX, olcek, (245, 245, 245), 1, cv2.LINE_AA)
            y_imlec += satir_yukseklik
        return img
