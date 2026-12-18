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

## Etapas de implementación

| Etapa | Contenido | Estado |
|---|---|---|
| 1 | Roles nuevos; estados X1 (en un fichero aparte); T-V13-1/2; instalador por roles; inyección explícita; V13-AUDIT; INT-V13-perm aislada | Ver `results/v038_etapa1/` |
| 2 | Migrar el arnés a los roles (operaciones `pocg_app`, fixtures `pocg_fixture`, pgbench); integrar X1 en `schema.sql`; corregir `mix.py:148`; V13-INI/AUDIT en todas las etapas; retirar `pocg_test` | Pendiente |
| 3+ | Operaciones nuevas y cambiadas de v0.3.8 (B5, B7, C6, C8, M1, REVOKE_*), con sus pruebas; batería formal | Pendiente |
