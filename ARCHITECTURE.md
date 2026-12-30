# Arquitectura de Leonor

## Visión general

**Leonor** es un cliente de escritorio **ligero** para GNU/Linux orientado a
músicos e ingenieros en sonido. Cubre cuatro áreas funcionales más un módulo de
asistencia inteligente (DeepSeek):

1. **Optimización** — semáforo de estado y aplicación/reversión de ajustes de
   rendimiento (grupos, límites, IRQ, kernel, sysctl, udev, perfil de energía).
2. **Software** — eliminación de bloatware (con filtro de riesgo) e instalación
   de un catálogo curado de audio.
3. **PipeWire** — configuración persistente de sample rate y quantum.
4. **Enrutador** — patchbay de dos paneles (salidas/entradas) con escenas.

La ventana principal es un **hub** mínimo: una luz de estado y cuatro botones
que abren cada área en su propia ventana.

## Principios de diseño

- **Ligereza**: Python 3 + PyGObject (GTK4 + Libadwaita). Sin Electron ni
  frameworks pesados. Las operaciones bloqueantes corren en hilos secundarios y
  devuelven el resultado a la UI vía `GLib.idle_add`.
- **Estabilidad**: toda mutación crítica está envuelta en `try/except`, se
  registra y es reversible (`ChangeLog` persistente con backups).
- **Seguridad**: escalado de privilegios vía **pkexec/PolicyKit**; nunca se
  almacenan contraseñas. Los comandos usan listas de argumentos (sin shell).
- **Separación UI/lógica**: el paquete `core/` no importa GTK, lo que permite
  probar cada subsistema sin abrir ventanas.
- **Una sola fuente de verdad** para identidad y rutas (`core/paths.py`).

## Estructura de directorios

```
leonor/
├── main.py                    # Punto de entrada
├── deepseek_client.py         # Cliente async de DeepSeek (OpenAI-compatible)
├── core/
│   ├── paths.py               # Identidad, versión y rutas XDG (+ migración)
│   ├── logging_setup.py       # logging + ChangeLog (auditoría/reversibilidad)
│   ├── config.py              # Config JSON del usuario (0600)
│   ├── privilege.py           # Escalado de privilegios vía pkexec (+ entorno)
│   ├── system_state.py        # Detección del estado (semáforo 3 estados)
│   ├── optimizer.py           # Aplicación/reversión de optimizaciones
│   ├── optimize.sh            # Script privilegiado consolidado (un solo pkexec)
│   ├── power_profile.py       # Perfiles de energía (power-profiles-daemon)
│   ├── package_manager.py     # dpkg-query + apt-get / catálogo / niveles
│   ├── pipewire_config.py     # Config de sample rate/quantum (PW + WirePlumber)
│   └── router.py              # Descubrimiento/conección de nodos + escenas
└── ui/
    ├── gfx.py                 # Shims GTK4/Libadwaita con fallback a GTK puro
    ├── application.py         # Gtk.Application + Preferencias/Acerca de
    ├── main_window.py         # Hub + OptimizationWindow
    ├── packages_window.py     # Gestor de software
    ├── pipewire_config_window.py
    └── router_window.py       # Enrutador (dos listas + buscador + escenas)
```

## Flujo de datos

### 1. Estado y semáforo

```
SystemState.check_all()
    ├── groups          (grupos reales del proceso)
    ├── limits          (limits.d @audio)
    ├── kernel          (threadirqs en /proc/cmdline)  [crítico]
    ├── pipewire        (pipewire/wireplumber activos) [crítico]
    ├── governor        (informativo: perfil de energía)
    ├── rt_kernel       (kernel RT)                    [recomendado]
    ├── rtirq           (priorización IRQ)             [recomendado]
    ├── sysctl          (swappiness/inotify)           [recomendado]
    └── udev_dma        (regla cpu_dma_latency)        [recomendado]
          │
          ▼
   summarize() → {status: green|yellow|red, problems, checks, ...}
```

- **verde**: todos los chequeos (críticos y recomendados) pasan.
- **amarillo**: pasan los críticos; faltan recomendados (o se descartaron).
- **rojo**: falla algún crítico.
- Los chequeos recomendados pueden **descartarse** (se guarda en config).

### 2. Optimización (y reversión)

```
OptimizationWindow._on_optimize()
   └── Optimizer.optimize()
         ├── run_root(["bash", "core/optimize.sh", user])   # UN solo pkexec
         │      ├── usermod -aG audio,pipewire
         │      ├── /etc/security/limits.d/99-pro-audio.conf
         │      ├── GRUB: threadirqs + preempt=full + update-grub
         │      ├── /etc/sysctl.d/99-pro-audio.conf
         │      ├── /etc/udev/rules.d/99-cpu-dma-latency.rules
         │      └── helper + servicio systemd de priorización de IRQ
         └── ChangeLog.add(..., backup=contenido_original)

Optimizer.revert() → recorre el ChangeLog en orden inverso
```

`privilege.run_root()` resuelve binarios a rutas absolutas (el PATH seguro de
pkexec omite `/usr/sbin`), acepta variables de entorno (`env=`) y **cierra
stdin** para que ningún prompt bloquee la operación.

### 3. Gestor de software

```
PackageManager.list_installed()   → dpkg-query -W (sin root)
PackageManager.remove_packages()  → apt-get remove --purge (pkexec, no interactivo)
PackageManager.install_packages() → apt-get update + install (pkexec, no interactivo)
```

- `DEBIAN_FRONTEND=noninteractive`, `NEEDRESTART_SUSPEND=1`, opciones de
  conffile `--force-confdef/--force-confold` y `dpkg --configure -a` previo.
- `BLOATWARE_LEVELS` clasifica por **riesgo de romper el sistema**
  (1 bajo / 2 medio / 3 alto).

### 4. Configuración de PipeWire

```
PipeWireConfig.apply(rate, quantum)
   ├── escribe ~/.config/pipewire/pipewire.conf.d/99-custom.conf
   ├── escribe ~/.config/wireplumber/main.lua.d/99-quantum.lua  (autoritativo)
   └── systemctl --user restart pipewire wireplumber
```

### 5. Enrutador

```
RouterWindow._on_refresh()
   └── PipeWireRouter.list_nodes()
         ├── pw-dump (JSON nativo, preferido)
         └── pactl list short (fallback)
   → render en dos listas (salidas / entradas) con buscador

Clic salida + clic entrada + Conectar → PipeWireRouter.connect() → pw-link
Escenas → save_scene()/apply_scene() → JSON en ~/.config/leonor/scenes/
```

Los puertos se construyen en dos pasadas (nodo → puerto) porque en `pw-dump` el
puerto solo tiene `node.id`; `full_name` = `node.name:port.name`.

### 6. Integración DeepSeek

```
DeepSeekClient (AsyncOpenAI, base_url=https://api.deepseek.com, deepseek-chat)
   ├── diagnose(system_state)      → explica el estado y cómo corregirlo
   ├── recommend_tuning(hw, uso)   → sugiere sample rate/quantum
   └── suggest_routing(nodes, txt) → sugiere conexiones de PipeWire
```

Llamadas asíncronas (`AsyncOpenAI`) con envoltorios `*_sync` usados desde hilos
de trabajo. La clave se guarda en `~/.config/leonor/config.json` (0600) y nunca
se registra en logs.

## Concurrencia

- El hilo principal ejecuta el bucle de eventos GTK.
- Las operaciones lentas (pkexec, apt, DeepSeek, pw-dump) corren en
  `threading.Thread(daemon=True)`.
- Los resultados vuelven al hilo principal con `GLib.idle_add`.

## Manejo de errores y estabilidad

1. Cada operación de sistema está en `try/except` y registrada.
2. `privilege.PrivilegeError` distingue cancelación (126) de comando ausente (127).
3. `ChangeLog` guarda backups para `Optimizer.revert()`.
4. `run_root` cierra `stdin` y usa `env`/opciones no interactivas para que
   apt-get nunca se cuelgue esperando una respuesta.
5. El `Application` instala un `excepthook` que imprime tracebacks completos.
