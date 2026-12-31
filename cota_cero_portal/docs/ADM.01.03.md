# ADM.01.03 — Roles, registro, instancias y auditoría

## Administración propia

Se completa el panel técnico de COTA CERO dentro de TaskPilot AI sin ampliar
los permisos globales de los usuarios.

- Roles y permisos: sobre las cuentas ya vinculadas, conceder/revocar
  Almirante y permiso de diseño de submarinos de manera independiente.
  Para añadir una cuenta no vinculada, usar primero Usuarios y plazas.
  El rol de Almirante conserva el servicio de autorización actual. El
  permiso de diseño se guarda en CuentaCotaCero.diseno_submarinos, se consulta
  mediante services.diseno_submarinos_autorizado y se reserva al futuro editor:
  administrador técnico activo o cuenta activa expresamente autorizada.
  No concede acceso al panel administrativo, Centro de Mando ni plaza.
  No es todavía un editor ni habilita un catálogo. No se asigna automáticamente.
- Flota: editar numeral/modelo declarado desde registro, o registrar desde
  Usuarios y plazas (cuenta activa con plaza para alta). Se conserva la
  relación de identidad por usuario; el numeral es único y se validan los
  formatos originales. Un registro declarado no cambia la partida ni el modelo
  de simulación. No se borran registros ni se crean modelos del catálogo.
- Instancias: solicitar arranque, parada y reinicio a través de solicitar_motor,
  reutilizando la misma tabla ControlMotor y el gestor actual. No se ejecutan
  systemctl, comandos, sockets ni operaciones de servidor desde Django.
  Se distingue estado solicitado/observado, se muestra memoria y resultado
  de reinicio si hay datos recientes, con correlación por token. Si falta
  confirmación reciente no se declara aplicado. Se valida titular de plaza,
  estado, revisión y confirmación; un reinicio reenviado con revisión anterior
  no crea otro token. No se muestran acciones sobre plazas libres/inactivas.
  Guardar antes de detener o reiniciar: no se garantiza el progreso sin guardar.
- Auditoría: tabla AuditoriaAdministracion, fecha, actor y usuario (ID y
  nombre como instantánea), acción y detalle explícito. Incluye altas, vínculos,
  edición, reset de contraseña (solo evento), cambio de plaza, roles, flota
  y solicitudes al motor realizadas con éxito desde panel propio a partir de
  ADM.01.03. Registro en la misma transacción; si no se puede registrar, se
  revierte el cambio. Las pantallas permiten consultar/filtrar/paginar 25 filas,
  no borrar ni alterar entradas. No se registran secretos, hash, contraseñas,
  ni formularios completos. La auditoría no reconstruye operaciones previas
  ni cubre cambios realizados fuera de este panel (Django admin, SQL, gestor
  del servidor). Tampoco es un registro de ejecución real ni inmutable ante
  acceso directo a la BD. No se han definido reglas de retención todavía.
- Las pantallas de gestión técnica mantienen CSRF, POST, confirmación y
  no-cache; las de consulta siguen GET/HEAD. Los permisos se reevalúan en
  cada solicitud. El acceso directo técnico Django admin continúa disponible
  como respaldo, sin modificar su comportamiento. No se toca configuración,
  Praktiko, el motor FastAPI, el gestor de servidor ni guardados existentes.

## Instalación Windows

Base: ADM.01.02 validada por el usuario. Los 11 archivos del ZIP anterior
verificados contra la copia de trabajo. Hash remoto actualizado no confirmado.
Comparar cambios locales y respaldar código y BD de desarrollo antes de
extraer en C:\Python\gestortareas con rutas relativas. Activar .venv:

```bat
python manage.py check
python manage.py showmigrations cota_cero_portal
python manage.py migrate cota_cero_portal --plan
python manage.py migrate cota_cero_portal
python manage.py makemigrations cota_cero_portal --check --dry-run
python manage.py test cota_cero_portal.tests
python manage.py runserver
```

Si lo anterior está actualizado, solo debe aparecer pendiente
0012_auditoriaadministracion_and_more. Si hay migraciones imprevistas,
revisarlas antes de aplicar. Abrir la administración en
http://127.0.0.1:8000/cota-cero/administracion/.

Pruebas con una cuenta de prueba, sin cambiar las plazas de jugadores reales:

1. Roles y permisos: habilitar y revocar Almirante; verificar acceso al Centro
   de Mando mientras está habilitado. Habilitar diseño; comprobar que no
   otorga acceso a administración. No hay editor disponible todavía.
2. Usuarios y plazas: con plaza activa, pulsar Flota y registrar un numeral
   ficticio y modelo declarado. Editar desde Registro de flota; comprobar
   que se rechaza un numeral ya utilizado.
3. Instancias: si la cuenta está autorizada, pulsar Controlar; solicitar
   detener, arrancar, reiniciar. En Windows sin gestor solo se registran
   solicitudes; el estado observado seguirá sin datos recientes. No probar
   con jugadores reales ni en VPS hasta programar mantenimiento.
4. Auditoría: comprobar las entradas de las operaciones anteriores más
   operaciones de usuario realizadas ahora, actor, usuario, fecha, filtro
   por acción y usuario. No deben aparecer contraseñas ni sus hashes.
5. Con el usuario de prueba como Almirante/diseñador, intentar las rutas
   administrativas, debe denegar acceso.

## Verificación

Django check correcto, makemigrations --check --dry-run sin cambios, suite
cota_cero_portal.tests 164/164 (12 nuevas). Migración sobre BD SQLite de
ADM.01.02 verificó filas/columnas preexistentes idénticas salvo metadatos de
Django, nuevo permiso false y auditoría vacía. Chromium: roles, registro,
solicitudes de parada/arranque/reinicio, historial/filtro, denegación y
anchos 1366/768/390/320 en las cuatro secciones. No se ha ejecutado acción
real sobre motores ni verificado MariaDB, producción o reconciliación VPS.
No commits, push ni despliegue. Pendiente Windows real.

Siguiente: F01.30.01, editor/catálogo administrativo versionado de submarinos
ficticios. Usar diseno_submarinos_autorizado para conceder únicamente el
acceso al área de diseño, sin convertir al diseñador en administrador técnico.
Separar registro declarado, modelo publicado y estado de partida. Conservar
una instancia/partida activa por usuario y compatibilidad de guardados.
