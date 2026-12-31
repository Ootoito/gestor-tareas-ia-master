# ADM.01.02 — Gestión de cuentas y plazas

## Funcionamiento

En Administración > Usuarios y plazas se incorpora búsqueda, alta de cuentas,
vinculación por nombre exacto de una cuenta existente, edición de nombre y
apellidos, activación/desactivación y restablecimiento de contraseña para las
cuentas exclusivas. Se conserva el identificador de usuario (no renombrar o
borrar cuentas), nunca se presenta la contraseña anterior ni se guarda en claro.
Se usan los formularios y validadores de contraseñas de Django; es aconsejable
mantener habilitados los validadores de producción.

La tabla CuentaCotaCero (migración 0011) conserva el vínculo aunque se libere
la plaza. No modifica AUTH_USER_MODEL ni datos previos. Los usuarios existentes
con plaza, rol o registro se mantienen visibles y se consideran compartidos;
solo los creados desde este formulario con confirmación de uso exclusivo se
marcan como exclusivos. La marca no reemplaza permisos de otras aplicaciones.
Las cuentas compartidas, staff, superusuarios o cuentas con grupos/permisos
directos no admiten edición global o restablecimiento de contraseña en este
panel. Para sus credenciales globales se conserva la administración general
de TaskPilot AI. No hay conversión automática a exclusiva. No reutilizar una
cuenta marcada exclusiva en otras aplicaciones sin revisar su gestión.

La plaza se gestiona independientemente de las credenciales y del rol de
Almirante. El alta no consume una plaza automáticamente. Solo se puede elegir
una libre, la actual o ninguna. Las cinco filas se bloquean en orden en una
transacción y se verifica la plaza anterior; no se sustituye al ocupante.
Cambiar o liberar plaza no borra guardados, controles, registro de flota ni roles.
Desactivar una cuenta conserva su plaza hasta liberación explícita. Liberar
plaza o desactivar cuenta revoca el acceso y el gestor automático puede detener
el motor; pedir al jugador guardar antes (el progreso no guardado no se
garantiza). Reasignar una plaza no reinicia controles previos ni crea otro
motor simultáneo por usuario. El rol de Almirante no se revoca al liberar plaza.

Vistas separadas GET/HEAD y POST con confirmación, autorización técnica
revalidada en cada petición, CSRF y no-cache. Las mutaciones no se hacen vía
GET. No se suprimen usuarios, registros ni ficheros, ni se cambian permisos
de otras aplicaciones. No se implementa todavía la auditoría persistente
específica (ADM.01.03) ni gestión de roles/motores desde estas nuevas vistas.
No se modifica el juego ni su administrador de instancias.

## Instalación Windows

Base: ADM.01.01 validada por el usuario; los 14 archivos de su ZIP previo
verificados contra la copia de trabajo. No se dispone de hash remoto actualizado.
Comparar cambios locales en los archivos incluidos antes de sustituirlos.
Realizar copia de seguridad de la base de datos de desarrollo y del código.
Extraer el ZIP en C:\Python\gestortareas conservando rutas. Activar .venv:

```bat
python manage.py check
python manage.py showmigrations cota_cero_portal
python manage.py migrate cota_cero_portal --plan
python manage.py migrate cota_cero_portal
python manage.py makemigrations cota_cero_portal --check --dry-run
python manage.py test cota_cero_portal.tests
python manage.py runserver
```

Si la versión anterior está aplicada, solamente debe aparecer pendiente
0011_cuentacotacero. Si aparecen migraciones inesperadas, detenerse y revisar
antes de aplicar. Abrir http://127.0.0.1:8000/cota-cero/administracion/usuarios/.
Usar una cuenta de prueba, sin tocar las plazas de jugadores reales:

1. Alta exclusiva, introducir contraseña válida y confirmar. Debe quedar sin plaza.
2. Asignar una plaza libre; si no hay ninguna, no liberar a otro jugador.
3. Editar nombre y apellidos; restablecer contraseña; comprobar autenticación
   con nueva contraseña y rechazo de la anterior.
4. Vincular una cuenta compartida de prueba por su nombre exacto; verificar
   que solo permite gestionar la plaza, no sus credenciales.
5. Con cuenta exclusiva de prueba, desactivar/reactivar y comprobar que la
   plaza permanece. Guardar antes de revocar/liberar; liberar y comprobar que
   sigue en el listado sin plaza. No se elimina ninguna cuenta.
6. Acceder con jugador/Almirante no administrador a las nuevas URLs y verificar
   denegación. Cerrar sesión y volver al panel como administrador.

## Validación efectuada

Django check correcto, makemigrations --check --dry-run sin cambios; suite
completa cota_cero_portal.tests 152/152 (12 nuevas). Se verificó actualización
de una BD SQLite de ADM.01.01 (0010 previa) a 0011: todas las filas preexistentes
idénticas salvo metadatos de migraciones, tipos de contenido y permisos
generados por Django; nueva tabla vacía. Chromium verifica alta, plaza,
edición, reset, cuenta compartida, login posterior, rechazo a jugador y
anchos 1366/768/390/320 en listado (390/320 en formulario). No se prueba
MariaDB real ni reconciliación VPS. Pendiente validación Windows en proyecto
real. No se realizan commits, push ni despliegue.

Siguiente: ADM.01.03, roles delegados, acciones de instancias, auditoría
administrativa; posteriormente catálogo/editor de modelos F01.30.01.
