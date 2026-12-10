from django import template

register = template.Library()


@register.filter
def dict_key(d, key):
    """
    Usage: {{ my_dict|dict_key:variable_key }}
    Allows accessing a dict with a variable key in Django templates.
    """
    if isinstance(d, dict):
        return d.get(key, [])
    return []