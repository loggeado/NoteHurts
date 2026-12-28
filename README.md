# NoteHurts

Gestor de notas y bocetos multiplataforma en Python con arquitectura **offline-first**, estética editorial limpia (**Editorial Ink**, modo claro y oscuro) y sincronización segura cliente-servidor 24/7.

---

## Características

- **Notas completas (local sin conexión):** crear, abrir, editar, autoguardar, guardar manual (`Ctrl+S`), buscar y eliminar (borrado lógico sincronizable).
- **Deshacer y Rehacer (`Ctrl+Z` / `Ctrl+Y` / `Ctrl+Shift+Z`):** tanto en el editor de texto como dentro del lienzo de dibujo.
- **Fijar y ordenar notas:** las notas fijadas aparecen siempre en la sección superior **FIJADAS**. Ordenamiento por:
  - Fecha de edición (reciente → antigua / antigua → reciente)
  - Fecha de creación (reciente → antigua / antigua → reciente)
  - Título (A → Z / Z → A)
- **Menú de dibujo dentro de cada nota (`Ctrl+D`):**
  - Herramientas: **Lápiz**, **Bolígrafo**, **Pincel**, **Marcador** (translúcido) y **Goma** (borrado limpio en capa independiente en Cairo/GTK4).
  - **Selector de color:** paleta editorial curada + selector libre completo.
  - Control de grosor, guía punteada opcional, deshacer/rehacer de trazos, limpiar, guardar y exportar PNG.
  - Guardado vectorial en JSON compacto: se sincroniza entre Android, Windows y Linux sin inflar el tráfico.
- **Menú «Cuenta» y sincronización:**
  - Funciona sin cuenta desde el primer instante.
  - Crear cuenta o iniciar sesión contra tu servidor propio.
  - Sube automáticamente las notas locales existentes y sincroniza cambios delta entre todos tus dispositivos.
  - Resolución determinista de conflictos (Last-Write-Wins + revisión + versión monotónica del servidor).
  - Exportación de copia de seguridad local en JSON.

---

## Estructura del proyecto

```text
NoteHurts/
├── shared/                 # Modelos, validación, historial undo/redo y motor de conflictos (stdlib)
├── client_core/            # BD local SQLite offline-first, cliente HTTPS urllib, AppController y tema
├── server/                 # Servidor seguro 24/7 (aiohttp + SQLite WAL + Caddy HTTPS + Docker + systemd)
├── client_desktop/         # Cliente Linux (GTK4/Libadwaita + Cairo) y Windows (.exe vía Tkinter + PyInstaller)
├── client_android/         # Cliente móvil Android (Kivy + lienzo táctil + Buildozer)
├── tests/                  # Suite de pruebas unitarias y de sincronización E2E real
└── .github/workflows/      # Compilación automática de NoteHurts.exe y NoteHurts.apk en GitHub Actions
```

---

## 1. Ejecutar el cliente en Linux (código fuente)

Interfaz nativa **GTK4 + Libadwaita + Cairo** (recomendada en Linux y Termux X11):

```bash
cd ~/NoteHurts
python3 client_desktop/main.py
```

Forzar interfaz **Tkinter** (sin dependencias extra):

```bash
python3 client_desktop/main.py --tk
```

Dependencias GTK4 en caso de no tenerlas:
- **Debian/Ubuntu:** `sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-cairo`
- **Termux:** `pkg install python-gobject gtk4 libadwaita pycairo`

---

## 2. Exportar cliente de Windows (`NoteHurts.exe`)

> **Nota sobre compilación:** en este entorno Termux (`aarch64` Android con 3.7 GB libres y sin Windows/Wine/PyInstaller), no es posible generar el binario `.exe` nativo localmente. El proyecto ya incluye todo listo para generarlo en un paso:

### Opción A — Automático con GitHub Actions (sin tener Windows)
1. Sube `~/NoteHurts` a un repositorio de GitHub.
2. En la pestaña **Actions**, ejecuta **Build Windows EXE** (o haz `push` a `main`).
3. Descarga el artefacto **`NoteHurts-Windows-EXE`** → contiene `NoteHurts.exe`.

### Opción B — Directamente en un PC con Windows
Haz doble clic en `client_desktop\build_windows.bat` (o ejecuta en consola):

```bat
cd client_desktop
build_windows.bat
```

El ejecutable aparecerá en `dist\NoteHurts.exe`.

---

## 3. Exportar cliente de Android (`NoteHurts.apk`)

> **Nota sobre compilación:** compilar un APK con Buildozer/Android SDK/NDK requiere ~10–15 GB libres en `x86_64` Linux. Por ello se incluye la configuración completa y automatizada:

### Opción A — Automático con GitHub Actions (recomendado)
1. Sube `~/NoteHurts` a un repositorio de GitHub.
2. En la pestaña **Actions**, ejecuta **Build Android APK** (o haz `push` a `main`).
3. Descarga el artefacto **`NoteHurts-Android-APK`** → contiene el `.apk` listo para instalar.

### Opción B — En Linux `x86_64` con Buildozer instalado
```bash
cd ~/NoteHurts
./client_android/build_android.sh
```

El APK generado se copiará en `client_android/bin/`.

---

## 4. Desplegar el servidor online 24/7 (seguro y listo para producción)

### Seguridad implementada en `server/`
- Contraseñas con **`scrypt`** (salt aleatorio único + comparación en tiempo constante `hmac.compare_digest`).
- Tokens de acceso **JWT HS256** de vida corta (30 min) + **refresh tokens opacos de 256 bits** guardados solo como **SHA-256** en BD.
- **Rotación de refresh tokens con detección de reutilización (replay):** si alguien intenta reusar un token antiguo, se revoca automáticamente toda la familia de sesiones.
- **Rate limiting** deslizante por IP para endpoints de autenticación y API.
- **SQLite en modo WAL** con consultas 100% parametrizadas, claves foráneas activas y aislamiento estricto por `user_id`.
- Límite de cuerpo JSON (5 MB), validación estricta de títulos/colores/trazos, cabeceras de seguridad (`HSTS`, `X-Content-Type-Options`, `X-Frame-Options`, `CSP`, `Referrer-Policy`).
- Contenedor Docker **no-root**, `read_only: true`, `cap_drop: ALL`, `no-new-privileges:true` y **healthcheck**.

### Opción A — Docker Compose + HTTPS automático (Caddy / Let's Encrypt)
```bash
cd ~/NoteHurts/server
cp .env.example .env
# Genera y pega tu NOTEHURTS_SECRET_KEY:
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
# Edita .env y sustituye tu-dominio.ejemplo en Caddyfile
docker compose up -d --build
```

### Opción B — VPS directo con `systemd`
1. Copia el proyecto a `/opt/notehurts` y crea un entorno virtual `.venv` con `pip install -r server/requirements.txt`.
2. Configura `/opt/notehurts/server/.env` (ver `.env.example`).
3. Instala y arranca el servicio:
   ```bash
   sudo cp server/notehurts-server.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now notehurts-server
   ```

### Prueba local rápida del servidor
```bash
cd ~/NoteHurts
NOTEHURTS_ENV=development NOTEHURTS_HOST=127.0.0.1 NOTEHURTS_PORT=8443 python3 -m server.app
```

---

## 5. Ejecutar pruebas automatizadas

```bash
cd ~/NoteHurts
python3 -m unittest tests/test_notehurts.py -v
```
