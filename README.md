# Leonor — GNU/Linux Audio Optimizer

Aplicación de escritorio **ligera** para músicos e ingenieros en sonido en
GNU/Linux. Hoy es compatible con Debian 13 y derivadas (Ubuntu, MX Linux,
Linux Mint…). Usa **GTK4 + Libadwaita**, el stack de audio **PipeWire** y la API
de **DeepSeek** para asistencia inteligente.

> **Misión**: que cualquier persona pueda configurar su sistema GNU/Linux para
> la producción musical sin tener que tocar la terminal ni archivos del sistema.

## Características

- 🚦 **Semáforo de tres luces** (verde/amarillo/rojo) que refleja si el sistema
  está listo para audio en tiempo real (grupos, límites, arranque del kernel,
  IRQ, perfil de energía, kernel RT…). El hub muestra la luz con un tooltip
  explicativo.
- ⚙️ **Optimización en un clic** (un solo `pkexec`): grupos `audio`/`pipewire`,
  `rtprio`/`memlock`/`nice` (vía `limits.d` **y** `systemd --user`), `threadirqs`/
  `preempt=full`, `sysctl`, regla udev `cpu_dma_latency`, priorización de IRQ
  (tipo rtirq), **puente JACK↔PipeWire** (adiós a `pw-jack`) y kernel RT
  opcional. El semáforo verifica también los **límites efectivos** de la sesión.
  Todo **reversible** y registrado en un `ChangeLog`.
- ⚡ **Perfil de energía** bajo demanda (Rendimiento / Equilibrado / Ahorro) vía
  `power-profiles-daemon` (el mismo de KDE/GNOME), con fallback a `cpupower`.
- 📦 **Gestor de software**: elimina bloatware con **filtro por riesgo**
  (bajo/medio/alto) y confirmación; instala un catálogo curado verificado en
  Debian 13 (Ardour, Qtractor, LMMS, LSP, Calf, x42, qpwgraph, helvum, …).
- 🔊 **Configuración de PipeWire**: sample rate y quantum (búfer), persistente
  en `~/.config/pipewire/pipewire.conf.d/` y `~/.config/wireplumber/main.lua.d/`
  (sobrevive a reinicios y renegociación).
- 🔀 **Enrutador de PipeWire**: vista de dos paneles (salidas / entradas) con
  buscador, conexión en un clic y **escenas** guardables.
- 🤖 **Asistente DeepSeek**: diagnóstico asistido, recomendación de
  sample rate/quantum y asistente de ruteo en lenguaje natural.

## Requisitos (Debian 13 / Trixie)

```bash
sudo apt install \
  python3 python3-gi \
  gir1.2-gtk-4.0 gir1.2-adw-1 \
  pipewire wireplumber pipewire-bin \
  polkitd pkexec
```

Para la asistencia DeepSeek (opcional), instala la biblioteca `openai` desde
los repositorios de Debian (recomendado; evita el error PEP 668 de `pip`):

```bash
sudo apt install python3-openai
```

> Debian 13 bloquea `pip install` fuera de un entorno gestionado
> (`externally-managed-environment`).  Si prefieres la versión más reciente
> desde PyPI, usa un venv con acceso a los paquetes del sistema:
> ```bash
> python3 -m venv --system-site-packages ~/.local/share/leonor-venv
> ~/.local/share/leonor-venv/bin/pip install openai
> ~/.local/share/leonor-venv/bin/python3 /usr/lib/leonor/main.py
> ```
> o, aceptando el riesgo, `pip install --user --break-system-packages openai`.

Para que la optimización pueda pedir contraseña, necesitas un **agente de
PolicyKit** gráfico, p. ej. en KDE:

```bash
sudo apt install polkit-kde-agent-1
```

## Instalación

### Paquete `.deb` (recomendado)

```bash
sudo dpkg -i leonor_1.0.0_all.deb
sudo apt install -f        # si faltan dependencias
leonor                     # o desde el menú de aplicaciones
```

### Desde el código fuente

```bash
python3 main.py
```

## Uso rápido

1. **Hub**: al abrir la app verás una luz de estado (verde/amarillo/rojo) y
   cuatro botones: *Optimización*, *Software*, *PipeWire*, *Enrutador*.
2. **Optimización**: pulsa *Optimizar sistema*; PolicyKit pedirá la contraseña
   una sola vez. Los cambios que requieren reinicio/cierre de sesión se muestran
   en pantalla. *Revertir cambios* deshace lo aplicado.
3. **Software**: pestaña *Eliminar bloatware* (filtra por nivel de riesgo) o
   *Instalar software de audio*.
4. **PipeWire**: elige sample rate y quantum, pulsa *Aplicar y guardar*.
5. **Enrutador**: *Actualizar*, selecciona una **salida** (izquierda), una
   **entrada** (derecha) y pulsa *Conectar seleccionados*. Las conexiones
   actuales se listan debajo, con botón ✕ para desconectar. Guarda escenas.
6. **DeepSeek**: configura tu clave en *Preferencias* (o exporta
   `DEEPSEEK_API_KEY`). Con el semáforo en rojo, pulsa *Diagnóstico asistido*;
   en el enrutador describe un flujo y pulsa *Sugerir ruteo*.

## Configuración y rutas

- Clave API y preferencias: `~/.config/leonor/config.json` (permisos `0600`).
- Escenas de ruteo: `~/.config/leonor/scenes/*.json`.
- Registros: `~/.local/share/leonor/logs/app.log`.
- Auditoría de cambios: `~/.local/share/leonor/changelog.json`.

## Empaquetado como `.deb`

`build_deb.sh` construye un paquete binario Debian sin necesitar `debhelper`
(usa `dpkg-deb` sobre un directorio de staging):

```bash
./build_deb.sh               # dist/leonor_1.0.0_all.deb (universal)
./build_deb.sh 1.0.0 arm64   # dist/leonor_1.0.0_arm64.deb (Raspberry Pi/Orange Pi)
./build_deb.sh 1.0.0 armhf   # dist/leonor_1.0.0_armhf.deb (SBC 32-bit)
```

El paquete es **Python puro** (sin binarios), por lo que el `.deb` por defecto es
`Architecture: all` y se instala en `amd64`, `arm64` y `armhf` por igual.

El paquete instala:
- Código en `/usr/lib/leonor/`.
- Lanzador `/usr/bin/leonor`.
- Entrada de menú `/usr/share/applications/leonor.desktop`.

También se incluye la estructura estándar en `debian/` (control, changelog,
rules, compat, source/format, `.install`, `.desktop`) para un build completo con
`dpkg-buildpackage` en una máquina con `debhelper`.

## Arquitectura

Véase [`ARCHITECTURE.md`](ARCHITECTURE.md) para el diseño detallado, el flujo de
datos y las decisiones de seguridad/estabilidad.

## Acerca del autor y de esta aplicación

Mi nombre es **Vicente**: músico, productor musical e ingeniero en sonido.

Desde muy joven he estado involucrado con el software libre, con el deseo de
hacer algún día aportes significativos a la comunidad. Conozco GNU/Linux desde
siempre y lo he usado toda mi vida, pero mis conocimientos de programación
todavía son básicos. Por eso he recurrido a la inteligencia artificial como
apoyo para desarrollar esta aplicación, con el compromiso de seguir aprendiendo
a programar para que la IA sea una **extensión de mi cerebro y no un sustituto**:
es decir, sin caer en el *vibecoding* (generar código sin entenderlo).

Como músico y apasionado de la informática, siempre he combinado ambas áreas.
Produzco música en GNU/Linux sobre Debian, un sistema que considero excelente;
sin embargo, reconozco que no es lo bastante sencillo para cualquier persona que
quiera empezar en la producción musical.

Esta aplicación es un asistente que ayuda a configurar un sistema GNU/Linux para
la producción musical. Actualmente solo funciona en distribuciones basadas en
Debian. Mi objetivo es crear versiones para Fedora, Arch y otras, porque considero que
tal vez sería imprudente crear una herramienta universal: las configuraciones y los paquetes
varían según la distribución.

Sé que el proyecto todavía tiene errores y muchas cosas por mejorar. Por eso
invito a la comunidad a participar: reportando fallos, proponiendo ideas o
enviando cambios. Mi deseo es que esta sea una aplicación verdaderamente
**comunitaria**, en la que cada persona se sienta tan parte del proyecto como yo.

## Contribuir

Leonor es software libre (**GPL-3.0-or-later**) y toda ayuda es bienvenida.
Repositorio: <https://github.com/vaspeg/leonor>.

- **Reporta fallos o pide funciones** en la pestaña *Issues* de GitHub.
- **Envía cambios** mediante *Pull Requests*.
- Participa en el diseño, la documentación, las traducciones o las pruebas.

No hace falta saber programar para aportar: probar, reportar, traducir o
explicar son contribuciones igual de valiosas que el código.

## Notas

- La aplicación usa `pkexec`, nunca guarda contraseñas.
- Las operaciones de sistema se ejecutan con listas de argumentos (sin shell).
- Si `gir1.2-adw-1` no está instalado, la app funciona con un fallback a GTK4
  puro (estilo reducido).
- Licencia: **GPL-3.0-or-later** (software libre; véase `LICENSE`).
