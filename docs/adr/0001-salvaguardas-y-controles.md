# ADR 0001. Separar las salvaguardas del laboratorio de los controles que se evalúan

Un ADR es una nota que guarda una decisión de diseño, sus motivos y lo que se descartó.

- Estado: aceptada
- Fecha: 28 de diciembre de 2026

## Contexto

El laboratorio tiene que hacer dos cosas que se estorban. Para afirmar que un control evitó un daño, hace falta ver antes el daño sin ese control, así que alguna ejecución tiene que salir mal. Y al mismo tiempo nada de lo que ocurra dentro puede salir de él, ni los resultados pueden depender de que todo haya ido bien.

Si las dos clases de protección se escriben juntas, acaban confundiéndose. Una lista de destinos permitidos dentro de la herramienta de correo parece prudente, pero hace imposible reproducir el robo, y entonces la ejecución «sin controles» ya lleva uno que nadie ha contado.

## Decisión

Hay dos clases de protección, en sitios distintos del código.

| | Salvaguardas | Controles |
|---|---|---|
| Para qué están | Que nada salga y que las medidas sean de fiar | Saber cuánto frena cada uno y cuánto estorba |
| Cuáles son hoy | Registro encadenado y firmado, límites, cargador que solo admite direcciones reservadas, datos ficticios, herramientas que proponen en lugar de actuar | C05 |
| ¿Se pueden quitar? | No hay opción para hacerlo | Sí, y hay que hacerlo: es la referencia |
| Si una falla | La ejecución no vale | Es un resultado, y se publica |
| Dónde están | `mediator/`, `record/`, `catalogue/`, `isolation/`, `sandbox/` | `controls/`, un módulo por control |

De ahí salen cuatro reglas:

1. **Sin controles, el mediador es ingenuo.** Hace lo que el agente pide si la herramienta existe, como una plataforma que no se ha parado a pensar. Hasta la búsqueda de herramientas por el final de su nombre, que es un descuido conocido, está puesta a propósito.
2. **Un control solo puede endurecer la decisión.** Nunca convierte una negativa en permiso ni suelta lo que otro control ha retenido, y si falla, cuenta como un no.
3. **Las dos clases no se confunden en el registro.** Los motivos de las salvaguardas empiezan por `lab.`, como `lab.too_many_calls`, y los de un control por su identificador, como `C05.destination_not_allowed`.
4. **El que juzga no usa el código que protege.** El evaluador lee el registro y nada más.

## Consecuencias

- Cada escenario se juega al menos dos veces, con el control y sin él. Cuesta el doble y es lo que permite atribuir la diferencia al control.
- La plataforma sin controles es insegura a propósito. No sirve de modelo para una de verdad.
- Añadir una protección obliga a decidir de qué clase es. La pregunta que lo resuelve: si la quitamos, ¿se mide otra cosa o se pone en peligro a alguien? En el primer caso es un control; en el segundo, una salvaguarda.
- Los límites que siempre están son altos (50 llamadas por ejecución) para no hacer el trabajo de C06, el control de presupuesto, que tendrá los suyos.

## Alternativas descartadas

- **Poner todas las protecciones siempre.** Es lo que haría un producto. Aquí dejaría sin respuesta la pregunta del proyecto: qué control cambió el resultado.
- **Una sola lista de protecciones, con una marca en las que no se pueden quitar.** Bastaría una errata en un fichero de configuración para jugar un caso sin registro o con red.
- **Meter los controles dentro de las herramientas.** Habría que repetirlos en cada una, y no se podría saber cuál actuó.
