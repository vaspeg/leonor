#!/bin/sh
# ---------------------------------------------------------------------------
# Script privilegiado de optimización de audio en tiempo real.
#
# Se ejecuta UNA sola vez mediante pkexec (un único diálogo de contraseña) y
# realiza, de forma idempotente, todas las operaciones que requieren root:
#
#   1. Añade el usuario indicado a los grupos `audio` y `pipewire`.
#   2. Escribe /etc/security/limits.d/99-pro-audio.conf (rtprio/memlock/nice).
#   3. Añade `threadirqs` y `preempt=full` a GRUB_CMDLINE_LINUX_DEFAULT y
#      regenera la configuración de GRUB. NOTA: NO se fuerza el gobernador de
#      CPU; el perfil de energía se gestiona a demanda desde la app (KDE/GNOME).
#   4. Escribe /etc/sysctl.d/99-pro-audio.conf (swappiness/inotify).
#   5. Crea la regla udev de /etc/udev/rules.d/99-cpu-dma-latency.rules.
#   6. Prioriza las IRQ de audio (USB/onboard, equivalente a rtirq): instala un
#      script helper y un servicio systemd que asigna chrt -f a los hilos IRQ
#      de audio al arrancar, de forma idempotente y reversible.
#
# Uso:   optimize.sh <usuario>
#
# Seguridad: se invoca con la ruta completa de los binarios para no depender
# del PATH restringido de pkexec. No guarda contraseñas. Es idempotente.
# ---------------------------------------------------------------------------
set -u

USERNAME="${1:-}"

# Rutas absolutas de los binarios (evita el problema del PATH seguro de pkexec).
USERMOD=/usr/sbin/usermod
MKDIR=/usr/bin/mkdir
TEE=/usr/bin/tee
CAT=/usr/bin/cat
UPDATE_GRUB=/usr/sbin/update-grub
SYSCTL=/usr/sbin/sysctl
UDEVADM=/usr/bin/udevadm
SYSTEMCTL=/usr/bin/systemctl
CHRT=/usr/bin/chrt

LIMITS_FILE=/etc/security/limits.d/99-pro-audio.conf
SYSTEMD_USER_CONF_DIR=/etc/systemd/user.conf.d
SYSTEMD_USER_CONF=$SYSTEMD_USER_CONF_DIR/99-leonor-limits.conf
SYSCTL_FILE=/etc/sysctl.d/99-pro-audio.conf
UDEV_FILE=/etc/udev/rules.d/99-cpu-dma-latency.rules
GRUB_FILE=/etc/default/grub
IRQ_HELPER=/usr/local/sbin/pro-audio-irq-prio
IRQ_SERVICE=/etc/systemd/system/pro-audio-irq-prio.service
IRQ_MARKER=/etc/pro-audio-irq.conf
JACK_CONF=/etc/ld.so.conf.d/0-pipewire-jack.conf
LDCONFIG=/usr/sbin/ldconfig
PIPEWIRE_JACK_EXAMPLES=/usr/share/doc/pipewire/examples/ld.so.conf.d

echo "[optimize] usuario objetivo: ${USERNAME:-<ninguno>}"

# --- 1. Grupos de audio/pipewire -------------------------------------------
if [ -n "$USERNAME" ]; then
    echo "[optimize] añadiendo $USERNAME al grupo audio..."
    $USERMOD -aG audio "$USERNAME"
    echo "[optimize] añadiendo $USERNAME al grupo pipewire..."
    $USERMOD -aG pipewire "$USERNAME"
fi

# --- 2. Límites de tiempo real ---------------------------------------------
$MKDIR -p /etc/security/limits.d
cat > "$LIMITS_FILE" <<'EOF'
# Managed by Leonor — GNU/Linux Audio Optimizer. Edits here may be overwritten.
@audio   -  rtprio     95
@audio   -  memlock    unlimited
@audio   -  nice       -19
EOF
echo "[optimize] límites escritos en $LIMITS_FILE"

# --- 2b. Límites para el gestor de usuario systemd -------------------------
# Los procesos lanzados por "systemd --user" (PipeWire y las apps del escritorio
# en KDE/GNOME) NO heredan los límites de pam_limits; toman los suyos de la
# configuración del gestor de usuario.  Este drop-in garantiza rtprio/memlock/nice
# para toda la sesión gráfica, de modo que el usuario no tenga que configurar nada.
if [ -d /etc/systemd ] || [ -x "$SYSTEMCTL" ]; then
    $MKDIR -p "$SYSTEMD_USER_CONF_DIR"
    cat > "$SYSTEMD_USER_CONF" <<'EOF'
# Managed by Leonor — GNU/Linux Audio Optimizer.
[Manager]
DefaultLimitRTPRIO=95
DefaultLimitMEMLOCK=infinity
DefaultLimitNICE=-19
EOF
    echo "[optimize] límites de systemd user escritos en $SYSTEMD_USER_CONF"
fi

# --- 3. Parámetros de arranque (threadirqs / preempt / governor) -----------
if [ -f "$GRUB_FILE" ]; then
    if grep -q '^GRUB_CMDLINE_LINUX_DEFAULT=' "$GRUB_FILE"; then
        current=$(grep '^GRUB_CMDLINE_LINUX_DEFAULT=' "$GRUB_FILE" | head -n1 | sed 's/^GRUB_CMDLINE_LINUX_DEFAULT="//; s/"$//')
        new="$current"
        for param in "threadirqs" "preempt=full"; do
            case " $new " in
                *" $param "*) ;;
                *) new="${new:+$new }$param" ;;
            esac
        done
        sed -i "s/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT=\"$new\"/" "$GRUB_FILE"
        echo "[optimize] GRUB_CMDLINE_LINUX_DEFAULT actualizado con:$new"
    else
        printf '\nGRUB_CMDLINE_LINUX_DEFAULT="threadirqs preempt=full"\n' >> "$GRUB_FILE"
        echo "[optimize] GRUB_CMDLINE_LINUX_DEFAULT añadido"
    fi
else
    echo "[optimize] $GRUB_FILE no existe; omitiendo parámetros de arranque"
fi

if [ -f "$GRUB_FILE" ] && [ -x "$UPDATE_GRUB" ]; then
    $UPDATE_GRUB
    echo "[optimize] update-grub ejecutado"
fi

# --- 4. sysctl swappiness / inotify ----------------------------------------
$MKDIR -p /etc/sysctl.d
cat > "$SYSCTL_FILE" <<'EOF'
# Managed by Leonor — GNU/Linux Audio Optimizer.
vm.swappiness=10
fs.inotify.max_user_watches=600000
EOF
echo "[optimize] sysctl escrito en $SYSCTL_FILE"
if [ -x "$SYSCTL" ]; then
    $SYSCTL -p "$SYSCTL_FILE" >/dev/null 2>&1 \
        && echo "[optimize] sysctl aplicado" \
        || { echo "[optimize] sysctl no aplicable ahora (se aplicará al reiniciar)"; }
fi

# --- 5. regla udev cpu_dma_latency -----------------------------------------
$MKDIR -p /etc/udev/rules.d
cat > "$UDEV_FILE" <<'EOF'
# Managed by Leonor — GNU/Linux Audio Optimizer.
KERNEL=="cpu_dma_latency", GROUP="audio", MODE="0660"
EOF
echo "[optimize] regla udev escrita en $UDEV_FILE"
if [ -x "$UDEVADM" ]; then
    $UDEVADM control --reload-rules 2>/dev/null || true
    $UDEVADM trigger 2>/dev/null || true
fi

# --- 6. Priorización de IRQ de audio (equivalente a rtirq) -----------------
# Instala un script helper que asigna RT (chrt -f) a los hilos IRQ de audio
# detectados (snd_usb, snd_hda, xhci/ehci para USB), y un servicio systemd que
# lo ejecuta al arrancar para que la prioridad sobreviva reinicios.
IRQ_PRIO=90

$MKDIR -p /usr/local/sbin
cat > "$IRQ_HELPER" <<EOF
#!/bin/sh
# Prioriza hilos IRQ de audio a prioridad de tiempo real (rtirq-like).
# Generado por Leonor — GNU/Linux Audio Optimizer. Seguro de eliminar para revertir.
PRIO=\$IRQ_PRIO
# Hilos que comparten IRQ con hardware de audio: nombre del proceso + IRQ
for irq in /proc/irq/*; do
    [ -d "\$irq" ] || continue
    nr=\$(basename "\$irq")
    # Buscamos acciones asociadas a audio o controlador USB/HD-audio
    actions=\$(\$CAT "\$irq"/*/name 2>/dev/null || true)
    case "\$actions" in
        *snd_usb*|*snd_hda*|*snd_hdsp*|*snd_firewire*|*ehci*|*xhci*|*ohci*)
            for t in \$(\$CAT "\$irq"/*/threads 2>/dev/null || true); do
                [ -n "\$t" ] && "\$CHRT" -f -p "\$PRIO" "\$t" 2>/dev/null
            done
            ;;
    esac
done
exit 0
EOF
chmod 755 "$IRQ_HELPER"
echo "[optimize] helper de priorización de IRQ instalado en $IRQ_HELPER"

# Servicio systemd (oneshot al arrancar). Usa StandardOutput=null para no
# ensuciar el journal.
if [ -x "$SYSTEMCTL" ]; then
    cat > "$IRQ_SERVICE" <<EOF
[Unit]
Description=Priorizar IRQ de audio (Pro Audio Optimizer)
After=multi-user.target

[Service]
Type=oneshot
ExecStart=$IRQ_HELPER
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
    $SYSTEMCTL daemon-reload 2>/dev/null || true
    $SYSTEMCTL enable pro-audio-irq-prio.service 2>/dev/null || true
    # Aplica ya (sin esperar reinicio) si es posible.
    "$IRQ_HELPER" 2>/dev/null || true
    echo "[optimize] servicio systemd pro-audio-irq-prio instalado y habilitado"
else
    echo "[optimize] systemctl no disponible; la prioridad se aplica al arrancar vía el helper"
fi

# Marker para que la app detecte la priorización IRQ configurada.
printf 'pro-audio-irq-priority-enabled\n' > "$IRQ_MARKER"
echo "[optimize] marker de IRQ escrito en $IRQ_MARKER"

# --- 7. Puente JACK ↔ PipeWire (pw-jack deja de ser necesario) -------------
# PipeWire reemplaza a JACK; para que las aplicaciones JACK (Reaper, Ardour con
# backend JACK, etc.) usen PipeWire SIN envoltorio 'pw-jack', se registra la
# libjack de PipeWire en ld.so.conf.d con prioridad "0-".  La ruta se detecta
# desde el ejemplo que instala el propio paquete pipewire, por lo que funciona
# en amd64, arm64 y armhf sin hardcodear rutas.
PW_JACK_LIB_DIR=""
if [ -d "$PIPEWIRE_JACK_EXAMPLES" ]; then
    for f in "$PIPEWIRE_JACK_EXAMPLES"/pipewire-jack-*.conf; do
        [ -f "$f" ] || continue
        candidate=$($CAT "$f" 2>/dev/null | grep -m1 -vE '^[[:space:]]*(#|$)' || true)
        if [ -n "$candidate" ] && [ -d "$candidate" ]; then
            PW_JACK_LIB_DIR="$candidate"
            break
        fi
    done
fi

if [ -z "$PW_JACK_LIB_DIR" ]; then
    echo "[optimize] pipewire-jack no detectado; omitiendo puente JACK↔PipeWire"
elif [ ! -e "$PW_JACK_LIB_DIR/libjack.so.0" ]; then
    echo "[optimize] $PW_JACK_LIB_DIR no contiene libjack.so.0; omitiendo puente"
elif [ ! -x "$LDCONFIG" ]; then
    echo "[optimize] ldconfig no disponible; omitiendo puente JACK↔PipeWire"
else
    $MKDIR -p /etc/ld.so.conf.d
    printf '%s\n' "$PW_JACK_LIB_DIR" > "$JACK_CONF"
    if $LDCONFIG; then
        first=$($LDCONFIG -p 2>/dev/null | awk '$1=="libjack.so.0"{print; exit}' || true)
        if [ -n "$first" ] && printf '%s' "$first" | grep -q "$PW_JACK_LIB_DIR"; then
            echo "[optimize] puente JACK↔PipeWire activo: $PW_JACK_LIB_DIR (pw-jack ya no es necesario)"
        else
            echo "[optimize] puente escrito, pero no verificado; revisa 'ldconfig -p | grep libjack'"
        fi
    else
        rm -f "$JACK_CONF"
        echo "[optimize] ldconfig falló; se revirtió $JACK_CONF"
    fi
fi

echo "[optimize] COMPLETADO"
