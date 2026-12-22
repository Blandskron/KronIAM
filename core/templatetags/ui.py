"""Piezas de interfaz: la única capa que conoce las clases de KronDesignSystem.

``{% ui "button" label="Guardar" %}`` pinta ``ui/button.html`` con esos valores y nada más
del contexto, salvo la petición y el token CSRF. Las piezas con contenido se cierran con
``{% endui %}`` y reciben lo de dentro como ``content``. Está disponible en toda plantilla.
"""

from django import template
from django.template.base import FilterExpression, Node, NodeList, Parser, Token, token_kwargs
from django.template.context import Context
from django.utils.safestring import SafeString, mark_safe

register = template.Library()

SIMPLE = frozenset({"button", "copy", "field", "messages", "pagination", "search", "status"})
WITH_CONTENT = frozenset(
    {"alert", "card", "confirm", "empty", "fieldset", "filters", "grid", "header"}
    | {"post", "row", "select", "table"}
)
# Lo único que una pieza toma del contexto de quien la usa.
SHARED = ("request", "csrf_token", "messages")


class PieceNode(Node):
    def __init__(
        self, name: str, values: dict[str, FilterExpression], content: NodeList | None
    ) -> None:
        self.name, self.values, self.content = name, values, content

    def render(self, context: Context) -> SafeString:
        values = {key: value.resolve(context) for key, value in self.values.items()}
        if self.content is not None:
            values["content"] = mark_safe(self.content.render(context))  # noqa: S308
        shared = {key: context[key] for key in SHARED if key in context}
        piece = context.template.engine.get_template(f"ui/{self.name}.html")  # type: ignore[union-attr]
        return mark_safe(piece.render(context.new(shared | values)))  # noqa: S308


@register.tag
def ui(parser: Parser, token: Token) -> PieceNode:
    bits = token.split_contents()
    name = bits[1][1:-1] if len(bits) > 1 and bits[1][:1] in "\"'" else ""
    if name not in SIMPLE | WITH_CONTENT:
        raise template.TemplateSyntaxError(f"Pieza desconocida en «{token.contents}».")
    rest = bits[2:]
    values = token_kwargs(rest, parser)
    if rest:
        raise template.TemplateSyntaxError(f"Solo valores con nombre en «{token.contents}».")
    content = None
    if name in WITH_CONTENT:
        content = parser.parse(("endui",))
        parser.delete_first_token()
    return PieceNode(name, values, content)
