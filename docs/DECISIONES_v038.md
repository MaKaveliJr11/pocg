# Decisiones de v0.3.8 (registro)

- **Diseño congelado:** `docs/DISENO_v038.md`, revisión 7. Los cambios posteriores irán como enmiendas, solo si las pruebas
  reales encuentran un problema.
- **Aprobación:** Ignacio, 2026-12-17, en conversación directa con Claude.
- **Ya aprobadas antes:** DA-1 a DA-7, D1, X1–X6, D5-a a D5-d, R-1 a R-3, H24–H26, V13 estricta y V14.

## Decisiones aprobadas el 2026-12-17

| Id | Decisión | Elegida |
|---|---|---|
| DR5-1 | `code_auto` conserva lo `pending`. La respuesta de C6 siempre incluye `membership_status` y `enrollment_status` (no son una autorización) | Aprobada |
| DR5-1b | Código agotado + solicitud pendiente → `ALREADY_PENDING`, sin gastar uso (extensión de D5-c) | Aprobada |
| DR5-2 | V13 protegida por disparadores permanentes T-V13-1/2 (prevención) + R2 y la guardia (coordinación) | Aprobada |
| DR5-3 | B7 comprueba la corrupción previa del perfil y responde `INTERNAL` en vez de activarlo y ocultarla | Aprobada (ver la nota 1) |
| DR6-1 | Roles separados `pocg_owner` / `pocg_app` / `pocg_fixture`; retirada de `pocg_test` | Aprobada |
| DR6-2 | READ COMMITTED obligatorio; BEGIN como primera sentencia; verificado antes del commit | Aprobada |
| DR6-3b | Inyección de corrupción solo con `pocg_inject`, un rol aparte; `pocg_fixture` no puede activar `replica` | **Aprobada** (DR6-3, descartada) |
| DR7-1 | Auditoría V13 al comienzo (V13-INI) y al final de cada batería, etapa, escenario e iteración | Aprobada |
| DR7-2 | Membresías con `user_id` nulo: fuera de V13; limitación declarada (L-NULL) | Aprobada |
| Proceso | Fin del ciclo de auditorías en papel. Implementación por etapas, con pruebas en cada una | Aprobada |

## Notas

1. **Requisito para la app real (fuera de PoC-G):** cuando una operación falla por integridad (`INTERNAL`), el usuario ve un
   mensaje genérico, del tipo «hubo un problema con tu cuenta», con la opción de **enviar un reporte a soporte**. Soporte recibe
   un aviso con la información de la cuenta afectada (identificadores, operación y motivo interno) para revisarlo. PoC-G no
   tiene interfaz: solo registra el motivo interno (`details.reason`).

## Decisión de producto del 2026-12-18 (capacidad) — cambia la 4c respecto a la revisión 7

- **Lo que pidió Ignacio:** el límite es **por clase**, no por organización. Cada clase tiene un límite base (ejemplo: 25
  alumnos). Si hacen falta más plazas, se compran **paquetes de plazas extra** para esa clase (ejemplo: +5, +10, +20, cada uno
  con su precio), que se suman al límite.
- **Diferencia con la revisión 7 (§9):** allí el recuento es de membresías de estudiante de toda la organización, con la clave
  `capacidad(O)`. Con esta decisión se cuentan las **inscripciones de cada clase**, y la clave pasa a ser una por clase. Esto
  cambia qué operaciones consumen plaza: crear o reactivar una inscripción (C6, C7, B3, B7, M1 con clase), no crear una
  membresía. Es una enmienda al diseño congelado; se redacta al empezar la 4c.
- **En PoC-G:** el límite efectivo de una clase = base + suma de sus paquetes vigentes. El cobro, los precios y la pasarela de
  pago son de la fase de app. PoC-G solo prueba que nunca se pasa del límite bajo concurrencia, y que comprar o perder un paquete
  mientras alguien se inscribe no rompe nada.
- **Respuestas de Ignacio (2026-12-18, 17:15):**
  1. **Un pendiente ocupa plaza.** El profesor ve la lista de ingresos pendientes de su clase y puede cancelarlos, para que un
     pendiente olvidado no ocupe la plaza para siempre. Hace falta una operación nueva: rechazar o cancelar una solicitud
     pendiente, que libera la plaza.
  2. **Si la clase queda por encima del límite** (porque venció un paquete): no se saca a nadie. Se bloquean temporalmente los
     mensajes al tutor en esa clase hasta que se vuelva a pagar o se saquen alumnos hasta regresar al límite. Esto añade una
     condición a F1 (enviar un turno), que entra en la 4d.
  3. **Límite base fijo o por plan:** pendiente. Ignacio pidió primero ver cómo están definidos los planes.
  4. **Quién compra los paquetes:** pendiente, por la misma razón.
  5. **Candado para V14:** se deja a criterio de Claude → **sí**: disparador permanente, comprobado al confirmar la
     transacción (no a mitad de la operación), en la 4c.

## Etapas de implementación

| Etapa | Contenido | Estado |
|---|---|---|
| 1 | Roles nuevos; estados X1 (en un fichero aparte); T-V13-1/2; instalador por roles; inyección explícita; V13-AUDIT; INT-V13-perm aislada | Ver `evidence/v038_etapa1/` |
| 2 | Migrar el arnés a los roles (operaciones y pgbench `pocg_app`; fixtures y reinicio `pocg_fixture`; lectura y señales `pocg_observer`, nuevo; DDL auxiliar `pocg_owner`); retirar `pocg_test`. Regresión: la batería v0.3.7 debe dar los mismos resultados que antes de migrar | Ver `evidence/v038_etapa2/` |
| 3 | Estados X1 en `schema.sql` y T-V13 en el arnés; V13/V14 en el verificador; G-V13b/c; B7, C8 y M1 en su parte de modelo de estados; `mix.py:148`; V13-INI/AUDIT por etapa | Ver `evidence/v038_etapa3/` |
| 4a | Invitaciones con vencimiento y revocación (DA-2, REVOKE_INV); B7 con R1 C y organización activa (DA-3); B3 según §11.2; ORG_UPDATE | Ver `evidence/v038_etapa4a/` |
| 4b | Códigos con `max_uses` y REVOKE_CODE (DA-4, DA-5); modos de C6 y contrato de respuesta (DR5-1), sin capacidad; V12; T-INV-1 y fronteras `expires_at = t` | Ver `evidence/v038_etapa4b/` |
| 4c | Membresías por rol (R-1); candado permanente de V14; capacidad **por clase con paquetes de plazas** (decisión del 2026-12-18; `docs/ENMIENDA_v038_4c.md`); CANCEL_PENDING; B5 | Ver `evidence/v038_etapa4c/` |
| 4d | Contratos de F1 (X4, X6, cupo excedido), C7 (H24), C1/C4 (H25), C3/ARCHIVE/C4 (H26), TURN_END (X5); V10; CON-38p/q | Ver `evidence/v038_etapa4d/` |
| 5 | Batería formal completa (perfil full, 2 pasadas) | **APROBADA en PostgreSQL local** (semillas 1001 y 2002, código 5d7dd30; no valida Supabase). Ver `evidence/v038_etapa5/` |
