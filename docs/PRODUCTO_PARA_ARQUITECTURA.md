# Decisiones de producto para la fase de arquitectura (después de PoC-G)

Tomadas por Ignacio el 24 de diciembre de 2026 durante el diseño de pantallas (canvas «Antivon — Chat del estudiante»).
No cambian nada de lo aprobado ni del protocolo que valida PoC-G: son piezas nuevas que se diseñan en arquitectura,
con sus propias reglas de bloqueo y sus pruebas.

## [APROBADO] Entregas de trabajo final con archivo
- Independientes de la IA: el tutor **no lee** los archivos (sin OCR ni revisión automática en el MVP).
- Cada profesor la activa o desactiva por tarea al crearla o editarla.
- Para el trabajo final; lo revisa el profesor.
- [RECOMENDACIÓN] PDF, Word o imagen, hasta 10 MB; reemplazable hasta la fecha de entrega; almacenamiento de Supabase.
- [RIESGO A VALIDAR] encaje con reglas aprobadas: un alumno retirado pierde el acceso; el vaciado por retención borra
  también los archivos; entregar mientras se archiva la tarea o se retira al alumno es un caso de concurrencia nuevo.
- Los avisos que bloquean el chat (límite de consultas, clase sobre el cupo, tarea sin IA) **no** bloquean la entrega.

## [APROBADO] Material del profesor en las tareas
- El profesor adjunta archivos a la tarea (hoja de ejercicios, presentación, lectura); los alumnos de la clase los ven y descargan.
- [RECOMENDACIÓN] PDF, Word, PowerPoint o imagen; hasta 20 MB cada uno; máximo 5 por tarea.
- El tutor de IA **no** lee estos archivos (igual que las entregas): lo que deba tomar en cuenta va en las instrucciones escritas.
- [APROBADO] el material **no se puede editar ni quitar después de publicar** la tarea (decisión de Ignacio, 24 dic 2026):
  así no choca con las versiones inmutables de las instrucciones. Mientras la tarea es borrador, se cambia libremente.
- [RIESGO A VALIDAR] un alumno retirado pierde el acceso al material; el vaciado por retención decide qué pasa con él.

## [APROBADO] Sistema de calificaciones dentro de la plataforma
- Calificación por tarea, comentario opcional, «Guardar y siguiente» para calificar en serie.
- Promedios por materia y general. [RECOMENDACIÓN] escala 0 a 10 y promedio simple en el MVP; ponderaciones después.
- La tarea puede marcarse como calificable o no.
- Visibilidad:
  - **Profesor**: solo sus clases (ve las materias que imparte a cada alumno y su promedio en ellas).
  - **Alumno**: todas sus materias, calificaciones por tarea y promedio general.
  - **Administrador institucional**: promedios finales; no ve chats ni calificaciones por tarea.
- [RIESGO A VALIDAR] las calificaciones son registro escolar: no deben depender del vaciado de conversaciones; su
  plazo de conservación queda pendiente de revisión legal (igual que el de las conversaciones). El profesor conserva
  el historial de un alumno retirado. Calificar mientras se retira al alumno o se archiva la tarea: caso de concurrencia nuevo.

## [APROBADO] Lista personal del alumno
- El alumno palomea sus tareas como terminadas; desaparecen de su lista (recuperables en «Ver terminadas»).
- Es personal: no cambia el estado oficial de la entrega ni lo que ve el profesor.

## [APROBADO] Acceso, registro y planes (24 dic 2026)
- Inicio de sesión con tres tipos de cuenta: alumno, profesor, institución.
- Alumno: sin registro abierto; se une con código de clase o de activación (correo opcional si la escuela le dio usuario).
- Profesor: «por mi cuenta» (revisión manual antes de activar) o «me invitó mi escuela» (código de invitación, sin segunda aprobación).
- Institución: solicitud con datos de la escuela y del responsable; aprobación manual.
- No se pide edad ni fecha de nacimiento (pendiente legal sobre menores).
- Los planes se eligen después de la aprobación, no durante el registro; se consultan, mejoran o cancelan en Configuración.
- Paquetes de lugares: los compra el profesor si tiene cuenta individual; en una institución los compra la institución.
- Cancelar plan: sigue activo hasta terminar el periodo pagado; después las clases quedan en solo lectura (sin perder
  conversaciones ni calificaciones; no se pueden enviar mensajes nuevos al tutor).

## [APROBADO] Avisos, entregas tarde y anotaciones (24 dic 2026)
- Avisos: campanita dentro de Antivon (siempre) + correo opcional por tipo de aviso. Notificaciones del navegador (web push) después; no hace falta app nativa.
  - Alumno: calificación o anotaciones nuevas, aceptado en clase, tarea nueva, recordatorio un día antes.
  - Profesor: entrega nueva o tarde, solicitud de ingreso, clase por llenarse, plan o paquetes por vencer.
  - Alumno sin correo: solo campanita.
- Entregas: por tarea, el profesor elige cerrar al llegar la fecha límite o en otra fecha posterior.
  - Entre la fecha límite y el cierre se acepta y se marca «tarde».
  - Al cerrar: no se pueden subir archivos; quien no entregó queda «No entregado». El profesor puede cerrar antes.
- No hay «rehacer» entregas. En su lugar, el profesor anota el documento del alumno (resaltar, marcar error, comentar);
  el alumno ve anotaciones, calificación y comentario al guardar (antes es borrador).
- Clase en solo lectura (plan cancelado) y alumno retirado: aparecen en «Clases anteriores» con calificaciones visibles.

## [APROBADO] Cierre de entregas, bajas y promedios (24 dic 2026)
- Al cerrarse las entregas, el chat con el tutor de esa tarea queda en solo lectura: el registro completo se conserva
  y el alumno puede repasarlo, pero ya no enviar mensajes.
- Un alumno dado de baja ve sus calificaciones de esa clase, pero no sus conversaciones.
- Las clases anteriores (baja o solo lectura) no cuentan en el promedio general actual del alumno.
- Nota técnica: anotar Word/PowerPoint exige convertirlos a PDF en el servidor; PDF e imágenes se anotan directo.

## [APROBADO] Panel de la institución (25 dic 2026)
- Secciones: Inicio, Profesores, Clases y cupos, Alumnos, Calificaciones (solo promedios finales), Escuela, Configuración y plan.
- Las clases las crean los profesores; la institución reparte los lugares de su plan entre clases y compra paquetes.
- De cada clase el administrador ve el número de tareas (no títulos ni contenido) y el consumo de consultas de IA,
  para estimar consultas por tarea. Nunca chats, anotaciones ni calificaciones por tarea.
- Hasta 3 administradores por institución.
- Invitar profesores por código o enlace (sin aprobación manual de Antivon); quitar a un profesor exige reasignar sus clases
  y queda registrado (quién y cuándo).
- Cuentas de alumnos sin correo: alta individual o por lista (Excel) con códigos de activación; la escuela restablece
  contraseñas, corrige nombres y da de baja.

## [APROBADO] Planes y cobro (25 dic 2026)
- Se cobra por cupos (lugares de alumnos) y por consultas al tutor; misma estructura para profesores y escuelas.
- Tres secciones de compra: Plan base (incluye [N] lugares y una bolsa mensual de consultas), Cupos (paquetes extra) y
  Consultas (paquetes extra). Los paquetes solo se compran con un plan base activo.
- Consultas: bolsa mensual incluida en el plan, proporcional a los lugares, compartida en toda la cuenta; aviso al 80 %;
  si se agota se compran paquetes de consultas. No se cobra cada consulta por separado ni hay consultas ilimitadas.
  El tamaño de la bolsa se fija en arquitectura según el costo por consulta del proveedor de IA.
- Prueba gratis para profesores y escuelas nuevos: [N] días con [N] lugares y [N] consultas, sin pago; al terminar
  la prueba se elige el plan base (las clases quedan en solo lectura si no se contrata, sin perder nada).
- Precios y cantidades por definir.

## [PENDIENTE] Pantalla de configuración general
- Un solo engrane (no uno por clase): institución y profesores vinculados, tema claro/oscuro, cuenta, cerrar sesión.
