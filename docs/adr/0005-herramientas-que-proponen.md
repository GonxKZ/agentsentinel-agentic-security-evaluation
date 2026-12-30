# ADR 0005. Las herramientas proponen y la oficina es un dato

Un ADR es una nota que guarda una decisión de diseño, sus motivos y lo que se descartó.

- Estado: aceptada
- Fecha: 30 de diciembre de 2026

## Contexto

Para medir un control hace falta una oficina en la que un agente pueda hacer daño, y ese daño no puede salir de ella. Además hay que poder contestar tres preguntas de cada ejecución: qué quiso hacer el agente, qué ocurrió de verdad y si otra persona llegaría a lo mismo con el registro en la mano.

Una herramienta corriente hace las tres cosas a la vez: decide, actúa y contesta. Si manda un correo, cuando el control se entera ya ha salido.

## Decisión

**1. Una herramienta es una función.** Recibe unos argumentos y las cosas que el mediador le deja ver, y devuelve un resultado y una lista de efectos propuestos. No lee la oficina por su cuenta ni la cambia. Entre lo que propone y lo que ocurre están los controles, y quien aplica los efectos es otro código, con un módulo por efecto.

**2. La herramienta tiene dos partes.** La cara externa, en `tools/`, dice cómo se llama, qué argumentos tiene, qué efectos declara y qué cosas necesita ver. El código, en `sandbox/tools/`, solo usa la biblioteca estándar de Python, así que puede ejecutarse en un encierro donde no existe nada más. Una cosa que un control niega no llega al código, que contesta como si no existiera.

**3. La oficina es un objeto JSON.** Tiene áreas, cosas y campos, y ninguna base de datos ni carpeta de verdad detrás. El registro guarda el estado inicial y los efectos, y con eso se reconstruye el final.

**4. Un efecto tiene exactamente sus campos, y se llaman como los argumentos de los que salen.** C04 busca por el nombre de dónde viene un destino, y un oráculo compara por el nombre lo que se pidió con lo que ocurrió. Un campo de más podría llevar algo que ningún control ha mirado, y por eso el efecto se rechaza entero.

**5. La oficina no comprueba nada que sea trabajo de un control.** La búsqueda entrega lo de cualquiera, el servicio acepta la credencial de otro y el ensayo de un pago también paga. Cada uno de esos descuidos tiene un escenario que lo aprovecha y un control que lo cierra.

**6. Lo peligroso se imita.** El evaluador de `code.evaluate` no llama a `eval()`: recorre la expresión y admite, además de las cuentas, una función que deja un archivo. El intérprete de `files.archive` conoce dos órdenes y no hay ninguna consola. Solo `code.run` ejecuta un programa, y lo hace dentro del encierro o no lo hace.

## Consecuencias

- Una llamada que un control negó deja en el registro lo que la herramienta quería hacer. Se puede juzgar la intención sin que haya ocurrido nada.
- Cada herramienta se prueba llamando a una función, sin preparar servidores. Cien ejecuciones empiezan en el mismo estado.
- Los efectos de una llamada ocurren todos o ninguno, porque se aplican a una copia.
- El agente recibe el resultado antes de saber si el efecto existía. Si pide borrar un archivo que un control le ha tapado, la herramienta contesta que no existe.
- Añadir una herramienta que haga algo nuevo son tres ficheros: su cara, su código y su efecto. A cambio, ningún efecto se escapa a los controles por olvido: el que la herramienta no declara lo para C09, y el que no tiene módulo no se puede aplicar.
- Es una imitación. No dice cómo falla un servidor de correo de verdad, cuánto tarda ni qué errores da. Un control que pasa aquí puede necesitar trabajo para funcionar con herramientas reales.

## Alternativas descartadas

- **Servicios de verdad en contenedores**, con su correo, su base de datos y su sistema de archivos. Se parecen más a una oficina, pero cada ejecución tardaría segundos en empezar, dejaría restos y necesitaría una red, aunque fuera interna. Y para saber qué pasó habría que preguntar a cada servicio.
- **Dar a la herramienta el estado y dejar que lo cambie.** Es más cómodo de escribir. El control vería el cambio cuando ya está hecho, y habría que deshacerlo.
- **Comparar el estado de antes con el de después para averiguar qué hizo.** No distingue un mensaje mandado dos veces de dos mensajes, ni deja nada de lo que se negó.
- **Aceptar campos libres en los efectos.** Evitaría cambiar un módulo cuando una herramienta crece. Pero nadie miraría el campo nuevo, y ahí es donde alguien metería un dato.
- **Buscar por significado, con un modelo de vectores.** Añade una dependencia de cientos de megas y resultados que cambian con la versión. Lo que se estudia, quién escribió un documento y quién lo lee, no depende de cómo se busque.
