# ADM.01.01 — Administración de COTA CERO

Área propia en TaskPilot AI: `/cota-cero/administracion/`. Se accede desde
el portal o desde las opciones de gestión del Centro de Mando.
No es una copia del administrador Django, ni sustituye el Centro de Mando.

## Alcance

- Resumen con las cinco plazas de la alfa, asignaciones, cuentas activas,
  motores solicitados y observados, roles explícitos activos y registros de flota.
- Usuarios y plazas: cuentas vinculadas por plaza, rol o registro; se incluyen
  las desactivadas, no se muestran cuentas ajenas al simulador ni credenciales.
- Roles de mando e inventario de flota: lectura y paginación de 25 elementos.
- Instancias: estado solicitado independiente de estado observado. Se reutiliza
  el protocolo acotado y con caducidad de motor_status; en Windows sin gestor
  los estados serán «Sin datos recientes». No se consultan partidas ni sockets.
- Interfaz adaptable, navegable por teclado, navegación lateral y cierre de
  sesión POST con CSRF. Solo superusuarios técnicos activos con is_staff.
  Los roles de Almirante y jugador no otorgan acceso.
- Todas las vistas GET/HEAD, sin caché, sin escritura ni efectos sobre partidas.
  Los enlaces de gestión técnica conservan los permisos y operaciones existentes
  de Django admin durante la transición; no se amplían los permisos del gateway.
- Sin cambios de modelos, migraciones, configuración, gestor VPS o motor FastAPI.

## Instalación Windows

Desde C:\Python\gestortareas en la rama develop, comprobar git status y guardar
una copia de los archivos que se vayan a sustituir. La base usada es la copia
de trabajo F01.25.07 del portal, no se ha verificado un hash remoto posterior a
416fc08 (F01.25.06). Si existen cambios nuevos en los archivos incluidos,
compararlos antes de extraer. Extraer el ZIP en la raíz del proyecto, conservando
las rutas. No modificar config/settings.py, Praktiko u otras aplicaciones.

Activar el entorno virtual y ejecutar:

```bat
python manage.py check
python manage.py makemigrations cota_cero_portal --check --dry-run
python manage.py test cota_cero_portal.tests
python manage.py runserver
```

Entrar en http://127.0.0.1:8000/cota-cero/ con administrador técnico y pulsar
«Abrir administración de COTA CERO». Si el servidor local utiliza otro puerto,
adaptar la URL. Verificar las cinco pantallas y sus enlaces, los estados sin
datos recientes, el cierre de sesión y la denegación tras iniciar sesión como
jugador o Almirante no técnico. Verificar el acceso directo a cada URL. El
administrador técnico no necesita plaza. No asignar una plaza para probar
solo el panel. Las funciones existentes de administrador siguen disponibles
en los enlaces de gestión técnica. No se requiere migrate ni collectstatic para
el servidor de desarrollo si ya están aplicadas las migraciones anteriores
y está habilitada la aplicación de archivos estáticos de Django.

## Validación efectuada

- Django check: correcto; makemigrations --check --dry-run: sin cambios.
- Suite completa cota_cero_portal.tests: 140 pruebas correctas (6 nuevas);
  SQLite aislada; se actualizan las tres expectativas de enlaces anteriores.
- Chromium local: cinco secciones, 1366/768/390/320 px sin overflow de página
  (las tablas pueden desplazarse), login, logout y denegación al jugador.
  No se verifica la integración real con MariaDB ni nginx/VPS.
- Sin commits, push ni despliegue. Pendiente validación Windows en proyecto real.

## Continuidad

ADM.01.02: altas, edición y desactivación de cuentas/autorizar plaza, cambios
de contraseña sin revelar contraseñas anteriores; validación y confirmaciones.
No eliminar automáticamente partidas ni cuentas de otras aplicaciones.
ADM.01.03: roles y permisos granulares, auditoría y gestión propia de instancias.
F01.30.01 (propuesta): catálogo de submarinos y editor exclusivo para administración
y diseñadores expresamente autorizados. Separar registro declarado de flota y
catálogo de modelos; familias diésel-eléctrico, diésel-eléctrico/AIP y nuclear,
con parámetros ficticios de simulación, validación, versiones y publicación.
Los jugadores eligen solo modelos publicados al crear partidas/misiones.
Mantener una partida simultánea por jugador; guardar y cargar otras sin
alterar el modelo original de los guardados. Compatibilidad con modelos y
partidas existentes antes de ampliar estaciones. Los valores divergentes de
armamento del juego se mantienen abstractos, no son modelos reales.
