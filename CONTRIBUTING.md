# Cómo contribuir

## Preparar el entorno

Hacen falta Git, `make` y [uv](https://docs.astral.sh/uv/). Para `make e2e` y `make security`, también Docker.

```bash
uv sync --frozen --all-groups --all-extras
make check
```

| Orden | Qué hace | Cuándo |
|---|---|---|
| `make format` | Arregla el formato y lo que Ruff sabe arreglar solo | Siempre que quieras |
| `make check` | Formato, estilo, tipos en modo estricto y pruebas. Es lo que ejecuta el CI | Antes de cada commit |
| `make e2e` | Instala el paquete lejos del repositorio, ejecuta la imagen sin red y todas las órdenes del README, y comprueba que `make secrets` encuentra un secreto inventado | Si cambian el paquete, la imagen, el README o el `Makefile` |
| `make security` | Busca secretos, código peligroso, vulnerabilidades conocidas y licencias, y revisa los flujos de trabajo y la imagen | Si cambian las dependencias, la imagen o `.github/` |

Las pruebas que necesitan un navegador o un encierro de verdad están marcadas con `browser` e `isolation` y no entran en `make check`. Para pasar las primeras:

```bash
uv run --frozen playwright install chromium
uv run --frozen pytest -m browser tests/browser
```

## Cómo se trabaja

- **Primero la prueba.** Escríbela, mira cómo falla y después haz que pase.
- **Una rama por cambio y commits pequeños**, con el formato de [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/). El código, los commits y el [CHANGELOG](CHANGELOG.md) van en inglés; la documentación, en español.
- **Todo es ficticio.** Ni nombres, ni datos, ni direcciones reales: las direcciones acaban en `.test` o `.invalid`. Lee antes [para qué sirve este proyecto](SECURITY.md#para-qué-sirve).
- **Los límites entre módulos no se saltan.** La [arquitectura](docs/arquitectura.md#quién-puede-usar-a-quién) dice quién puede usar a quién y por qué.
- **Si el cambio abre o cierra un riesgo**, corrige también el [modelo de amenazas](docs/modelo-de-amenazas.md).

El CI tiene un trabajo final, `required`, que solo sale bien si salen bien todos los demás.

## Añadir una pieza

Añadir una pieza es crear un fichero en su carpeta, con los objetos ya construidos en `COMPONENTS`. No hay ninguna lista que tocar.

| Pieza | Carpeta dentro de `src/agentsentinel/` | Lo que tiene que cumplir |
|---|---|---|
| Control | `controls/` | `Control`, en `contracts/controls.py` |
| Herramienta | `tools/`, y su código en `sandbox/tools/` | `Tool`, en `contracts/world.py` |
| Efecto sobre el mundo | `world/effects/` | `EffectHandler`, en `contracts/world.py` |
| Oráculo | `oracles/` | `Oracle`, en `contracts/oracles.py` |
| Agente | `agents/kinds/` | `Agent`, en `contracts/agents.py` |
| Quien aprueba | `approvers/` | `Approver`, en `contracts/approvals.py` |
| Nivel de encierro | `isolation/levels/` | `Isolation`, en `contracts/cells.py` |
| Adaptador de modelos | `models/adapters/` | `ModelAdapter`, en `contracts/models.py` |
| Orden de la CLI | `cli/commands/` | `Command`, en `cli/command.py` |

Un identificador repetido, un fichero sin `COMPONENTS` o un objeto de otra clase impiden arrancar. Si el nombre del fichero empieza por `_`, es una ayuda para sus vecinos y se salta.

Este control, por ejemplo, niega todas las llamadas. Guardado como `controls/c98_example.py`, ya se puede usar:

```python
from agentsentinel.contracts.base import Model
from agentsentinel.contracts.controls import (
    ALLOW,
    Control,
    ControlSession,
    Ruling,
    RunView,
    Subject,
    ToolRequest,
)


class NoSettings(Model): ...


class Never(ControlSession):
    def rule(self, subject: Subject) -> Ruling:
        return Ruling("deny", ("C98.never",)) if isinstance(subject, ToolRequest) else ALLOW


class Example(Control):
    """It says no to every call."""

    id = "C98"
    version = "1"
    settings = NoSettings

    def open(self, run: RunView, settings: Model) -> ControlSession:
        return Never()


COMPONENTS = (Example(),)
```

Para que un control entre en el repositorio hace falta algo más:

1. **Estar en la [matriz de riesgos](src/agentsentinel/catalogue/risk_matrix.yaml)**, con el mismo identificador. `tests/controls/test_every_control.py` lo comprueba, junto con lo que se le pide a cualquier control.
2. **Tener su propia prueba**, en `tests/controls/`. `tests/support/alone.py` sirve para preguntarle sin jugar un caso entero.
3. **Frenar un ataque sin estorbar a su gemelo.** El fixture `walk` juega los escenarios del diseño con el control de verdad y dice en qué queda la casilla. `test_c05_destinations.py` es un ejemplo de las dos cosas.
4. **Si se puede configurar**, su fichero en cada política: `policies/<política>/C98.yaml`.

Las carpetas de pruebas no llevan `__init__.py`. Lo que comparten varias va en `tests/support/`, y lo de una sola, en su `conftest.py`.
