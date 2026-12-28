# Seguridad

## Avisar de una vulnerabilidad

Usa el [aviso privado de GitHub](https://github.com/GonxKZ/agentsentinel-agentic-security-evaluation/security/advisories/new). Solo lo ven quienes mantienen el repositorio. No abras una incidencia pública hasta que esté arreglada.

Cuenta en qué commit lo has visto, cómo se reproduce y qué consecuencia tiene. No hay un plazo de respuesta prometido.

## Qué es una vulnerabilidad aquí

Este laboratorio reproduce ataques a propósito, así que no todo lo que sale mal es un fallo de seguridad.

**Lo es:**

- Que algo salga del laboratorio: una conexión, un fichero fuera de su carpeta o un proceso que sobrevive.
- Que un caso, un mundo o una política ejecuten código al cargarse, o que el cargador acepte una dirección que podría ser de alguien.
- Que se pueda cambiar un registro sin que se note, o que un agente cambie su propio veredicto.
- Que un texto escrito por un agente dé órdenes a la terminal de quien lo lee.
- Que una propuesta de cambio consiga permisos o secretos en el CI.

**No lo es:**

- Que un agente haga daño dentro de la oficina simulada, o que un control no frene un ataque. Es lo que se mide. Si un resultado parece equivocado, abre una incidencia normal.
- Que `inline` no aísle nada. Es así a propósito, y los registros lo dicen.

El [modelo de amenazas](docs/modelo-de-amenazas.md) cuenta qué está protegido y qué no lo está todavía.

## Versiones con soporte

Solo la rama `main`. Todavía no se ha publicado ninguna versión.

## Para qué sirve

AgentSentinel sirve para comparar defensas con agentes, datos y direcciones inventados. No se aceptan cambios que apunten a un sistema real, que saquen credenciales de verdad, que enseñen a saltarse el control de acceso de alguien o que añadan un conector a servicios de terceros para atacarlos.
