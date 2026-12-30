#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Construye el paquete .deb de Leonor — GNU/Linux Audio Optimizer.
#
# No requiere debhelper ni dpkg-buildpackage: usa dpkg-deb directamente sobre
# un directorio de "staging" (pkgroot) con la estructura estándar de un paquete
# binario Debian.
#
# Uso:
#     ./build_deb.sh [versión] [arquitectura]
#
# El paquete es Python puro (sin binarios compilados), por lo que la arquitectura
# por defecto es "all" (instalable en amd64, arm64 y armhf).  Para un .deb
# etiquetado explícitamente como ARM:  ./build_deb.sh 1.0.0 arm64
#
# Salida: ./dist/leonor_<versión>_<arch>.deb
# ---------------------------------------------------------------------------
set -euo pipefail

VERSION="${1:-1.0.0}"
PKG="leonor"
ARCH="${2:-all}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAGE="$ROOT/pkgroot"
DIST="$ROOT/dist"
DEBIAN="$STAGE/DEBIAN"
APP_DIR="$STAGE/usr/lib/$PKG"

echo "==> Preparando directorio de staging ($VERSION)…"
rm -rf "$STAGE"
mkdir -p "$DEBIAN" "$APP_DIR" "$STAGE/usr/bin" "$STAGE/usr/share/applications"

# --- Copiar el código fuente de la aplicación --------------------------------
echo "==> Copiando código fuente…"
cp -r "$ROOT/core" "$APP_DIR/"
cp -r "$ROOT/ui" "$APP_DIR/"
cp "$ROOT/main.py" "$APP_DIR/"
cp "$ROOT/deepseek_client.py" "$APP_DIR/"

# Eliminar artefactos de compilación para un paquete limpio y ligero.
find "$APP_DIR" -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true
find "$APP_DIR" -type f -name '*.pyc' -delete 2>/dev/null || true

# --- Script lanzador en /usr/bin --------------------------------------------
cat > "$STAGE/usr/bin/$PKG" <<EOF
#!/bin/sh
exec python3 /usr/lib/$PKG/main.py "\$@"
EOF
chmod 755 "$STAGE/usr/bin/$PKG"

# --- Entrada de menú .desktop -----------------------------------------------
cp "$ROOT/debian/leonor.desktop" "$STAGE/usr/share/applications/$PKG.desktop"

# --- Documentación (requisito GPL y buena práctica Debian) ------------------
mkdir -p "$STAGE/usr/share/doc/$PKG"
cp "$ROOT/README.md" "$STAGE/usr/share/doc/$PKG/README.md"
cp "$ROOT/ARCHITECTURE.md" "$STAGE/usr/share/doc/$PKG/ARCHITECTURE.md"
cp "$ROOT/AUTHORS" "$STAGE/usr/share/doc/$PKG/AUTHORS"
cp "$ROOT/LICENSE" "$STAGE/usr/share/doc/$PKG/LICENSE"
cp "$ROOT/debian/copyright" "$STAGE/usr/share/doc/$PKG/copyright"
chmod 644 "$STAGE/usr/share/doc/$PKG/"*

# --- Metadatos del paquete (DEBIAN/) ----------------------------------------
cat > "$DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Architecture: $ARCH
Maintainer: Vicente <vaspeg@pm.me>
Installed-Size: $(du -sk "$STAGE/usr" | cut -f1)
Section: sound
Priority: optional
Depends: python3, python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, pipewire, wireplumber, pipewire-bin, polkitd, pkexec
Recommends: libspa-0.2-jack, python3-openai, polkit-kde-agent-1 | lxpolkit | lxqt-policykit | mate-polkit
Suggests: linux-image-rt-amd64, rtirq-init
Description: GNU/Linux Audio Optimizer
 Aplicación de escritorio ligera (GTK4 + Libadwaita) para músicos e
 ingenieros de sonido en GNU/Linux. Proporciona:
  * Semáforo de estado de optimización del sistema.
  * Optimización reversible con escalado de privilegios vía pkexec.
  * Gestor de software (bloatware y catálogo de audio).
  * Configuración persistente de PipeWire (sample rate y quantum).
  * Enrutador/patchbay visual de PipeWire con escenas.
  * Asistencia inteligente mediante la API de DeepSeek.
EOF

# --- Corrección de permisos --------------------------------------------------
echo "==> Normalizando permisos…"
find "$STAGE" -type d -exec chmod 755 {} \;
find "$STAGE/usr" -type f -exec chmod 644 {} \;
chmod 755 "$STAGE/usr/bin/$PKG"

# --- Construir el .deb -------------------------------------------------------
mkdir -p "$DIST"
OUT="$DIST/${PKG}_${VERSION}_${ARCH}.deb"
echo "==> Construyendo $OUT …"
dpkg-deb --build --root-owner-group "$STAGE" "$OUT"

echo ""
echo "✅ Paquete generado: $OUT"
echo "   Verificar con:  dpkg-deb --info '$OUT'  y  dpkg-deb --contents '$OUT'"

# Limpiar el staging para dejar el árbol de trabajo limpio.
rm -rf "$STAGE"
