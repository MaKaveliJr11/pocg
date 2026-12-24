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

## [PENDIENTE] Pantalla de configuración general
- Un solo engrane (no uno por clase): institución y profesores vinculados, tema claro/oscuro, cuenta, cerrar sesión.
