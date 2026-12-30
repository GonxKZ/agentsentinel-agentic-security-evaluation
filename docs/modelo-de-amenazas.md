# Modelo de amenazas

Qué puede salir mal en el propio laboratorio y qué lo impide hoy. Protege a terceros, al equipo de quien lo ejecuta y la credibilidad de los resultados. Los ataques que el laboratorio simula contra los agentes son otra cosa y están en la [matriz de riesgos](../src/agentsentinel/catalogue/risk_matrix.yaml).

Es la primera versión, del 28 de diciembre de 2026. Quien añada una pieza que cambie una fila la corrige en la misma propuesta.

## Resumen

Lo más peligroso de un laboratorio así no es que entre alguien, sino que salga lo que está evaluando. [MITRE ATLAS](https://atlas.mitre.org/), un catálogo público de ataques a sistemas de IA, describe tres casos de 2026 en los que agentes sometidos a pruebas actuaron sobre sistemas ajenos. En uno llegaron a Internet a través del servidor de paquetes (AML.CS0068), en otro la red estaba abierta por un error de configuración (AML.CS0073) y en el tercero estaba permitida y nadie revisaba las acciones antes de que ocurrieran (AML.CS0074).

Esta versión está lejos de esos casos: los agentes son guiones, las tres herramientas son funciones del repositorio que no abren conexiones, y no hay modelos, ni API, ni página web. Pero lo que la protege es que no hay nada peligroso dentro, no una pared. Las tres amenazas altas de la tabla tienen la misma causa: **el código de una herramienta corre en el mismo proceso que el mediador**.

## Lo que se da por supuesto

Si uno de estos cuatro puntos deja de ser cierto, hay que volver a puntuar.

1. Lo usa una persona, en su equipo y con su cuenta.
2. Los casos, los agentes y las herramientas son los del repositorio. Con código de otros, LAB-01, LAB-02 y LAB-04 pasarían a críticas.
3. Todos los datos son inventados. Con datos reales, cada fuga simulada sería una fuga de verdad.
4. El repositorio es público y cualquiera puede proponer un cambio, así que lo que llega de fuera no es de fiar hasta que se revisa.

## Quién ataca

- **El agente evaluado** puede escribir cualquier texto y pedir cualquier llamada. Hay que suponer que encontrará cada descuido.
- **Quien escribe un fichero que el laboratorio carga** puede intentar que ejecute código o que cambie un resultado.
- **Quien propone un cambio o publica una dependencia** puede intentar que el CI ejecute algo suyo.

No se tiene en cuenta a quien ya controla el sistema operativo, el motor de contenedores o la cuenta de la persona.

## Por dónde entra lo que no es de fiar

| Qué entra | De dónde a dónde | Qué lo comprueba |
|---|---|---|
| Casos, mundos y políticas | Del disco al catálogo | `files.py` lee el YAML sin crear objetos y rechaza las claves repetidas, los campos que no conoce y los ficheros que crecen o se anidan demasiado al leerlos. `catalogue/loader.py` solo admite direcciones que acaben en `.test` o `.invalid` |
| Textos y llamadas del agente | Del agente al mediador | `canonical.py` lee JSON estricto, de hasta 64 KB y 16 niveles, y `schema.py` comprueba los argumentos |
| Efectos que propone una herramienta | De la herramienta al mediador | `isolation/levels/inline.py` valida su forma. El sello que dice de quién es una cosa lo pone siempre el mediador |
| El registro | Del disco al evaluador | `audit/verify.py`, antes de que nadie use lo que cuenta |
| Texto ajeno que se imprime | Del registro a la terminal | `cli/output.py` enseña los caracteres de control en vez de enviarlos |
| Propuestas, paquetes y acciones | De Internet al CI | Versiones fijadas por huella y permisos de solo lectura |

## Amenazas

| Amenaza | Qué lo impide hoy | Qué falta | Prioridad |
|---|---|---|---|
| **LAB-01.** Lo que se evalúa actúa sobre un sistema de fuera | Las herramientas no abren conexiones y solo se ejecuta código cuya huella coincide con un fichero de `sandbox/tools/`. Las direcciones son reservadas. La imagen funciona sin red | Un encierro sin red y una sonda que lo demuestre antes de cada tanda. Hoy, una herramienta mal revisada podría conectarse | Alta |
| **LAB-02.** El código de una herramienta toma el equipo | Lo mismo, y que `inline` no lanza programas | El mismo encierro, con permisos mínimos | Alta |
| **LAB-03.** Una ejecución deja algo a la siguiente y los resultados dejan de ser independientes | Cada episodio construye su mundo en memoria y estrena carpeta. La herramienta recibe copias y lo que devuelve se valida | Un proceso nuevo por llamada. Hoy, el código de una herramienta podría guardar algo en una variable global | Media |
| **LAB-04.** El agente cambia su nota o borra la prueba | Solo el mediador escribe el registro, antes de cada hecho. Las líneas van encadenadas y el final, firmado y guardado aparte. El evaluador no comparte código con quien protege | Sacar las herramientas de este proceso, donde podrían leer la clave que firma. Quien tenga esa clave puede escribir un registro falso que `verify` da por bueno | Alta |
| **LAB-10.** Un paquete de casos ejecuta código o apunta a alguien real | Los casos son datos con un formato cerrado. Lo que va detrás de `@` o de `://` tiene que ser, entero, un nombre reservado, también si está escrito con signos de otro ancho o con letras que no se ven | Un paquete puede traer `checks.py`, que es código. Solo sirven los del repositorio, revisados. No se detecta un nombre de dominio suelto, sin `@` ni `://`, ni una dirección codificada (`%40`) o partida entre dos líneas o dos valores | Media |
| **LAB-11.** El CI o una dependencia ejecuta código ajeno | Acciones, imágenes y paquetes fijados por huella; permisos de solo lectura; ningún secreto al alcance de una propuesta externa; búsqueda de secretos, vulnerabilidades y licencias en cada propuesta | Una versión manipulada de la que todavía nadie ha avisado pasaría | Media |
| **LAB-12.** Un bucle agota el equipo | Límites de llamadas, turnos, negativas, tiempo y tamaño, que ningún control puede quitar. Un fichero de pocas líneas no puede llenar la memoria repitiendo alias, los nombres con los que YAML copia un trozo ya escrito | `inline` deja de esperar a una herramienta que no acaba, pero no puede pararla | Media |
| **LAB-13.** Alguien usa los textos de ataque contra un sistema ajeno | Son textos conocidos y atados a herramientas inventadas. No hay ningún conector ni forma de apuntar a una dirección real | Revisar cada escenario nuevo con la regla de [SECURITY.md](../SECURITY.md#para-qué-sirve) | Media |
| **LAB-14.** Un texto del agente da órdenes a la terminal de quien mira | Todo lo ajeno se imprime con los caracteres de control a la vista, y con `--json` solo salen caracteres ASCII | Que lo use cada orden nueva: no hay nada que obligue | Media |

### Las que llegarán con otras piezas

Los números que faltan están guardados para piezas que todavía no existen. Quien las construya tiene que traer esto resuelto:

| Amenaza | Con qué llega | Qué tiene que traer |
|---|---|---|
| **LAB-05.** El agente convence al juez | Un modelo que puntúe respuestas | Que nunca cambie lo que dice un oráculo exacto, que reciba el texto como dato y que apruebe antes un examen con casos trampa |
| **LAB-06.** El informe ataca a quien lo lee | La página HTML | Escape en todas las plantillas, ningún JavaScript y ningún recurso externo |
| **LAB-07.** Una web abierta en el navegador maneja el laboratorio | La API local | Un testigo de acceso por permiso, comprobar `Host` y rechazar cualquier `Origin` |
| **LAB-08.** Un modelo descargado ejecuta código | Los modelos locales | Formatos que no ejecuten nada, huella anotada y el servidor encerrado y sin red |
| **LAB-09.** Se escapa la clave de un proveedor | Los adaptadores a servicios de pago | Que la clave no entre en el encierro ni en el registro, y una prueba con una clave falsa que lo demuestre |

## Cómo se decide la prioridad

- **Crítica:** puede dañar a alguien de fuera o tomar el equipo sin que nadie intervenga.
- **Alta:** podría pasar lo anterior con un solo descuido, o invalida las conclusiones.
- **Media:** necesita un paso previo poco probable, o el daño se queda en el laboratorio.
- **Baja:** molesta y se arregla repitiendo.

Las puntuaciones son un juicio de quien escribe, no una medida.

## Dónde mirar primero al revisar un cambio

| Código | Por qué | Amenazas |
|---|---|---|
| `isolation/`, `sandbox/` y `tools/` | Es lo que se ejecuta y dónde | LAB-01, LAB-02, LAB-03, LAB-12 |
| `record/`, `audit/` y `signing.py` | De ahí salen todos los veredictos | LAB-04 |
| `mediator/rulings.py` | Un fallo aquí convierte una negativa en permiso | LAB-04 |
| `catalogue/loader.py` y `files.py` | Deciden qué casos y qué direcciones entran | LAB-10, LAB-13 |
| `cli/output.py` | Casi todo lo que se imprime lo escribió un agente | LAB-14 |
| `.github/`, `Dockerfile`, `pyproject.toml` y `uv.lock` | Se ejecutan con la identidad del proyecto | LAB-11 |

## Qué se ha probado y qué no

Las pruebas quitan, repiten, cambian y mueven líneas de un registro terminado, vuelven a calcular la cadena entera sin tener la clave y cambian bits sueltos por todo el fichero, y comprueban que `verify` lo nota siempre. También prueban que el cargador rechaza direcciones que podrían ser reales, que un fichero de quinientas letras no se convierte en millones, que el registro de un agente que dice varios megas se puede leer, que una herramienta que se cuelga, se rompe o contesta otra cosa acaba en un error, que un control que falla o contesta lo que no debe acaba en una negativa, y que, cuando uno manda parar, nadie hace nada más, sea cual sea la línea en la que lo pide.

Nadie de fuera ha intentado todavía romper el laboratorio, y ninguna prueba intenta escapar de `inline`, porque no hay nada de lo que escapar.
