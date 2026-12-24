#!/usr/bin/env bash
# ============================================================
#  OptiScan - Linux derleme: AppImage + .deb
#  Kullanım:  ./derleme/linux_derle.sh     (yalnız AppImage için: DEB=0 ./derleme/linux_derle.sh)
#  Gereken: myenv (derleme/gereksinimler.txt kurulu), mksquashfs, dpkg-deb, fakeroot
#  Ayrıntı: derleme/DERLEME_REHBERI.md
#  AppImage başlatıcısı (runtime) proje kökünde bir OptiScan.AppImage varsa ondan
#  alınır; o dosya yoksa derleme/runtime-x86_64 dosyası kullanılır.
#  Sonuçlar: cikti/OptiScan-x86_64.AppImage ve cikti/optiscan_<sürüm>_amd64.deb
# ============================================================
set -euo pipefail
PROJE="$(cd "$(dirname "$0")/.." && pwd)"
DERLEME="$PROJE/derleme"
IS="$(mktemp -d)"; trap 'rm -rf "$IS"' EXIT
CIKTI="$PROJE/cikti"; mkdir -p "$CIKTI"
SURUM="1.0.$(date +%Y%m%d)"
PY="$PROJE/myenv/bin/python"

echo "[0/4] Derleme ortamı kontrol ediliyor (myenv)..."
if [ ! -x "$PY" ]; then
    echo "[HATA] myenv bulunamadı. Önce oluşturun:"
    echo "  python3 -m venv myenv && myenv/bin/pip install -r derleme/gereksinimler.txt"; exit 1
fi
if ! "$PY" -c "import PyQt6, cv2, numpy, serial, cryptography, google.genai, PIL, PyInstaller" 2>/dev/null; then
    echo "[HATA] myenv'de eksik kütüphane var. Kurmak için:"
    echo "  myenv/bin/pip install -r derleme/gereksinimler.txt"; exit 1
fi
for arac in mksquashfs dpkg-deb fakeroot; do
    command -v "$arac" >/dev/null || { echo "[HATA] '$arac' yok. Kurmak için: sudo apt install squashfs-tools dpkg fakeroot"; exit 1; }
done
echo "      Python: $("$PY" --version), PyInstaller: $("$PY" -m PyInstaller --version)"

# Pencere ikonu (sol üst) için 256px png; pakete gömülür ve AppImage/.deb'de kullanılır
"$PY" -c "from PIL import Image; Image.open('$DERLEME/OptiScan.png').resize((256,256), Image.LANCZOS).save('$IS/OptiScan.png')"
cp "$IS/OptiScan.png" "$IS/OptiScan_256.png"

echo "[1/4] PyInstaller ile derleniyor..."
"$PY" -m PyInstaller --noconfirm --windowed --name OptiScan \
    --workpath "$IS/build" --distpath "$IS/dist" --specpath "$IS" \
    --collect-submodules google.genai --hidden-import serial.tools.list_ports \
    --add-data "$IS/OptiScan.png:." \
    "$PROJE/microscope.py" > "$IS/pyinstaller.log" 2>&1 || { tail -20 "$IS/pyinstaller.log"; exit 1; }

MASAUSTU='[Desktop Entry]
Name=OptiScan
GenericName=2D Mikroskop Tarayıcı
Comment=Otonom 2D mikroskop tarama, görüntü birleştirme ve yapay zeka PCB analizi
Exec=@EXEC@
Icon=@ICON@
Type=Application
Categories=Science;Utility;
Terminal=false
StartupWMClass=OptiScan'

echo "[2/4] AppImage hazırlanıyor..."
AD="$IS/OptiScan.AppDir"; mkdir -p "$AD/usr/lib" "$AD/usr/share/icons/hicolor/256x256/apps"
cp -a "$IS/dist/OptiScan" "$AD/usr/lib/OptiScan"
printf '#!/bin/sh\nHERE="$(dirname "$(readlink -f "$0")")"\nexec "$HERE/usr/lib/OptiScan/OptiScan" "$@"\n' > "$AD/AppRun"; chmod +x "$AD/AppRun"
echo "$MASAUSTU" | sed 's/@EXEC@/OptiScan/; s/@ICON@/OptiScan/' > "$AD/OptiScan.desktop"
cp "$IS/OptiScan_256.png" "$AD/OptiScan.png"; cp "$IS/OptiScan_256.png" "$AD/usr/share/icons/hicolor/256x256/apps/OptiScan.png"; ln -sf OptiScan.png "$AD/.DirIcon"
if [ -f "$PROJE/OptiScan.AppImage" ]; then
    OFS=$("$PROJE/OptiScan.AppImage" --appimage-offset); head -c "$OFS" "$PROJE/OptiScan.AppImage" > "$IS/runtime"
    cp "$IS/runtime" "$DERLEME/runtime-x86_64"   # sonraki derlemeler için sakla
elif [ -f "$DERLEME/runtime-x86_64" ]; then
    cp "$DERLEME/runtime-x86_64" "$IS/runtime"
else
    echo "[HATA] AppImage runtime bulunamadı (OptiScan.AppImage veya derleme/runtime-x86_64)"; exit 1
fi
mksquashfs "$AD" "$IS/fs.squashfs" -root-owned -noappend -comp zstd -b 131072 -quiet > /dev/null
cat "$IS/runtime" "$IS/fs.squashfs" > "$CIKTI/OptiScan-x86_64.AppImage"; chmod +x "$CIKTI/OptiScan-x86_64.AppImage"

if [ "${DEB:-1}" = 0 ]; then echo "[3/4] .deb atlandı (DEB=0)"; echo "[4/4] Bitti:"; ls -lh "$CIKTI"; exit 0; fi
echo "[3/4] .deb hazırlanıyor..."
D="$IS/deb/optiscan"; mkdir -p "$D/DEBIAN" "$D/opt" "$D/usr/bin" "$D/usr/share/applications" "$D/usr/share/icons/hicolor/256x256/apps"
cp -a "$IS/dist/OptiScan" "$D/opt/optiscan"; ln -s /opt/optiscan/OptiScan "$D/usr/bin/optiscan"
echo "$MASAUSTU" | sed 's/@EXEC@/optiscan/; s/@ICON@/optiscan/' > "$D/usr/share/applications/OptiScan.desktop"
cp "$IS/OptiScan_256.png" "$D/usr/share/icons/hicolor/256x256/apps/optiscan.png"
BOYUT=$(du -sk "$D/opt" "$D/usr" | awk '{s+=$1} END {print s}')
cat > "$D/DEBIAN/control" <<EOF
Package: optiscan
Version: $SURUM
Section: science
Priority: optional
Architecture: amd64
Installed-Size: $BOYUT
Depends: libgl1, libegl1, libfontconfig1, libxkbcommon0, libdbus-1-3
Maintainer: OptiScan <optiscan@localhost>
Description: OptiScan - Otonom 2D mikroskop tarayici
 Arduino kontrollu XY tabla ile USB mikroskop goruntusu tarar,
 OpenCV ile birlestirir ve yapay zeka ile PCB ariza analizi yapar.
 Veriler ~/OptiScan/OptiScanDocs klasorune kaydedilir.
EOF
cat > "$D/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -f /usr/share/icons/hicolor || true
echo "OptiScan kuruldu. Arduino'ya erisim icin kullanicinizin 'dialout' grubunda olmasi gerekir:"
echo "  sudo usermod -aG dialout \$USER   (sonra oturumu kapatip acin)"
exit 0
EOF
chmod 755 "$D/DEBIAN/postinst"; chmod -R go-w "$D"
fakeroot dpkg-deb --build --root-owner-group -Zxz "$D" "$CIKTI/optiscan_${SURUM}_amd64.deb" > /dev/null

echo "[4/4] Bitti:"
ls -lh "$CIKTI"
