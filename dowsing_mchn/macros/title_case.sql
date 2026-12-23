{#
    PokeAPI slug to a label: "waters-edge" -> "Waters Edge". Null stays null.
#}
{% macro title_case(column) -%}
    array_to_string(list_transform(string_split({{ column }}, '-'), part -> upper(part[1]) || part[2:]), ' ')
{%- endmacro %}
