from typing import Any

from django import forms


class UnrepeatedInput(forms.TextInput):
    """Campo visible que no vuelve a mostrar lo escrito, como hace el de contraseña."""

    def get_context(self, name: str, value: Any, attrs: dict[str, Any] | None) -> dict[str, Any]:
        return super().get_context(name, None, attrs)


class KronForm(forms.Form):
    """Formulario con los componentes de KronDesignSystem."""

    template_name = "core/form.html"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            check = isinstance(field.widget, forms.CheckboxInput)
            field.widget.attrs["class"] = "k-check" if check else "k-input"
